from flask import Blueprint, render_template, request, redirect, url_for, session, flash, jsonify
from werkzeug.security import check_password_hash
from database import get_db
from utils import log_audit, login_required

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session and request.method == "GET":
        return redirect(url_for("auth.portal_redirect"))

    if request.method == "POST":
        portal_type = request.form.get("portal_type", "student").strip()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Please enter both your ID/Username and Password.", "danger")
            return render_template("login.html", active_tab=portal_type)

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE LOWER(username) = LOWER(?) AND is_active = 1",
            (username,),
        ).fetchone()

        if not user or not check_password_hash(user["password_hash"], password):
            conn.close()
            flash("Invalid credentials. Please verify your ID/Username and Password.", "danger")
            return render_template("login.html", active_tab=portal_type)

        allowed_roles_map = {
            "student": ["student"],
            "office": ["adviser", "office"],
            "admin": ["registrar", "admin"],
        }
        if user["role"] not in allowed_roles_map.get(portal_type, []):
            conn.close()
            flash(
                f"Account '{user['username']}' belongs to a different portal. Please select the matching portal tab.",
                "warning",
            )
            return render_template("login.html", active_tab=portal_type)

        session.clear()
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        session["full_name"] = user["full_name"]
        session["role"] = user["role"]
        session["office_key"] = user["office_key"]
        session["office_title"] = user["office_title"]

        log_audit(conn, "Portal Login", f"{user['username']} ({user['role']})", f"Logged in via {portal_type} portal.")
        conn.commit()
        conn.close()

        flash(f"Welcome back, {user['full_name']}!", "success")
        return redirect(url_for("auth.portal_redirect"))

    return render_template("login.html", active_tab="student")


@auth_bp.route("/portal")
def portal_redirect():
    role = session.get("role")
    if role == "student":
        return redirect(url_for("student.dashboard"))
    if role in ("adviser", "office"):
        return redirect(url_for("office.dashboard"))
    if role in ("registrar", "admin"):
        return redirect(url_for("admin.dashboard"))
    return redirect(url_for("auth.login"))


@auth_bp.route("/logout", methods=["POST", "GET"])
def logout():
    if "user_id" in session:
        conn = get_db()
        log_audit(conn, "Portal Logout", f"{session.get('username')} ({session.get('role')})", "Ended session cleanly.")
        conn.commit()
        conn.close()
    session.clear()
    flash("You have been safely logged out of the WIC Portal.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/notifications/mark-read", methods=["POST"])
@login_required()
def mark_notifications_read():
    conn = get_db()
    conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (session["user_id"],))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})
