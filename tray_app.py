import os
import threading
import webbrowser
from datetime import datetime, timedelta
from PIL import Image, ImageDraw
import pystray
from apscheduler.schedulers.background import BackgroundScheduler
from plyer import notification

from app import app
from database import get_db_connection, init_db

PORT = 5000
URL = f"http://127.0.0.1:{PORT}"


def create_tray_icon_image():
    img = Image.new("RGB", (64, 64), color="#0f172a")
    draw = ImageDraw.Draw(img)
    draw.rectangle([14, 14, 50, 50], outline="#ffffff", width=4)
    draw.line([22, 26, 42, 26], fill="#ffffff", width=3)
    draw.line([22, 34, 36, 34], fill="#ffffff", width=3)
    return img


def check_upcoming_tasks():
    """Quét MySQL mỗi phút để gửi thông báo trước 15 phút hoặc đúng giờ."""
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    target_time = (now + timedelta(minutes=15)).strftime("%H:%M")
    current_time = now.strftime("%H:%M")

    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, title, start_time FROM tasks
            WHERE due_date = %s
              AND is_done = 0
              AND notified = 0
              AND start_time IS NOT NULL
              AND (start_time = %s OR start_time = %s)
        """, (today_str, current_time, target_time))
        tasks = cursor.fetchall()

        for t in tasks:
            prefix = "Sắp tới giờ (15p nữa)" if t["start_time"] == target_time else "Đến giờ thực hiện"
            notification.notify(
                title=f"Study Hub — {prefix}",
                message=f"[{t['start_time']}] {t['title']}",
                app_name="Study Hub",
                timeout=10
            )
            cursor.execute("UPDATE tasks SET notified = 1 WHERE id = %s", (t["id"],))

        conn.commit()
        conn.close()
    except Exception as e:
        print(f"Lỗi kiểm tra lịch nền: {e}")


def run_flask():
    app.run(host="127.0.0.1", port=PORT, debug=False, use_reloader=False)


def open_workspace(icon, item):
    webbrowser.open(URL)


def open_notes(icon, item):
    webbrowser.open(f"{URL}/notes")


def open_calendar(icon, item):
    webbrowser.open(f"{URL}/calendar")


def quit_app(icon, item):
    icon.stop()
    os._exit(0)


if __name__ == "__main__":
    init_db()

    scheduler = BackgroundScheduler()
    scheduler.add_job(check_upcoming_tasks, "interval", seconds=60)
    scheduler.start()

    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()

    menu = pystray.Menu(
        pystray.MenuItem("Mở Bài giảng", open_workspace, default=True),
        pystray.MenuItem("Mở Ghi chú", open_notes),
        pystray.MenuItem("Mở Lịch", open_calendar),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Thoát Study Hub", quit_app)
    )

    tray_icon = pystray.Icon("StudyHub", create_tray_icon_image(), "Study Hub (Đang chạy ngầm)", menu)
    tray_icon.run()