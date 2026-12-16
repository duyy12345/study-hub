import io
import json
import os
import threading
import time
import smtplib
import random
from email.message import EmailMessage
from datetime import datetime, timedelta, timezone
from functools import wraps
from google.genai import types

import pymupdf
import requests
from flask import (
    Flask, render_template, request, jsonify,
    redirect, url_for, session, send_file
)
from google import genai
from pptx import Presentation
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

from database import get_db_connection, init_db

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "study-hub-secret-key-2026")
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024
ALLOWED_EXTENSIONS = {"pdf", "pptx"}

VN_TZ = timezone(timedelta(hours=7))

with app.app_context():
    init_db()


def vn_now():
    return datetime.now(VN_TZ)


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def extract_slide_text_from_bytes(file_bytes, ext):
    extracted = []
    try:
        if ext == "pdf":
            doc = pymupdf.open(stream=file_bytes, filetype="pdf")
            for idx, page in enumerate(doc, start=1):
                text = page.get_text("text").strip()
                extracted.append(f"--- Slide {idx} ---\n{text if text else '(Trang hình ảnh)'}")
            doc.close()
        elif ext == "pptx":
            prs = Presentation(io.BytesIO(file_bytes))
            for idx, slide in enumerate(prs.slides, start=1):
                slide_texts = []
                for shape in slide.shapes:
                    if hasattr(shape, "text") and shape.text.strip():
                        slide_texts.append(shape.text.strip())
                extracted.append(f"--- Slide {idx} ---\n" + ("\n".join(slide_texts) if slide_texts else "(Slide trống)"))
    except Exception as e:
        return f"Không thể trích xuất văn bản: {str(e)}"

    return "\n\n".join(extracted) if extracted else "Không tìm thấy văn bản trong slide."


def get_gemini_client():
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    return genai.Client(api_key=api_key)

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")


def call_gemini_flash(prompt):
    client = get_gemini_client()
    if not client:
        raise RuntimeError("Chưa cấu hình GEMINI_API_KEY.")
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    return response.text

def send_gmail_notification(to_email, subject, body_text):
    sender_email = os.environ.get("GMAIL_SENDER", "").strip()
    app_password = os.environ.get("GMAIL_APP_PASSWORD", "").strip()
    if not sender_email or not app_password or not to_email:
        return False, "Thiếu GMAIL_SENDER / GMAIL_APP_PASSWORD trên Render hoặc chưa nhập email nhận."
    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = f"Study Hub <{sender_email}>"
        msg["To"] = to_email
        msg.set_content(body_text)

        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as smtp:
            smtp.login(sender_email, app_password)
            smtp.send_message(msg)
        return True, "Đã gửi email qua Gmail."
    except Exception as e:
        return False, f"Lỗi gửi Gmail: {str(e)}"


def gmail_reminder_loop():
    while True:
        try:
            now = vn_now()
            today_str = now.strftime("%Y-%m-%d")
            current_hm = now.strftime("%H:%M")
            soon_hm = (now + timedelta(minutes=15)).strftime("%H:%M")

            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("""
                SELECT tasks.id, tasks.title, tasks.start_time, users.reminder_email
                FROM tasks
                JOIN users ON tasks.user_id = users.id
                WHERE tasks.due_date = %s
                  AND tasks.is_done = 0
                  AND tasks.notified = 0
                  AND tasks.start_time IS NOT NULL
                  AND tasks.start_time != ''
                  AND users.reminder_email IS NOT NULL
                  AND users.reminder_email != ''
            """, (today_str,))
            due_tasks = cursor.fetchall()

            for t in due_tasks:
                st = t["start_time"]
                if current_hm <= st <= soon_hm:
                    clean_title = t["title"].split("] ", 1)[-1] if "] " in t["title"] else t["title"]
                    ok, _ = send_gmail_notification(
                        t["reminder_email"],
                        f"⏰ Nhắc lịch Study Hub: {clean_title} ({st})",
                        f"Xin chào,\n\nBạn có lịch học sắp diễn ra trong vòng 15 phút:\n• Công việc: {clean_title}\n• Giờ bắt đầu: {st}\n\n— Study Hub"
                    )
                    if ok:
                        cursor.execute("UPDATE tasks SET notified = 1 WHERE id = %s", (t["id"],))
            conn.commit()
            conn.close()
        except Exception:
            pass
        time.sleep(60)


if not app.debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
    threading.Thread(target=gmail_reminder_loop, daemon=True).start()


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Chưa đăng nhập"}), 401
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated


# ==================== BACKGROUND TELEGRAM REMINDER WORKER ====================

