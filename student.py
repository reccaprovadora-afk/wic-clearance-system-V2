import uuid
from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from config import Config
from database import get_db
from utils import (
    login_required,
    get_selected_term,
    save_uploaded_file,
    log_audit,
    create_notification,
    now_str,
)

student_bp = Blueprint("student", __name__, url_prefix="/student")


@student_bp.route("/dashboard")
@login_required(roles=["student"])
def dashboard():
    conn = get_db()
    student_id = session["user_id"]
    term = get_selected_term(conn)
    is_active_term = bool(term["is_active"])

    student = conn.execute("SELECT * FROM users WHERE id = ?", (student_id,)).fetchone()
    enrollment = conn.execute(
        "SELECT * FROM student_enrollments WHERE student_id = ? AND term_id = ?",
        (student_id, term["id"]),
    ).fetchone()

    steps = conn.execute(
        "SELECT * FROM clearance_steps WHERE student_id = ? AND term_id = ? ORDER BY step_number ASC",
        (student_id, term["id"]),
    ).fetchall()

    step_meta = {s["step_number"]: s for s in Config.CLEARANCE_STEPS}

    cor_subjects = conn.execute(
        "SELECT * FROM cor_subjects WHERE student_id = ? AND term_id = ? ORDER BY id ASC",
        (student_id, term["id"]),
    ).fetchall()
    total_units = sum(float(s["units"]) for s in cor_subjects)

    tuition = conn.execute(
        "SELECT * FROM tuition_accounts WHERE student_id = ? AND term_id = ?",
        (student_id, term["id"]),
    ).fetchone()
    ledger = conn.execute(
        "SELECT * FROM tuition_ledger WHERE student_id = ? AND term_id = ? ORDER BY id DESC",
        (student_id, term["id"]),
    ).fetchall()

    doc_requests = conn.execute(
        "SELECT * FROM document_requests WHERE student_id = ? AND term_id = ? ORDER BY id DESC",
        (student_id, term["id"]),
    ).fetchall()

    approved_count = sum(1 for s in steps if s["status"] == "Approved")
    active_req_count = sum(1 for r in doc_requests if r["status"] not in ("Completed",))

    conn.close()
    return render_template(
        "student_dashboard.html",
        student=student,
        term=term,
        is_active_term=is_active_term,
        enrollment=enrollment,
        steps=steps,
        step_meta=step_meta,
        cor_subjects=cor_subjects,
        total_units=total_units,
        tuition=tuition,
        ledger=ledger,
        doc_requests=doc_requests,
        approved_count=approved_count,
        active_req_count=active_req_count,
    )


@student_bp.route("/clearance/initiate", methods=["POST"])
@login_required(roles=["student"])
def initiate_clearance():
    conn = get_db()
    student_id = session["user_id"]
    term = get_selected_term(conn)
    if not term["is_active"]:
        conn.close()
        flash("Archived terms are read-only.", "warning")
        return redirect(url_for("student.dashboard", term_id=term["id"]))

    step1 = conn.execute(
        "SELECT * FROM clearance_steps WHERE student_id = ? AND term_id = ? AND step_number = 1",
        (student_id, term["id"]),
    ).fetchone()
    if step1 and step1["status"] == "Locked":
        conn.execute(
            "UPDATE clearance_steps SET status = 'Pending', updated_at = ? WHERE id = ?",
            (now_str(), step1["id"]),
        )
        log_audit(conn, "Clearance Initiated", session["username"], f"Initiated digital clearance for {term['code']}.")
        conn.commit()
        flash("Digital clearance workflow initiated! Step 1 is now unlocked for submission.", "success")
    conn.close()
    return redirect(url_for("student.dashboard"))


@student_bp.route("/clearance/submit/<int:step_id>", methods=["POST"])
@login_required(roles=["student"])
def submit_clearance_step(step_id):
    conn = get_db()
    student_id = session["user_id"]
    term = get_selected_term(conn)
    if not term["is_active"]:
        conn.close()
        flash("Cannot modify clearance in an archived term.", "warning")
        return redirect(url_for("student.dashboard", term_id=term["id"]))

    step = conn.execute(
        "SELECT * FROM clearance_steps WHERE id = ? AND student_id = ? AND term_id = ?",
        (step_id, student_id, term["id"]),
    ).fetchone()

    if not step:
        conn.close()
        flash("Clearance step not found.", "danger")
        return redirect(url_for("student.dashboard"))

    if step["status"] in ("Locked", "Clearance Hold", "Approved"):
        conn.close()
        flash(f"Step {step['step_number']} ({step['status']}) cannot be submitted right now.", "warning")
        return redirect(url_for("student.dashboard"))

    notes = request.form.get("student_notes", "").strip()
    uploaded = request.files.get("requirement_file")

    if not uploaded or not uploaded.filename:
        conn.close()
        flash("Please attach a valid requirement document (PDF, JPG, JPEG, or PNG).", "danger")
        return redirect(url_for("student.dashboard"))

    saved_name, orig_name, err = save_uploaded_file(uploaded, prefix=f"stu_{session['username']}_s{step['step_number']}")
    if err:
        conn.close()
        flash(err, "danger")
        return redirect(url_for("student.dashboard"))

    ts = now_str()
    conn.execute(
        """UPDATE clearance_steps
           SET status = 'Submitted / Under Review',
               student_notes = ?,
               student_file = ?,
               student_file_orig = ?,
               deficiency_tag = NULL,
               submitted_at = ?,
               updated_at = ?
           WHERE id = ?""",
        (notes or "Submitted requirement for verification.", saved_name, orig_name, ts, ts, step_id),
    )

    staff_targets = conn.execute(
        "SELECT id FROM users WHERE office_key = ? AND is_active = 1",
        (step["office_key"],),
    ).fetchall()
    for stf in staff_targets:
        create_notification(
            conn,
            stf["id"],
            f"New Submission: Step {step['step_number']} ({step['office_title']})",
            f"{session['full_name']} ({session['username']}) submitted '{orig_name}' for review.",
            "info",
        )

    log_audit(
        conn,
        f"Clearance Step {step['step_number']} Submitted",
        f"{session['username']} -> {step['office_title']}",
        f"Uploaded file '{orig_name}'. Notes: {notes or 'None'}",
    )
    conn.commit()
    conn.close()

    flash(f"Step {step['step_number']} ({step['office_title']}) submitted for review!", "success")
    return redirect(url_for("student.dashboard"))


