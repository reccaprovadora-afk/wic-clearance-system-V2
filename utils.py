import os
import uuid
from datetime import datetime
from functools import wraps
from flask import session, redirect, url_for, flash, request
from werkzeug.utils import secure_filename
from config import Config
from database import get_db


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in Config.ALLOWED_EXTENSIONS


def save_uploaded_file(file_storage, prefix="doc"):
    if not file_storage or not file_storage.filename:
        return None, None, None
    orig_name = secure_filename(file_storage.filename)
    if not allowed_file(orig_name):
        return None, None, "Invalid file type. Only PDF, JPG, JPEG, and PNG files are allowed."
    ext = orig_name.rsplit(".", 1)[1].lower()
    unique_name = f"{prefix}_{uuid.uuid4().hex[:12]}.{ext}"
    save_path = os.path.join(Config.UPLOAD_FOLDER, unique_name)
    file_storage.save(save_path)
    return unique_name, orig_name, None


def log_audit(conn, action, target_info, details):
    actor_username = session.get("username", "system")
    actor_name = session.get("full_name", "System")
    actor_role = session.get("role", "system")
    conn.execute(
        """INSERT INTO audit_logs (actor_username, actor_name, actor_role, action, target_info, details, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (actor_username, actor_name, actor_role, action, target_info, details, now_str()),
    )


def create_notification(conn, user_id, title, message, category="info"):
    conn.execute(
        """INSERT INTO notifications (user_id, title, message, category, is_read, created_at)
           VALUES (?, ?, ?, ?, 0, ?)""",
        (user_id, title, message, category, now_str()),
    )


def get_selected_term(conn):
    requested_term_id = request.args.get("term_id", type=int) or session.get("selected_term_id")
    if requested_term_id:
        term = conn.execute("SELECT * FROM terms WHERE id = ?", (requested_term_id,)).fetchone()
        if term:
            session["selected_term_id"] = term["id"]
            return term
    active = conn.execute("SELECT * FROM terms WHERE is_active = 1 ORDER BY id DESC LIMIT 1").fetchone()
    if not active:
        active = conn.execute("SELECT * FROM terms ORDER BY id DESC LIMIT 1").fetchone()
    if active:
        session["selected_term_id"] = active["id"]
    return active


def login_required(roles=None):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in to access your portal.", "warning")
                return redirect(url_for("auth.login"))
            if roles and session.get("role") not in roles:
                flash("Access denied: You do not have permission for that portal.", "danger")
                return redirect(url_for("auth.portal_redirect"))
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def recompute_enrollment_readiness(conn, student_id, term_id):
    steps = conn.execute(
        "SELECT status FROM clearance_steps WHERE student_id = ? AND term_id = ?",
        (student_id, term_id),
    ).fetchall()
    enr = conn.execute(
        "SELECT * FROM student_enrollments WHERE student_id = ? AND term_id = ?",
        (student_id, term_id),
    ).fetchone()
    if not enr or not steps:
        return
    if enr["enrollment_status"] == "OFFICIALLY ENROLLED":
        return
    all_approved = all(s["status"] == "Approved" for s in steps)
    new_status = "Ready for Enrollment" if all_approved else "Pending Clearance"
    if enr["enrollment_status"] != new_status:
        conn.execute(
            "UPDATE student_enrollments SET enrollment_status = ? WHERE id = ?",
            (new_status, enr["id"]),
        )