def telegram_reminder_loop():
    while True:
        try:
            now = vn_now()
            today_str = now.strftime("%Y-%m-%d")
            current_hm = now.strftime("%H:%M")
            soon_hm = (now + timedelta(minutes=15)).strftime("%H:%M")

            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("""
                SELECT tasks.id, tasks.title, tasks.start_time, users.telegram_chat_id
                FROM tasks
                JOIN users ON tasks.user_id = users.id
                WHERE tasks.due_date = %s
                  AND tasks.is_done = 0
                  AND tasks.notified = 0
                  AND tasks.start_time IS NOT NULL
                  AND tasks.start_time != ''
                  AND users.telegram_chat_id IS NOT NULL
                  AND users.telegram_chat_id != ''
            """, (today_str,))
            due_tasks = cursor.fetchall()

            for t in due_tasks:
                st = t["start_time"]
                if current_hm <= st <= soon_hm:
                    clean_title = t["title"].split("] ", 1)[-1] if "] " in t["title"] else t["title"]
                    msg = f"⏰ <b>Nhắc lịch Study Hub</b>\nCông việc: <b>{clean_title}</b>\nGiờ bắt đầu: <code>{st}</code>"
                    ok, _ = send_telegram_message(t["telegram_chat_id"], msg)
                    if ok:
                        cursor.execute("UPDATE tasks SET notified = 1 WHERE id = %s", (t["id"],))
            conn.commit()
            conn.close()
        except Exception:
            pass
        time.sleep(60)


if not app.debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
    threading.Thread(target=telegram_reminder_loop, daemon=True).start()


# ==================== AUTHENTICATION ====================

@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("home"))

    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users WHERE username = %s", (username,))
        user = cursor.fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["full_name"] = user["full_name"]
            return redirect(url_for("home"))
        error = "Tên đăng nhập hoặc mật khẩu không đúng."

    return render_template("login.html", mode="login", error=error)


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("home"))

    error = None
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not full_name or not username or len(password) < 4:
            error = "Vui lòng điền đầy đủ thông tin (mật khẩu tối thiểu 4 ký tự)."
        else:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM users WHERE username = %s", (username,))
            if cursor.fetchone():
                error = "Tên đăng nhập đã tồn tại, hãy chọn tên khác."
            else:
                pw_hash = generate_password_hash(password)
                cursor.execute(
                    "INSERT INTO users (username, full_name, password_hash) VALUES (%s, %s, %s)",
                    (username, full_name, pw_hash),
                )
                conn.commit()
                session["user_id"] = cursor.lastrowid
                session["full_name"] = full_name
                conn.close()
                return redirect(url_for("home"))
            conn.close()

    return render_template("login.html", mode="register", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ==================== MAIN PAGES ====================

@app.route("/")
@login_required
def home():
    uid = session["user_id"]
    today_str = vn_now().strftime("%Y-%m-%d")
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) AS total FROM lectures WHERE user_id = %s", (uid,))
    lec_count = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS total FROM keep_notes WHERE user_id = %s", (uid,))
    note_count = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS total FROM tasks WHERE user_id = %s AND is_done = 0", (uid,))
    pending_tasks = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS total FROM flashcards WHERE user_id = %s AND next_review_date <= %s", (uid, today_str))
    due_cards = cursor.fetchone()["total"]

    conn.close()
    return render_template(
        "home.html",
        lec_count=lec_count,
        note_count=note_count,
        pending_tasks=pending_tasks,
        due_cards=due_cards
    )
    
    @app.route("/api/dashboard-overview")
    @login_required
    def dashboard_overview():
        uid = session["user_id"]
    today = vn_now().date()
    today_str = today.strftime("%Y-%m-%d")
    start_7d = (today - timedelta(days=6)).strftime("%Y-%m-%d")

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) AS total, COALESCE(SUM(is_reviewed), 0) AS done FROM lectures WHERE user_id = %s", (uid,))
    lec_row = cursor.fetchone()

    cursor.execute("SELECT COUNT(*) AS total FROM keep_notes WHERE user_id = %s", (uid,))
    note_count = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS total, COALESCE(SUM(is_done), 0) AS done FROM tasks WHERE user_id = %s", (uid,))
    task_row = cursor.fetchone()

    cursor.execute("SELECT COUNT(*) AS total FROM flashcards WHERE user_id = %s", (uid,))
    fc_total = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS due FROM flashcards WHERE user_id = %s AND next_review_date <= %s", (uid, today_str))
    fc_due = cursor.fetchone()["due"]

    # Lấy số phút học từng ngày trong 7 ngày gần nhất cho biểu đồ cột
    cursor.execute("""
        SELECT studied_date, COALESCE(SUM(minutes), 0) AS mins
        FROM study_sessions
        WHERE user_id = %s AND studied_date >= %s
        GROUP BY studied_date
    """, (uid, start_7d))
    session_map = {r["studied_date"]: int(r["mins"]) for r in cursor.fetchall()}

    # Lấy 5 công việc gần nhất hôm nay
    cursor.execute("""
        SELECT id, title, start_time, is_done
        FROM tasks
        WHERE user_id = %s AND due_date = %s
        ORDER BY is_done ASC, start_time ASC
        LIMIT 5
    """, (uid, today_str))
    today_tasks = cursor.fetchall()
    conn.close()

    daily_bars = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        iso = d.strftime("%Y-%m-%d")
        daily_bars.append({
            "label": d.strftime("%d/%m"),
            "minutes": session_map.get(iso, 0),
            "is_today": i == 0
        })

    return jsonify({
        "lectures": {"total": int(lec_row["total"]), "done": int(lec_row["done"])},
        "notes": int(note_count),
        "tasks": {"total": int(task_row["total"]), "done": int(task_row["done"])},
        "flashcards": {"total": int(fc_total), "due": int(fc_due)},
        "daily_bars": daily_bars,
        "today_tasks": today_tasks
    })