@student_bp.route("/documents/request", methods=["POST"])
@login_required(roles=["student"])
def request_document():
    conn = get_db()
    student_id = session["user_id"]
    term = get_selected_term(conn)
    if not term["is_active"]:
        conn.close()
        flash("Switch to the active term to submit a new document request.", "warning")
        return redirect(url_for("student.dashboard", term_id=term["id"]))

    doc_type = request.form.get("document_type", "").strip()
    copies = request.form.get("copies", type=int) or 1
    purpose = request.form.get("purpose", "").strip()

    if not doc_type or not purpose:
        conn.close()
        flash("Please select a document type and specify your purpose.", "danger")
        return redirect(url_for("student.dashboard"))

    tracking_code = f"REQ-{uuid.uuid4().hex[:8].upper()}"
    ts = now_str()
    conn.execute(
        """INSERT INTO document_requests
           (tracking_code, student_id, term_id, document_type, copies, purpose, status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, 'Pending', ?, ?)""",
        (tracking_code, student_id, term["id"], doc_type, max(1, min(copies, 10)), purpose, ts, ts),
    )

    registrars = conn.execute("SELECT id FROM users WHERE role IN ('registrar', 'admin') AND is_active = 1").fetchall()
    for reg in registrars:
        create_notification(
            conn,
            reg["id"],
            f"New Document Request ({tracking_code})",
            f"{session['full_name']} requested {copies}x {doc_type} ({purpose}).",
            "info",
        )

    log_audit(conn, "Document Requested", f"{session['username']} ({tracking_code})", f"{copies}x {doc_type} — Purpose: {purpose}")
    conn.commit()
    conn.close()

    flash(f"Document request submitted! Tracking Code: {tracking_code}", "success")
    return redirect(url_for("student.dashboard"))


@student_bp.route("/cor/print")
@login_required(roles=["student", "adviser", "office", "registrar", "admin"])
def print_cor():
    conn = get_db()
    term = get_selected_term(conn)
    target_id = request.args.get("student_id", type=int) if session["role"] != "student" else session["user_id"]
    if not target_id:
        target_id = session["user_id"]

    student = conn.execute("SELECT * FROM users WHERE id = ? AND role = 'student'", (target_id,)).fetchone()
    enrollment = conn.execute(
        "SELECT * FROM student_enrollments WHERE student_id = ? AND term_id = ?",
        (target_id, term["id"]),
    ).fetchone()
    subjects = conn.execute(
        "SELECT * FROM cor_subjects WHERE student_id = ? AND term_id = ? ORDER BY id ASC",
        (target_id, term["id"]),
    ).fetchall()
    tuition = conn.execute(
        "SELECT * FROM tuition_accounts WHERE student_id = ? AND term_id = ?",
        (target_id, term["id"]),
    ).fetchone()
    steps = conn.execute(
        "SELECT * FROM clearance_steps WHERE student_id = ? AND term_id = ? ORDER BY step_number ASC",
        (target_id, term["id"]),
    ).fetchall()
    total_units = sum(float(s["units"]) for s in subjects)
    conn.close()

    if not student or not enrollment:
        flash("COR record not found for the selected term.", "danger")
        return redirect(url_for("auth.portal_redirect"))

    return render_template(
        "print_cor.html",
        student=student,
        term=term,
        enrollment=enrollment,
        subjects=subjects,
        total_units=total_units,
        tuition=tuition,
        steps=steps,
        generated_at=now_str(),
    )


@student_bp.route("/clearance/print")
@login_required(roles=["student", "adviser", "office", "registrar", "admin"])
def print_clearance():
    conn = get_db()
    term = get_selected_term(conn)
    target_id = request.args.get("student_id", type=int) if session["role"] != "student" else session["user_id"]
    if not target_id:
        target_id = session["user_id"]

    student = conn.execute("SELECT * FROM users WHERE id = ? AND role = 'student'", (target_id,)).fetchone()
    enrollment = conn.execute(
        "SELECT * FROM student_enrollments WHERE student_id = ? AND term_id = ?",
        (target_id, term["id"]),
    ).fetchone()
    steps = conn.execute(
        "SELECT * FROM clearance_steps WHERE student_id = ? AND term_id = ? ORDER BY step_number ASC",
        (target_id, term["id"]),
    ).fetchall()
    conn.close()

    if not student or not enrollment:
        flash("Clearance record not found.", "danger")
        return redirect(url_for("auth.portal_redirect"))

    return render_template(
        "print_clearance.html",
        student=student,
        term=term,
        enrollment=enrollment,
        steps=steps,
        generated_at=now_str(),
    )
