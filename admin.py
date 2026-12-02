import csv
import io
from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash
from config import Config
from database import get_db, init_db
from utils import (
    login_required,
    get_selected_term,
    log_audit,
    create_notification,
    recompute_enrollment_readiness,
    now_str,
)

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/dashboard")
@login_required(roles=["registrar", "admin"])
def dashboard():
    conn = get_db()
    term = get_selected_term(conn)
    is_active_term = bool(term["is_active"])
    is_super_admin = session.get("role") == "admin"

    q = request.args.get("q", "").strip()
    f_program = request.args.get("program", "").strip()
    f_year = request.args.get("year_level", "").strip()
    f_section = request.args.get("section", "").strip()
    f_status = request.args.get("status", "").strip()

    students_raw = conn.execute(
        """SELECT u.id AS student_id, u.username, u.full_name, u.is_active,
                  se.id AS enrollment_id, se.program_code, se.year_level, se.section_name,
                  se.enrollment_status, se.enrolled_at, se.enrolled_by, se.verification_code,
                  ta.total_assessment, ta.total_paid, ta.balance, ta.status AS tuition_status,
                  (SELECT COUNT(*) FROM clearance_steps cs
                   WHERE cs.student_id = u.id AND cs.term_id = se.term_id AND cs.status = 'Approved') AS approved_steps
           FROM users u
           JOIN student_enrollments se ON se.student_id = u.id AND se.term_id = ?
           LEFT JOIN tuition_accounts ta ON ta.student_id = u.id AND ta.term_id = se.term_id
           WHERE u.role = 'student'
           ORDER BY u.full_name ASC""",
        (term["id"],),
    ).fetchall()

    all_steps = conn.execute(
        "SELECT * FROM clearance_steps WHERE term_id = ? ORDER BY student_id, step_number ASC",
        (term["id"],),
    ).fetchall()
    steps_by_student = {}
    for st in all_steps:
        steps_by_student.setdefault(st["student_id"], []).append(dict(st))

    cor_all = conn.execute("SELECT * FROM cor_subjects WHERE term_id = ? ORDER BY id", (term["id"],)).fetchall()
    cor_by_student = {}
    for c in cor_all:
        cor_by_student.setdefault(c["student_id"], []).append(dict(c))

    filtered_students = []
    for s in students_raw:
        if q and q.lower() not in s["username"].lower() and q.lower() not in s["full_name"].lower():
            continue
        if f_program and s["program_code"] != f_program:
            continue
        if f_year and s["year_level"] != f_year:
            continue
        if f_section and s["section_name"] != f_section:
            continue
        if f_status and s["enrollment_status"] != f_status:
            continue
        filtered_students.append(s)

    bottleneck = []
    for meta in Config.CLEARANCE_STEPS:
        snum = meta["step_number"]
        pending_cnt = sum(
            1 for st in all_steps
            if st["step_number"] == snum and st["status"] in ("Pending", "Submitted / Under Review", "Returned with Remarks", "Clearance Hold")
        )
        approved_cnt = sum(1 for st in all_steps if st["step_number"] == snum and st["status"] == "Approved")
        bottleneck.append({
            "step_number": snum,
            "title": meta["title"],
            "pending": pending_cnt,
            "approved": approved_cnt,
        })

    staff_accounts = conn.execute(
        "SELECT * FROM users WHERE role != 'student' ORDER BY role, full_name"
    ).fetchall()
    all_accounts = conn.execute(
        "SELECT * FROM users ORDER BY role, full_name"
    ).fetchall()
    programs = conn.execute("SELECT * FROM programs ORDER BY level_group, code").fetchall()
    sections = conn.execute(
        """SELECT s.*, p.code AS program_code, p.level_group
           FROM sections s JOIN programs p ON p.id = s.program_id
           ORDER BY p.level_group, p.code, s.year_level, s.name"""
    ).fetchall()

    doc_requests = conn.execute(
        """SELECT dr.*, u.username, u.full_name, se.program_code, se.year_level, se.section_name
           FROM document_requests dr
           JOIN users u ON u.id = dr.student_id
           JOIN student_enrollments se ON se.student_id = u.id AND se.term_id = dr.term_id
           WHERE dr.term_id = ?
           ORDER BY dr.id DESC""",
        (term["id"],),
    ).fetchall()

    audit_logs = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 60").fetchall()

    kpis = {
        "total_students": len(students_raw),
        "pending_reviews": sum(1 for s in students_raw if s["enrollment_status"] == "Pending Clearance"),
        "ready_enrollment": sum(1 for s in students_raw if s["enrollment_status"] == "Ready for Enrollment"),
        "officially_enrolled": sum(1 for s in students_raw if s["enrollment_status"] == "OFFICIALLY ENROLLED"),
    }

    conn.close()
    return render_template(
        "admin_dashboard.html",
        term=term,
        is_active_term=is_active_term,
        is_super_admin=is_super_admin,
        students=filtered_students,
        all_students=students_raw,
        steps_by_student=steps_by_student,
        cor_by_student=cor_by_student,
        bottleneck=bottleneck,
        staff_accounts=staff_accounts,
        all_accounts=all_accounts,
        programs=programs,
        sections=sections,
        doc_requests=doc_requests,
        audit_logs=audit_logs,
        clearance_meta=Config.CLEARANCE_STEPS,
        filters={"q": q, "program": f_program, "year_level": f_year, "section": f_section, "status": f_status},
        kpis=kpis,
    )