@app.route("/lectures")
@login_required
def lectures_page():
    uid = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM subjects WHERE user_id = %s ORDER BY id DESC", (uid,))
    subjects = cursor.fetchall()
    cursor.execute("""
        SELECT id, subject_id, title, file_name, mime_type, is_reviewed, extracted_text, created_at
        FROM lectures WHERE user_id = %s ORDER BY id DESC
    """, (uid,))
    rows = cursor.fetchall()
    conn.close()

    lectures = []
    for r in rows:
        txt = r.get("extracted_text") or ""
        pages = txt.count("--- Slide ")
        r["page_count"] = pages if pages > 0 else 1
        r.pop("extracted_text", None)
        lectures.append(r)

    return render_template("index.html", subjects=subjects, lectures=lectures)


@app.route("/notes")
@login_required
def notes_page():
    return render_template("notes.html")


@app.route("/calendar")
@login_required
def calendar_page():
    uid = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT lectures.id, lectures.title, subjects.name AS subject_name
        FROM lectures
        JOIN subjects ON lectures.subject_id = subjects.id
        WHERE lectures.user_id = %s
        ORDER BY subjects.name ASC, lectures.id ASC
    """, (uid,))
    lectures = cursor.fetchall()
    conn.close()
    return render_template("calendar.html", lectures=lectures)


@app.route("/pomodoro")
@login_required
def pomodoro_page():
    uid = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM subjects WHERE user_id = %s ORDER BY name ASC", (uid,))
    subjects = cursor.fetchall()
    conn.close()
    return render_template("pomodoro.html", subjects=subjects)


@app.route("/flashcards")
@login_required
def flashcards_page():
    uid = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM subjects WHERE user_id = %s ORDER BY name ASC", (uid,))
    subjects = cursor.fetchall()
    cursor.execute("""
        SELECT lectures.id, lectures.title, subjects.name AS subject_name
        FROM lectures
        JOIN subjects ON lectures.subject_id = subjects.id
        WHERE lectures.user_id = %s
        ORDER BY lectures.id DESC
    """, (uid,))
    lectures = cursor.fetchall()
    conn.close()
    return render_template("flashcards.html", subjects=subjects, lectures=lectures)


@app.route("/reminders")
@login_required
def reminders_page():
    uid = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT reminder_email FROM users WHERE id = %s", (uid,))
    row = cursor.fetchone()
    conn.close()
    gmail_ready = bool(os.environ.get("GMAIL_SENDER", "").strip() and os.environ.get("GMAIL_APP_PASSWORD", "").strip())
    return render_template(
        "reminders.html",
        reminder_email=(row["reminder_email"] if row and row["reminder_email"] else ""),
        gmail_ready=gmail_ready
    )


# ==================== API SUBJECTS & LECTURES ====================

@app.route("/api/subjects", methods=["POST"])
@login_required
def create_subject():
    uid = session["user_id"]
    name = request.form.get("name", "").strip()
    if not name:
        return jsonify({"error": "Tên môn học không được để trống"}), 400

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO subjects (user_id, name) VALUES (%s, %s)", (uid, name))
    conn.commit()
    subject_id = cursor.lastrowid
    conn.close()
    return jsonify({"id": subject_id, "name": name})


@app.route("/api/lectures", methods=["POST"])
@login_required
def create_lecture():
    uid = session["user_id"]
    subject_id = request.form.get("subject_id")
    title = request.form.get("title", "").strip()
    file = request.files.get("slide_file")

    if not subject_id or not title:
        return jsonify({"error": "Thiếu thông tin môn học hoặc tên bài giảng"}), 400

    file_name = None
    mime_type = None
    file_bytes = None
    extracted_text = ""

    if file and file.filename != "":
        if not allowed_file(file.filename):
            return jsonify({"error": "Chỉ hỗ trợ định dạng .pdf hoặc .pptx"}), 400

        file_name = secure_filename(file.filename)
        ext = file_name.rsplit(".", 1)[1].lower()
        mime_type = (
            "application/pdf" if ext == "pdf"
            else "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        )
        file_bytes = file.read()
        extracted_text = extract_slide_text_from_bytes(file_bytes, ext)

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO lectures (user_id, subject_id, title, file_name, mime_type, file_data, extracted_text)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
    """, (uid, subject_id, title, file_name, mime_type, file_bytes, extracted_text))
    conn.commit()
    lecture_id = cursor.lastrowid
    conn.close()

    return jsonify({"id": lecture_id, "title": title})


