import io
import os
from functools import wraps
import pymupdf
from pptx import Presentation
from flask import (
    Flask, render_template, request, jsonify,
    redirect, url_for, session, send_file
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from database import get_db_connection, init_db

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "study-hub-secret-key-2026")
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50MB max upload
ALLOWED_EXTENSIONS = {"pdf", "pptx"}

with app.app_context():
    init_db()


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


# Tìm và thay thế hàm extract_slide_text_from_bytes trong app.py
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


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Chưa đăng nhập"}), 401
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated


# ==================== AUTHENTICATION ====================

@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("index"))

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
            return redirect(url_for("index"))
        error = "Tên đăng nhập hoặc mật khẩu không đúng."

    return render_template("login.html", mode="login", error=error)


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("index"))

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
                return redirect(url_for("index"))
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
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) AS total FROM lectures WHERE user_id = %s", (uid,))
    lec_count = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS total FROM keep_notes WHERE user_id = %s", (uid,))
    note_count = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS total FROM tasks WHERE user_id = %s AND is_done = 0", (uid,))
    pending_tasks = cursor.fetchone()["total"]

    conn.close()
    return render_template(
        "home.html",
        lec_count=lec_count,
        note_count=note_count,
        pending_tasks=pending_tasks
    )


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


# ==================== API SUBJECTS & LECTURES (MYSQL LONGBLOB) ====================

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
    color = data.get("color", "#ffffff")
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
    color = data.get("color", "#ffffff")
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