@admin_bp.route("/enroll/confirm/<int:student_id>", methods=["POST"])
@login_required(roles=["registrar", "admin"])
def confirm_official_enrollment(student_id):
    conn = get_db()
    term = get_selected_term(conn)
    if not term["is_active"]:
        conn.close()
        flash("Archived terms cannot be modified.", "warning")
        return redirect(url_for("admin.dashboard", term_id=term["id"]))

    steps = conn.execute(
        "SELECT status FROM clearance_steps WHERE student_id = ? AND term_id = ?",
        (student_id, term["id"]),
    ).fetchall()
    if not steps or not all(s["status"] == "Approved" for s in steps):
        conn.close()
        flash("All 8 clearance steps must be Approved before stamping OFFICIALLY ENROLLED.", "danger")
        return redirect(url_for("admin.dashboard"))

    student = conn.execute("SELECT * FROM users WHERE id = ?", (student_id,)).fetchone()
    ts = now_str()
    approver = f"{session['full_name']} ({session['role'].title()})"

    conn.execute(
        """UPDATE student_enrollments
           SET enrollment_status = 'OFFICIALLY ENROLLED',
               enrolled_at = ?,
               enrolled_by = ?
           WHERE student_id = ? AND term_id = ?""",
        (ts, approver, student_id, term["id"]),
    )
    create_notification(
        conn,
        student_id,
        "OFFICIALLY ENROLLED Confirmed!",
        f"Your enrollment for {term['name']} has been officially approved by {approver}. You may now print your official confirmation.",
        "success",
    )
    log_audit(
        conn,
        "OFFICIALLY ENROLLED Approved",
        f"{student['username']} ({student['full_name']})",
        f"Confirmed OFFICIALLY ENROLLED for {term['code']} by {approver}.",
    )
    conn.commit()
    conn.close()

    flash(f"{student['full_name']} is now OFFICIALLY ENROLLED!", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/clearance/override/<int:student_id>", methods=["POST"])
@login_required(roles=["admin"])
def admin_override_clearance(student_id):
    conn = get_db()
    term = get_selected_term(conn)
    if not term["is_active"]:
        conn.close()
        flash("Archived terms cannot be modified.", "warning")
        return redirect(url_for("admin.dashboard", term_id=term["id"]))

    reason = request.form.get("override_reason", "").strip()
    if not reason:
        conn.close()
        flash("An explicit administrative justification is required for a clearance override.", "danger")
        return redirect(url_for("admin.dashboard"))

    student = conn.execute("SELECT * FROM users WHERE id = ?", (student_id,)).fetchone()
    ts = now_str()
    actor = f"{session['full_name']} (Admin Override)"

    conn.execute(
        """UPDATE clearance_steps
           SET status = 'Approved',
               office_remarks = ?,
               deficiency_tag = NULL,
               hold_reason = NULL,
               reviewed_by = ?,
               updated_at = ?
           WHERE student_id = ? AND term_id = ? AND status != 'Approved'""",
        (f"ADMIN OVERRIDE: {reason}", actor, ts, student_id, term["id"]),
    )
    recompute_enrollment_readiness(conn, student_id, term["id"])
    create_notification(
        conn,
        student_id,
        "Administrative Clearance Override Applied",
        f"All remaining clearance steps were approved via Admin Override ({reason}).",
        "warning",
    )
    log_audit(
        conn,
        "Admin Clearance Override",
        f"{student['username']} ({student['full_name']})",
        f"Approved all steps for {term['code']}. Reason: {reason}",
    )
    conn.commit()
    conn.close()

    flash(f"Admin override applied for {student['full_name']}. Ready for OFFICIALLY ENROLLED confirmation.", "warning")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/users/reset-password", methods=["POST"])
@login_required(roles=["admin"])
def reset_user_password():
    conn = get_db()
    user_id = request.form.get("user_id", type=int)
    new_password = request.form.get("new_password", "").strip()

    if not user_id or len(new_password) < 6:
        conn.close()
        flash("Select an account and enter a new password (minimum 6 characters).", "danger")
        return redirect(url_for("admin.dashboard"))

    target = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not target:
        conn.close()
        flash("User account not found.", "danger")
        return redirect(url_for("admin.dashboard"))

    conn.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(new_password), user_id),
    )
    log_audit(
        conn,
        "Password Reset (Admin)",
        f"{target['username']} ({target['full_name']} - {target['role']})",
        "Account credentials updated by System Administrator.",
    )
    conn.commit()
    conn.close()

    flash(f"Password updated for {target['full_name']} ({target['username']}).", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/students/create", methods=["POST"])
@login_required(roles=["admin"])
def create_student():
    conn = get_db()
    term = get_selected_term(conn)
    if not term["is_active"]:
        conn.close()
        flash("Switch to the Active Term before enrolling new students.", "warning")
        return redirect(url_for("admin.dashboard", term_id=term["id"]))

    student_no = request.form.get("username", "").strip()
    full_name = request.form.get("full_name", "").strip()
    program_code = request.form.get("program_code", "").strip()
    year_level = request.form.get("year_level", "").strip()
    section_name = request.form.get("section_name", "").strip()
    password = request.form.get("password", "").strip() or "Student@2026"
    initial_balance = request.form.get("initial_balance", type=float) or 0.0
    default_subject = request.form.get("default_subject", "").strip()

    if not all([student_no, full_name, program_code, year_level, section_name]):
        conn.close()
        flash("Student ID, Full Name, Program/Strand, Year/Grade Level, and Section are required.", "danger")
        return redirect(url_for("admin.dashboard"))

    exists = conn.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (student_no,)).fetchone()
    if exists:
        conn.close()
        flash(f"Student ID '{student_no}' already exists.", "danger")
        return redirect(url_for("admin.dashboard"))

    ts = now_str()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO users (username, password_hash, full_name, role, program_code, year_level, section_name, is_active, created_at)
           VALUES (?, ?, ?, 'student', ?, ?, ?, 1, ?)""",
        (student_no, generate_password_hash(password), full_name, program_code, year_level, section_name, ts),
    )
    uid = cur.lastrowid

    vcode = f"WIC-{term['code'].replace('-', '')[:4]}-{student_no.replace('-', '')}"
    cur.execute(
        """INSERT INTO student_enrollments
           (student_id, term_id, program_code, year_level, section_name, enrollment_status, verification_code)
           VALUES (?, ?, ?, ?, ?, 'Pending Clearance', ?)""",
        (uid, term["id"], program_code, year_level, section_name, vcode),
    )

    for st in Config.CLEARANCE_STEPS:
        init_status = "Pending" if st["step_number"] == 1 else "Locked"
        cur.execute(
            """INSERT INTO clearance_steps
               (student_id, term_id, step_number, office_key, office_title, status, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (uid, term["id"], st["step_number"], st["office_key"], st["title"], init_status, ts),
        )

    bal = max(0.0, round(initial_balance, 2))
    cur.execute(
        """INSERT INTO tuition_accounts (student_id, term_id, total_assessment, total_paid, balance, status, updated_at)
           VALUES (?, ?, ?, 0.0, ?, ?, ?)""",
        (uid, term["id"], bal, bal, "Unpaid" if bal > 0 else "Fully Paid", ts),
    )
    if bal > 0:
        cur.execute(
            """INSERT INTO tuition_ledger (student_id, term_id, entry_type, description, reference_no, amount, recorded_by, created_at)
               VALUES (?, ?, 'Assessment', 'Initial Term Tuition Assessment', ?, ?, ?, ?)""",
            (uid, term["id"], f"ASSESS-{student_no}", bal, session["full_name"], ts),
        )

    if default_subject:
        cur.execute(
            """INSERT INTO cor_subjects
               (student_id, term_id, subject_code, subject_title, units, section_name, schedule_room, faculty_name, updated_at)
               VALUES (?, ?, ?, ?, 3.0, ?, 'TBA / Main Campus', 'Assigned Faculty', ?)""",
            (uid, term["id"], f"{program_code}-101", default_subject, section_name, ts),
        )

    log_audit(conn, "Student Account Created", f"{student_no} ({full_name})", f"{program_code} | {year_level} | {section_name} | Initial Bal: PHP {bal:,.2f}")
    conn.commit()
    conn.close()

    flash(f"Student account created for {full_name} ({student_no}).", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/students/import-csv", methods=["POST"])
@login_required(roles=["admin"])
def import_students_csv():
    conn = get_db()
    term = get_selected_term(conn)
    if not term["is_active"]:
        conn.close()
        flash("Switch to the Active Term before importing students.", "warning")
        return redirect(url_for("admin.dashboard", term_id=term["id"]))

    csv_file = request.files.get("csv_file")
    if not csv_file or not csv_file.filename.lower().endswith(".csv"):
        conn.close()
        flash("Please upload a valid .csv file.", "danger")
        return redirect(url_for("admin.dashboard"))

    content = csv_file.read().decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(content))
    created, skipped = 0, []
    ts = now_str()

    for idx, row in enumerate(reader, start=2):
        sid = (row.get("student_id") or "").strip()
        fname = (row.get("full_name") or "").strip()
        pcode = (row.get("program_code") or "").strip()
        ylvl = (row.get("year_level") or "").strip()
        sec = (row.get("section_name") or "").strip()
        pwd = (row.get("password") or "Student@2026").strip()
        try:
            bal = max(0.0, float(row.get("initial_balance") or 0))
        except ValueError:
            bal = 0.0

        if not all([sid, fname, pcode, ylvl, sec]):
            skipped.append(f"Row {idx}: missing required column")
            continue

        if conn.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (sid,)).fetchone():
            skipped.append(f"Row {idx} ({sid}): duplicate ID")
            continue

        cur = conn.cursor()
        cur.execute(
            """INSERT INTO users (username, password_hash, full_name, role, program_code, year_level, section_name, is_active, created_at)
               VALUES (?, ?, ?, 'student', ?, ?, ?, 1, ?)""",
            (sid, generate_password_hash(pwd), fname, pcode, ylvl, sec, ts),
        )
        uid = cur.lastrowid
        vcode = f"WIC-{term['code'].replace('-', '')[:4]}-{sid.replace('-', '')}"
        cur.execute(
            """INSERT INTO student_enrollments
               (student_id, term_id, program_code, year_level, section_name, enrollment_status, verification_code)
               VALUES (?, ?, ?, ?, ?, 'Pending Clearance', ?)""",
            (uid, term["id"], pcode, ylvl, sec, vcode),
        )
        for st in Config.CLEARANCE_STEPS:
            cur.execute(
                """INSERT INTO clearance_steps
                   (student_id, term_id, step_number, office_key, office_title, status, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (uid, term["id"], st["step_number"], st["office_key"], st["title"], "Pending" if st["step_number"] == 1 else "Locked", ts),
            )
        cur.execute(
            """INSERT INTO tuition_accounts (student_id, term_id, total_assessment, total_paid, balance, status, updated_at)
               VALUES (?, ?, ?, 0.0, ?, ?, ?)""",
            (uid, term["id"], bal, bal, "Unpaid" if bal > 0 else "Fully Paid", ts),
        )
        if bal > 0:
            cur.execute(
                """INSERT INTO tuition_ledger (student_id, term_id, entry_type, description, reference_no, amount, recorded_by, created_at)
                   VALUES (?, ?, 'Assessment', 'CSV Import Initial Assessment', ?, ?, ?, ?)""",
                (uid, term["id"], f"ASSESS-{sid}", bal, session["full_name"], ts),
            )
        created += 1

    if created:
        log_audit(conn, "CSV Bulk Student Import", f"{created} student(s) imported", f"Skipped rows: {len(skipped)}")
    conn.commit()
    conn.close()

    msg = f"CSV Import finished: {created} student(s) created."
    if skipped:
        msg += f" Skipped {len(skipped)} row(s): " + "; ".join(skipped[:4])
    flash(msg, "success" if created else "warning")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/staff/create", methods=["POST"])
@login_required(roles=["admin"])
def create_staff():
    conn = get_db()
    username = request.form.get("username", "").strip()
    full_name = request.form.get("full_name", "").strip()
    role = request.form.get("role", "office").strip()
    office_key = request.form.get("office_key", "").strip()
    password = request.form.get("password", "").strip() or "Office@2026"
    program_code = request.form.get("program_code", "").strip() or None
    year_level = request.form.get("year_level", "").strip() or None
    section_name = request.form.get("section_name", "").strip() or None
    assigned_subject = request.form.get("assigned_subject", "").strip() or None

    step_titles = {s["office_key"]: s["title"] for s in Config.CLEARANCE_STEPS}
    office_title = step_titles.get(office_key, "WIC Administrative Office")

    if not username or not full_name or role not in ("adviser", "office", "registrar", "admin"):
        conn.close()
        flash("Username, Full Name, and valid Role are required.", "danger")
        return redirect(url_for("admin.dashboard"))

    if conn.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone():
        conn.close()
        flash(f"Username '{username}' already exists.", "danger")
        return redirect(url_for("admin.dashboard"))

    conn.execute(
        """INSERT INTO users (username, password_hash, full_name, role, office_key, office_title,
           program_code, year_level, section_name, assigned_subject, is_active, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)""",
        (username, generate_password_hash(password), full_name, role, office_key or None, office_title,
         program_code, year_level, section_name, assigned_subject, now_str()),
    )
    log_audit(conn, "Staff/Office Account Created", f"{username} ({full_name})", f"Role: {role} | Office: {office_title}")
    conn.commit()
    conn.close()

    flash(f"Account '{username}' ({office_title}) created.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/academics/create", methods=["POST"])
@login_required(roles=["admin"])
def create_program_or_section():
    conn = get_db()
    kind = request.form.get("kind", "program")
    if kind == "program":
        level_group = request.form.get("level_group", "College").strip()
        code = request.form.get("code", "").strip().upper()
        name = request.form.get("name", "").strip()
        if not code or not name:
            conn.close()
            flash("Program/Strand code and full name are required.", "danger")
            return redirect(url_for("admin.dashboard"))
        if conn.execute("SELECT id FROM programs WHERE LOWER(code) = LOWER(?)", (code,)).fetchone():
            conn.close()
            flash(f"Program/Strand '{code}' already exists.", "warning")
            return redirect(url_for("admin.dashboard"))
        conn.execute(
            "INSERT INTO programs (level_group, code, name, created_at) VALUES (?, ?, ?, ?)",
            (level_group, code, name, now_str()),
        )
        log_audit(conn, "Program/Strand Added", f"{code} ({level_group})", name)
        flash(f"Added {level_group} program/strand {code}.", "success")
    else:
        program_id = request.form.get("program_id", type=int)
        year_level = request.form.get("year_level", "").strip()
        section_name = request.form.get("section_name", "").strip()
        if not program_id or not year_level or not section_name:
            conn.close()
            flash("Program, Year/Grade Level, and Section Name are required.", "danger")
            return redirect(url_for("admin.dashboard"))
        try:
            conn.execute(
                "INSERT INTO sections (program_id, year_level, name) VALUES (?, ?, ?)",
                (program_id, year_level, section_name),
            )
            log_audit(conn, "Section Added", section_name, f"Program ID {program_id} | {year_level}")
            flash(f"Added section {section_name} ({year_level}).", "success")
        except Exception:
            flash("That section already exists for the chosen program and year level.", "warning")

    conn.commit()
    conn.close()
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/demo/reset", methods=["POST"])
@login_required(roles=["admin"])
def reset_demo_data():
    init_db(force_reset=True)
    flash("Database reset and re-seeded with fresh WIC capstone demo records.", "info")
    return redirect(url_for("admin.dashboard"))