@app.route("/api/lectures/<int:lecture_id>", methods=["GET"])
@login_required
def get_lecture_detail(lecture_id):
    uid = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, subject_id, title, file_name, mime_type, extracted_text, is_reviewed
        FROM lectures WHERE id = %s AND user_id = %s
    """, (lecture_id, uid))
    lecture = cursor.fetchone()
    conn.close()

    if not lecture:
        return jsonify({"error": "Không tìm thấy bài giảng"}), 404
    return jsonify(lecture)


@app.route("/lectures/<int:lecture_id>/file")
@login_required
def serve_lecture_file(lecture_id):
    uid = session["user_id"]
    download = request.args.get("download") == "1"

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT file_name, mime_type, file_data
        FROM lectures WHERE id = %s AND user_id = %s
    """, (lecture_id, uid))
    row = cursor.fetchone()
    conn.close()

    if not row or not row["file_data"]:
        return "Bài giảng không có file đính kèm", 404

    return send_file(
        io.BytesIO(row["file_data"]),
        mimetype=row["mime_type"] or "application/octet-stream",
        as_attachment=download,
        download_name=row["file_name"] or "slide_file"
    )


@app.route("/api/lectures/<int:lecture_id>/toggle-review", methods=["POST"])
@login_required
def toggle_lecture_review(lecture_id):
    uid = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT is_reviewed FROM lectures WHERE id = %s AND user_id = %s", (lecture_id, uid))
    lecture = cursor.fetchone()
    if not lecture:
        conn.close()
        return jsonify({"error": "Không tìm thấy bài giảng"}), 404

    new_status = 0 if lecture["is_reviewed"] else 1
    cursor.execute("UPDATE lectures SET is_reviewed = %s WHERE id = %s AND user_id = %s", (new_status, lecture_id, uid))
    conn.commit()
    conn.close()
    return jsonify({"id": lecture_id, "is_reviewed": new_status})


@app.route("/api/lectures/<int:lecture_id>", methods=["DELETE"])
@login_required
def delete_lecture(lecture_id):
    uid = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM lectures WHERE id = %s AND user_id = %s", (lecture_id, uid))
    conn.commit()
    conn.close()
    return jsonify({"status": "deleted"})


# ==================== FEATURE 1: AI SLIDE TUTOR & AUTO-QUIZ ====================

@app.route("/api/ai/slide-tutor", methods=["POST"])
@login_required
def ai_slide_tutor():
    uid = session["user_id"]
    data = request.get_json()
    lecture_id = data.get("lecture_id")
    mode = data.get("mode", "chat")  # 'chat', 'summary', 'quiz'
    question = data.get("question", "").strip()

    client = get_gemini_client()
    if not client:
        return jsonify({"error": "Chưa cấu hình GEMINI_API_KEY trong Environment Variables trên Render."}), 400

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT title, extracted_text FROM lectures WHERE id = %s AND user_id = %s", (lecture_id, uid))
    lec = cursor.fetchone()
    conn.close()

    if not lec:
        return jsonify({"error": "Không tìm thấy bài giảng."}), 404

    context_text = (lec["extracted_text"] or "")[:24000]
    if mode == "summary":
        prompt = (
            f"Bạn là trợ lý học tập đại học. Hãy tóm tắt 5-7 ý cốt lõi nhất của bài giảng '{lec['title']}' "
            f"bằng tiếng Việt rõ ràng, súc tích, dùng gạch đầu dòng để sinh viên dễ ôn thi.\n\nNội dung slide:\n{context_text}"
        )
    elif mode == "quiz":
        prompt = (
            f"Dựa trên nội dung bài giảng '{lec['title']}', hãy tạo 5 câu hỏi trắc nghiệm ôn tập (mỗi câu có 4 lựa chọn A, B, C, D) "
            f"bằng tiếng Việt. Cuối cùng ghi rõ Đáp án đúng và giải thích ngắn gọn cho từng câu.\n\nNội dung slide:\n{context_text}"
        )
    else:
        if not question:
            return jsonify({"error": "Vui lòng nhập câu hỏi."}), 400
        prompt = (
            f"Bạn là trợ lý học tập đại học. Trả lời câu hỏi của sinh viên bằng tiếng Việt dựa sát vào nội dung bài giảng '{lec['title']}'. "
            f"Giải thích dễ hiểu, có ví dụ minh họa nếu cần.\n\nNội dung slide:\n{context_text}\n\nCâu hỏi: {question}"
        )

    try:
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt,
        )
        return jsonify({"answer": response.text, "lecture_title": lec["title"]})
    except Exception as e:
        return jsonify({"error": f"Lỗi gọi Gemini AI: {str(e)}"}), 500


# ==================== FEATURE 2: POMODORO & STUDY ANALYTICS ====================

@app.route("/api/pomodoro", methods=["GET"])
@login_required
def get_pomodoro_stats():
    uid = session["user_id"]
    today = vn_now().date()
    start_day = (today - timedelta(days=6)).strftime("%Y-%m-%d")
    today_str = today.strftime("%Y-%m-%d")

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT COALESCE(SUM(minutes), 0) AS total_today
        FROM study_sessions WHERE user_id = %s AND studied_date = %s
    """, (uid, today_str))
    today_mins = int(cursor.fetchone()["total_today"])

    cursor.execute("""
        SELECT COALESCE(subjects.name, 'Tập trung chung') AS subject_name,
               SUM(study_sessions.minutes) AS total_mins
        FROM study_sessions
        LEFT JOIN subjects ON study_sessions.subject_id = subjects.id
        WHERE study_sessions.user_id = %s AND study_sessions.studied_date >= %s
        GROUP BY subject_name
        ORDER BY total_mins DESC
    """, (uid, start_day))
    by_subject = cursor.fetchall()
    conn.close()

    return jsonify({
        "today_minutes": today_mins,
        "by_subject": [{"subject_name": r["subject_name"], "minutes": int(r["total_mins"])} for r in by_subject]
    })


@app.route("/api/pomodoro", methods=["POST"])
@login_required
def log_pomodoro_session():
    uid = session["user_id"]
    data = request.get_json()
    minutes = int(data.get("minutes", 25))
    subject_id = data.get("subject_id") or None
    today_str = vn_now().strftime("%Y-%m-%d")

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO study_sessions (user_id, subject_id, minutes, studied_date)
        VALUES (%s, %s, %s, %s)
    """, (uid, subject_id, minutes, today_str))
    conn.commit()
    conn.close()
    return jsonify({"status": "logged"})


# ==================== FEATURE 3: FLASHCARDS & SPACED REPETITION ====================

@app.route("/api/flashcards", methods=["GET"])
@login_required
def get_flashcards():
    uid = session["user_id"]
    today_str = vn_now().strftime("%Y-%m-%d")
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT flashcards.*, COALESCE(subjects.name, 'Chung') AS subject_name
        FROM flashcards
        LEFT JOIN subjects ON flashcards.subject_id = subjects.id
        WHERE flashcards.user_id = %s
        ORDER BY (flashcards.next_review_date <= %s) DESC, flashcards.next_review_date ASC, flashcards.id DESC
    """, (uid, today_str))
    cards = cursor.fetchall()
    conn.close()
    return jsonify({"today": today_str, "cards": cards})


@app.route("/api/flashcards", methods=["POST"])
@login_required
def create_flashcard():
    uid = session["user_id"]
    data = request.get_json()
    front = data.get("front", "").strip()
    back = data.get("back", "").strip()
    subject_id = data.get("subject_id") or None
    today_str = vn_now().strftime("%Y-%m-%d")

    if not front or not back:
        return jsonify({"error": "Vui lòng nhập đầy đủ mặt trước và mặt sau."}), 400

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO flashcards (user_id, subject_id, front, back, interval_days, next_review_date)
        VALUES (%s, %s, %s, %s, 1, %s)
    """, (uid, subject_id, front, back, today_str))
    conn.commit()
    card_id = cursor.lastrowid
    conn.close()
    return jsonify({"id": card_id, "status": "created"})


@app.route("/api/flashcards/generate-from-lecture", methods=["POST"])
@login_required
def generate_flashcards_from_lecture():
    if not get_gemini_client():
        return jsonify({"error": "Chưa cấu hình GEMINI_API_KEY."}), 500

    uid = session["user_id"]
    data = request.get_json(silent=True) or {}
    lecture_id = data.get("lecture_id")

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT title, subject_id, extracted_text FROM lectures WHERE id = %s AND user_id = %s", (lecture_id, uid))
    lec = cursor.fetchone()
    if not lec:
        conn.close()
        return jsonify({"error": "Không tìm thấy bài giảng."}), 404

    source_text = (lec["extracted_text"] or "")[:24000]
    prompt = (
        "Hãy phân tích TOÀN BỘ nội dung bài giảng dưới đây từ đầu đến cuối và tạo ra từ 15 đến 20 flashcard "
        "bao phủ đầy đủ mọi khái niệm, định nghĩa, công thức, thuật toán, mô hình và ví dụ quan trọng trong bài giảng. "
        "Không bỏ sót phần nào. Trả về DUY NHẤT một mảng JSON hợp lệ theo định dạng:\n"
        '[{"front": "Câu hỏi / Thuật ngữ / Công thức cần nhớ", "back": "Giải thích ngắn gọn, chính xác, dễ nhớ"}]\n'
        "Không thêm markdown ```json hay bất kỳ lời dẫn nào khác.\n\n"
        f"Tiêu đề bài giảng: {lec['title']}\nNội dung:\n{source_text}"
    )

    try:
        raw = call_gemini_flash(prompt)
        cleaned = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        items = json.loads(cleaned)
        today_str = vn_now().strftime("%Y-%m-%d")
        inserted = 0
        for item in items[:20]:
            front = str(item.get("front", "")).strip()
            back = str(item.get("back", "")).strip()
            if front and back:
                cursor.execute(
                    "INSERT INTO flashcards (user_id, subject_id, front, back, next_review_date) VALUES (%s, %s, %s, %s, %s)",
                    (uid, lec["subject_id"], front, back, today_str)
                )
                inserted += 1
        conn.commit()
        conn.close()
        return jsonify({"created": inserted})
    except Exception as e:
        conn.close()
        return jsonify({"error": f"Lỗi tạo flashcard AI: {str(e)}"}), 500


@app.route("/api/flashcards/generate-quiz", methods=["POST"])
@login_required
def generate_quiz_from_lecture():
    if not GEMINI_API_KEY:
        return jsonify({"error": "Chưa cấu hình GEMINI_API_KEY."}), 500

    uid = session["user_id"]
    data = request.get_json(silent=True) or {}
    lecture_id = data.get("lecture_id")
    question_count = min(max(int(data.get("count", 12)), 10), 15)
    seed_nonce = random.randint(100000, 999999)

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT title, extracted_text FROM lectures WHERE id = %s AND user_id = %s", (lecture_id, uid))
    lec = cursor.fetchone()
    conn.close()

    if not lec:
        return jsonify({"error": "Không tìm thấy bài giảng."}), 404

    source_text = (lec["extracted_text"] or "")[:24000]
    prompt = (
        f"Bạn là giảng viên đại học đang ra đề kiểm tra đánh giá năng lực thực chất cho sinh viên (Mã đề ngẫu nhiên #{seed_nonce}). "
        f"Dựa trên TOÀN BỘ nội dung bài giảng dưới đây, hãy tạo đúng {question_count} câu hỏi trắc nghiệm 4 lựa chọn (A, B, C, D) "
        "hoàn toàn mới, đa dạng góc tiếp cận (bao gồm câu hỏi hiểu bản chất, bài tập tính toán áp dụng công thức nếu slide có số liệu/công thức, "
        "và câu hỏi phân biệt các mô hình/thuật toán dễ nhầm lẫn).\n\n"
        "YÊU CẦU BẮT BUỘC VỀ PHẦN GIẢI THÍCH:\n"
        "- Trường 'explanation' phải giải thích cực kỳ cụ thể và rõ ràng:\n"
        "  + Nếu là câu tính toán: ghi rõ CÔNG THỨC gốc, từng bước thay số và kết quả cuối cùng.\n"
        "  + Nếu là câu phân biệt model/thuật toán/khái niệm: chỉ rõ vì sao đáp án đúng là chính xác và phân tích vì sao các lựa chọn nhiễu còn lại bị sai hoặc nhầm sang mô hình khác.\n"
        "- Trả về DUY NHẤT một mảng JSON hợp lệ theo đúng cấu trúc:\n"
        '[{"question": "Nội dung câu hỏi", "options": ["Lựa chọn 1", "Lựa chọn 2", "Lựa chọn 3", "Lựa chọn 4"], '
        '"correct_index": 0, "formula_or_concept": "Tên công thức hoặc khái niệm cốt lõi", '
        '"explanation": "Giải thích chi tiết từng bước tại sao đúng và tại sao các phương án khác sai"}]\n'
        "Không thêm markdown ```json hay văn bản ngoài JSON.\n\n"
        f"Bài giảng: {lec['title']}\nNội dung slide:\n{source_text}"
    )

    try:
        raw = call_gemini_flash(prompt)
        cleaned = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        questions = json.loads(cleaned)
        valid_questions = []
        for q in questions[:15]:
            opts = q.get("options", [])
            c_idx = int(q.get("correct_index", 0))
            if q.get("question") and len(opts) == 4 and 0 <= c_idx < 4:
                # Xáo trộn ngẫu nhiên thứ tự 4 đáp án trên server để chống học vẹt vị trí
                correct_text = opts[c_idx]
                shuffled_opts = list(opts)
                random.shuffle(shuffled_opts)
                new_correct_idx = shuffled_opts.index(correct_text)
                valid_questions.append({
                    "question": str(q["question"]).strip(),
                    "options": shuffled_opts,
                    "correct_index": new_correct_idx,
                    "formula_or_concept": str(q.get("formula_or_concept", "")).strip(),
                    "explanation": str(q.get("explanation", "")).strip()
                })
        random.shuffle(valid_questions)
        return jsonify({"lecture_title": lec["title"], "questions": valid_questions})
    except Exception as e:
        return jsonify({"error": f"Lỗi tạo đề kiểm tra AI: {str(e)}"}), 500

@app.route("/api/flashcards/<int:card_id>/review", methods=["POST"])
@login_required
def review_flashcard(card_id):
    uid = session["user_id"]
    data = request.get_json()
    days = int(data.get("days", 1))
    next_date = (vn_now().date() + timedelta(days=days)).strftime("%Y-%m-%d")

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE flashcards
        SET interval_days = %s, next_review_date = %s
        WHERE id = %s AND user_id = %s
    """, (days, next_date, card_id, uid))
    conn.commit()
    conn.close()
    return jsonify({"next_review_date": next_date})


@app.route("/api/flashcards/<int:card_id>", methods=["DELETE"])
@login_required
def delete_flashcard(card_id):
    uid = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM flashcards WHERE id = %s AND user_id = %s", (card_id, uid))
    conn.commit()
    conn.close()
    return jsonify({"status": "deleted"})


# ==================== FEATURE 4: TELEGRAM BOT SETTINGS & DIGEST ====================

@app.route("/api/reminders/save", methods=["POST"])
@login_required
def save_reminder_email():
    uid = session["user_id"]
    data = request.get_json()
    email = data.get("email", "").strip()

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET reminder_email = %s WHERE id = %s", (email, uid))
    conn.commit()
    conn.close()
    return jsonify({"status": "saved"})


@app.route("/api/reminders/test", methods=["POST"])
@login_required
def test_reminder_email():
    uid = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT full_name, reminder_email FROM users WHERE id = %s", (uid,))
    user = cursor.fetchone()
    conn.close()

    if not user or not user["reminder_email"]:
        return jsonify({"error": "Vui lòng lưu địa chỉ Gmail nhận thông báo trước."}), 400

    ok, msg = send_gmail_notification(
        user["reminder_email"],
        "✅ Kết nối nhắc lịch Study Hub thành công!",
        f"Xin chào {user['full_name']},\n\nStudy Hub đã kết nối thành công với Gmail của bạn và sẽ tự động gửi thư nhắc việc trước 15 phút."
    )
    if ok:
        return jsonify({"message": msg})
    return jsonify({"error": msg}), 400


@app.route("/api/reminders/daily-digest", methods=["POST"])
@login_required
def send_daily_digest():
    uid = session["user_id"]
    today_str = vn_now().strftime("%Y-%m-%d")

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT reminder_email FROM users WHERE id = %s", (uid,))
    user = cursor.fetchone()

    cursor.execute("""
        SELECT title, start_time FROM tasks
        WHERE user_id = %s AND due_date = %s AND is_done = 0
        ORDER BY start_time ASC
    """, (uid, today_str))
    tasks = cursor.fetchall()

    cursor.execute("SELECT COUNT(*) AS c FROM flashcards WHERE user_id = %s AND next_review_date <= %s", (uid, today_str))
    due_cards = cursor.fetchone()["c"]
    conn.close()

    if not user or not user["reminder_email"]:
        return jsonify({"error": "Chưa lưu địa chỉ Gmail nhận thông báo."}), 400

    lines = [f"Tóm tắt học tập hôm nay ({today_str}):\n"]
    if tasks:
        lines.append("Công việc cần làm:")
        for t in tasks:
            clean = t["title"].split("] ", 1)[-1] if "] " in t["title"] else t["title"]
            tm = f"[{t['start_time']}] " if t["start_time"] else ""
            lines.append(f"• {tm}{clean}")
    else:
        lines.append("• Không có công việc tồn đọng hôm nay.")

    lines.append(f"\nFlashcard cần ôn hôm nay: {due_cards} thẻ")

    ok, msg = send_gmail_notification(
        user["reminder_email"],
        f"📅 Lịch học Study Hub hôm nay ({today_str})",
        "\n".join(lines)
    )
    if ok:
        return jsonify({"message": "Đã gửi tổng hợp lịch học hôm nay vào Gmail của bạn!"})
    return jsonify({"error": msg}), 400


# ==================== API GOOGLE KEEP NOTES ====================

@app.route("/api/notes", methods=["GET"])
@login_required
def get_keep_notes():
    uid = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, title, content, color, is_pinned,
               DATE_FORMAT(updated_at, '%%d/%%m %%H:%%i') AS updated_str
        FROM keep_notes
        WHERE user_id = %s
        ORDER BY is_pinned DESC, updated_at DESC
    """, (uid,))
    notes = cursor.fetchall()
    conn.close()
    return jsonify(notes)


@app.route("/api/notes", methods=["POST"])
@login_required
def create_keep_note():
    uid = session["user_id"]
    data = request.get_json()
    title = data.get("title", "").strip()
    content = data.get("content", "").strip()
    color = data.get("color", "default")
    is_pinned = 1 if data.get("is_pinned") else 0

    if not title and not content:
        return jsonify({"error": "Ghi chú trống"}), 400

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO keep_notes (user_id, title, content, color, is_pinned)
        VALUES (%s, %s, %s, %s, %s)
    """, (uid, title, content, color, is_pinned))
    conn.commit()
    note_id = cursor.lastrowid
    conn.close()
    return jsonify({"id": note_id, "status": "created"})


@app.route("/api/notes/<int:note_id>", methods=["PUT"])
@login_required
def update_keep_note(note_id):
    uid = session["user_id"]
    data = request.get_json()
    title = data.get("title", "").strip()
    content = data.get("content", "").strip()
    color = data.get("color", "default")
    is_pinned = 1 if data.get("is_pinned") else 0

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE keep_notes
        SET title = %s, content = %s, color = %s, is_pinned = %s
        WHERE id = %s AND user_id = %s
    """, (title, content, color, is_pinned, note_id, uid))
    conn.commit()
    conn.close()
    return jsonify({"status": "updated"})


@app.route("/api/notes/<int:note_id>", methods=["DELETE"])
@login_required
def delete_keep_note(note_id):
    uid = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM keep_notes WHERE id = %s AND user_id = %s", (note_id, uid))
    conn.commit()
    conn.close()
    return jsonify({"status": "deleted"})


# ==================== API CALENDAR / DAILY TASKS ====================

@app.route("/api/tasks", methods=["GET"])
@login_required
def get_tasks():
    uid = session["user_id"]
    date_filter = request.args.get("date")
    conn = get_db_connection()
    cursor = conn.cursor()

    if date_filter:
        cursor.execute("""
            SELECT tasks.*, lectures.title AS lecture_title
            FROM tasks
            LEFT JOIN lectures ON tasks.lecture_id = lectures.id
            WHERE tasks.user_id = %s AND tasks.due_date = %s
            ORDER BY tasks.is_done ASC, tasks.start_time ASC, tasks.id ASC
        """, (uid, date_filter))
        rows = cursor.fetchall()
        conn.close()
        return jsonify(rows)

    cursor.execute("SELECT id, due_date, is_done FROM tasks WHERE user_id = %s", (uid,))
    rows = cursor.fetchall()
    conn.close()
    return jsonify(rows)


@app.route("/api/tasks", methods=["POST"])
@login_required
def create_task():
    uid = session["user_id"]
    data = request.get_json()
    title = data.get("title", "").strip()
    due_date = data.get("due_date", "").strip()
    start_time = data.get("start_time") or None
    lecture_id = data.get("lecture_id") or None

    if not title or not due_date:
        return jsonify({"error": "Thiếu tên công việc hoặc ngày thực hiện"}), 400

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO tasks (user_id, title, due_date, start_time, lecture_id, notified)
        VALUES (%s, %s, %s, %s, %s, 0)
    """, (uid, title, due_date, start_time, lecture_id))
    conn.commit()
    task_id = cursor.lastrowid
    conn.close()
    return jsonify({"id": task_id, "status": "created"})


@app.route("/api/tasks/<int:task_id>/toggle", methods=["POST"])
@login_required
def toggle_task(task_id):
    uid = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT is_done FROM tasks WHERE id = %s AND user_id = %s", (task_id, uid))
    task = cursor.fetchone()
    if not task:
        conn.close()
        return jsonify({"error": "Không tìm thấy công việc"}), 404

    new_status = 0 if task["is_done"] else 1
    cursor.execute("UPDATE tasks SET is_done = %s WHERE id = %s AND user_id = %s", (new_status, task_id, uid))
    conn.commit()
    conn.close()
    return jsonify({"id": task_id, "is_done": new_status})


@app.route("/api/tasks/<int:task_id>", methods=["DELETE"])
@login_required
def delete_task(task_id):
    uid = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM tasks WHERE id = %s AND user_id = %s", (task_id, uid))
    conn.commit()
    conn.close()
    return jsonify({"status": "deleted"})


if __name__ == "__main__":
    app.run(debug=True, port=5000)