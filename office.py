from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from config import Config
from database import get_db
from utils import (
    login_required,
    get_selected_term,
    save_uploaded_file,
    log_audit,
    create_notification,
    recompute_enrollment_readiness,
    now_str,
)

office_bp = Blueprint("office", __name__, url_prefix="/office")


@office_bp.route("/dashboard")
@login_required(roles=["adviser", "office"])
def dashboard():
    conn = get_db()
    term = get_selected_term(conn)
    is_active_term = bool(term["is_active"])
    office_key = session.get("office_key")

    q = request.args.get("q", "").strip()
    f_program = request.args.get("program", "").strip()
    f_year = request.args.get("year_level", "").strip()
    f_section = request.args.get("section", "").strip()
    f_status = request.args.get("status", "").strip()

    rows = conn.execute(
        """SELECT u.id AS student_id, u.username, u.full_name,
                  se.program_code, se.year_level, se.section_name, se.enrollment_status,
                  cs.id AS step_id, cs.step_number, cs.office_title, cs.status AS step_status,
                  cs.student_notes, cs.student_file, cs.student_file_orig,
                  cs.office_remarks, cs.deficiency_tag, cs.hold_reason,
                  cs.office_file, cs.office_file_orig, cs.submitted_at, cs.updated_at,
                  ta.total_assessment, ta.total_paid, ta.balance, ta.status AS tuition_status,
                  (SELECT COUNT(*) FROM clearance_steps cs2
                   WHERE cs2.student_id = u.id AND cs2.term_id = se.term_id AND cs2.status = 'Approved') AS approved_steps
           FROM users u
           JOIN student_enrollments se ON se.student_id = u.id AND se.term_id = ?
           LEFT JOIN clearance_steps cs ON cs.student_id = u.id AND cs.term_id = se.term_id AND cs.office_key = ?
           LEFT JOIN tuition_accounts ta ON ta.student_id = u.id AND ta.term_id = se.term_id
           WHERE u.role = 'student' AND u.is_active = 1
           ORDER BY u.full_name ASC""",
        (term["id"], office_key),
    ).fetchall()

    filtered = []
    for r in rows:
        if q and q.lower() not in r["username"].lower() and q.lower() not in r["full_name"].lower():
            continue
        if f_program and r["program_code"] != f_program:
            continue
        if f_year and r["year_level"] != f_year:
            continue
        if f_section and r["section_name"] != f_section:
            continue
        if f_status and r["step_status"] != f_status:
            continue
        filtered.append(r)

    cor_all = conn.execute(
        "SELECT * FROM cor_subjects WHERE term_id = ? ORDER BY student_id, id",
        (term["id"],),
    ).fetchall()
    cor_by_student = {}
    for c in cor_all:
        cor_by_student.setdefault(c["student_id"], []).append(dict(c))

    doc_requests = conn.execute(
        """SELECT dr.*, u.username, u.full_name, se.program_code, se.year_level, se.section_name
           FROM document_requests dr
           JOIN users u ON u.id = dr.student_id
           JOIN student_enrollments se ON se.student_id = u.id AND se.term_id = dr.term_id
           WHERE dr.term_id = ?
           ORDER BY dr.id DESC""",
        (term["id"],),
    ).fetchall()

    programs = conn.execute("SELECT * FROM programs ORDER BY level_group, code").fetchall()
    sections = conn.execute("SELECT DISTINCT name FROM sections ORDER BY name").fetchall()

    total_students = len(rows)
    pending_reviews = sum(1 for r in rows if r["step_status"] in ("Submitted / Under Review", "Pending", "Returned with Remarks", "Clearance Hold"))
    ready_enrollment = sum(1 for r in rows if r["enrollment_status"] == "Ready for Enrollment")
    officially_enrolled = sum(1 for r in rows if r["enrollment_status"] == "OFFICIALLY ENROLLED")

    conn.close()
    return render_template(
        "office_dashboard.html",
        term=term,
        is_active_term=is_active_term,
        office_key=office_key,
        students=filtered,
        all_students=rows,
        cor_by_student=cor_by_student,
        doc_requests=doc_requests,
        programs=programs,
        sections=sections,
        deficiency_tags=Config.DEFICIENCY_TAGS,
        filters={"q": q, "program": f_program, "year_level": f_year, "section": f_section, "status": f_status},
        kpis={
            "total_students": total_students,
            "pending_reviews": pending_reviews,
            "ready_enrollment": ready_enrollment,
            "officially_enrolled": officially_enrolled,
        },
    )


@office_bp.route("/clearance/review/<int:step_id>", methods=["POST"])
@login_required(roles=["adviser", "office"])
def review_step(step_id):
    conn = get_db()
    term = get_selected_term(conn)
    if not term["is_active"]:
        conn.close()
        flash("Archived terms cannot be modified.", "warning")
        return redirect(url_for("office.dashboard", term_id=term["id"]))

    step = conn.execute("SELECT * FROM clearance_steps WHERE id = ?", (step_id,)).fetchone()
    if not step or step["office_key"] != session.get("office_key"):
        conn.close()
        flash("Unauthorized clearance step action.", "danger")
        return redirect(url_for("office.dashboard"))

    action = request.form.get("decision", "").strip()
    remarks = request.form.get("office_remarks", "").strip()
    deficiency_tag = request.form.get("deficiency_tag", "").strip()
    hold_reason = request.form.get("hold_reason", "").strip()
    office_upload = request.files.get("office_file")

    saved_off_file, orig_off_file, err = save_uploaded_file(office_upload, prefix=f"off_{step['office_key']}_s{step['step_number']}")
    if err:
        conn.close()
        flash(err, "danger")
        return redirect(url_for("office.dashboard"))

    student = conn.execute("SELECT * FROM users WHERE id = ?", (step["student_id"],)).fetchone()
    ts = now_str()
    reviewer = f"{session['full_name']} ({step['office_title']})"

    if action == "approve":
        if step["status"] == "Clearance Hold":
            conn.close()
            flash("Resolve the active Clearance Hold before approving this step.", "warning")
            return redirect(url_for("office.dashboard"))

        conn.execute(
            """UPDATE clearance_steps
               SET status = 'Approved',
                   office_remarks = ?,
                   deficiency_tag = NULL,
                   hold_reason = NULL,
                   office_file = COALESCE(?, office_file),
                   office_file_orig = COALESCE(?, office_file_orig),
                   reviewed_by = ?,
                   updated_at = ?
               WHERE id = ?""",
            (remarks or "Verified and approved.", saved_off_file, orig_off_file, reviewer, ts, step_id),
        )

        next_step = conn.execute(
            "SELECT * FROM clearance_steps WHERE student_id = ? AND term_id = ? AND step_number = ?",
            (step["student_id"], step["term_id"], step["step_number"] + 1),
        ).fetchone()
        if next_step and next_step["status"] == "Locked":
            conn.execute(
                "UPDATE clearance_steps SET status = 'Pending', updated_at = ? WHERE id = ?",
                (ts, next_step["id"]),
            )

        recompute_enrollment_readiness(conn, step["student_id"], step["term_id"])
        create_notification(
            conn,
            step["student_id"],
            f"Step {step['step_number']} Approved ({step['office_title']})",
            f"Your requirement was approved by {reviewer}. {remarks}",
            "success",
        )
        log_audit(conn, f"Clearance Step {step['step_number']} Approved", f"{student['username']} ({student['full_name']})", f"Approved by {reviewer}. Remarks: {remarks or 'None'}")
        flash(f"Approved Step {step['step_number']} for {student['full_name']}.", "success")

    elif action == "return":
        if not remarks:
            conn.close()
            flash("Please provide remarks explaining what the student needs to correct.", "danger")
            return redirect(url_for("office.dashboard"))

        conn.execute(
            """UPDATE clearance_steps
               SET status = 'Returned with Remarks',
                   office_remarks = ?,
                   deficiency_tag = ?,
                   office_file = COALESCE(?, office_file),
                   office_file_orig = COALESCE(?, office_file_orig),
                   reviewed_by = ?,
                   updated_at = ?
               WHERE id = ?""",
            (remarks, deficiency_tag or None, saved_off_file, orig_off_file, reviewer, ts, step_id),
        )
        recompute_enrollment_readiness(conn, step["student_id"], step["term_id"])
        create_notification(
            conn,
            step["student_id"],
            f"Step {step['step_number']} Returned ({step['office_title']})",
            f"[{deficiency_tag or 'Revision Needed'}] {remarks}",
            "warning",
        )
        log_audit(conn, f"Clearance Step {step['step_number']} Returned", f"{student['username']} ({student['full_name']})", f"Tag: {deficiency_tag}. Remarks: {remarks}")
        flash(f"Returned Step {step['step_number']} with remarks to {student['full_name']}.", "warning")

    elif action == "hold":
        if not hold_reason:
            conn.close()
            flash("Please specify the exact Clearance Hold reason.", "danger")
            return redirect(url_for("office.dashboard"))

        conn.execute(
            """UPDATE clearance_steps
               SET status = 'Clearance Hold',
                   hold_reason = ?,
                   office_remarks = ?,
                   reviewed_by = ?,
                   updated_at = ?
               WHERE id = ?""",
            (hold_reason, remarks or hold_reason, reviewer, ts, step_id),
        )
        recompute_enrollment_readiness(conn, step["student_id"], step["term_id"])
        create_notification(
            conn,
            step["student_id"],
            f"Clearance Hold Placed (Step {step['step_number']})",
            f"{step['office_title']} placed a hold: {hold_reason}",
            "danger",
        )
        log_audit(conn, f"Clearance Hold Placed (Step {step['step_number']})", f"{student['username']} ({student['full_name']})", f"Reason: {hold_reason}")
        flash(f"Clearance Hold issued for {student['full_name']}.", "danger")

    elif action == "resolve_hold":
        conn.execute(
            """UPDATE clearance_steps
               SET status = 'Submitted / Under Review',
                   hold_reason = NULL,
                   office_remarks = ?,
                   reviewed_by = ?,
                   updated_at = ?
               WHERE id = ?""",
            (remarks or "Clearance hold resolved; ready for verification.", reviewer, ts, step_id),
        )
        create_notification(
            conn,
            step["student_id"],
            f"Clearance Hold Lifted (Step {step['step_number']})",
            f"{step['office_title']} lifted the clearance hold on your account.",
            "info",
        )
        log_audit(conn, f"Clearance Hold Resolved (Step {step['step_number']})", f"{student['username']} ({student['full_name']})", f"Resolved by {reviewer}.")
        flash(f"Clearance hold lifted for {student['full_name']}.", "success")

    conn.commit()
    conn.close()
    return redirect(url_for("office.dashboard"))


@office_bp.route("/clearance/batch-approve", methods=["POST"])
@login_required(roles=["adviser", "office"])
def batch_approve():
    conn = get_db()
    term = get_selected_term(conn)
    if not term["is_active"]:
        conn.close()
        flash("Archived terms cannot be modified.", "warning")
        return redirect(url_for("office.dashboard", term_id=term["id"]))

    step_ids = request.form.getlist("step_ids")
    if not step_ids:
        conn.close()
        flash("Select at least one student row to batch approve.", "warning")
        return redirect(url_for("office.dashboard"))

    ts = now_str()
    reviewer = f"{session['full_name']} ({session.get('office_title')})"
    approved_count = 0

    for sid in step_ids:
        step = conn.execute("SELECT * FROM clearance_steps WHERE id = ?", (sid,)).fetchone()
        if not step or step["office_key"] != session.get("office_key"):
            continue
        if step["status"] in ("Approved", "Locked", "Clearance Hold"):
            continue

        conn.execute(
            """UPDATE clearance_steps
               SET status = 'Approved',
                   office_remarks = COALESCE(NULLIF(office_remarks, ''), 'Batch verified and approved.'),
                   deficiency_tag = NULL,
                   reviewed_by = ?,
                   updated_at = ?
               WHERE id = ?""",
            (reviewer, ts, step["id"]),
        )
        next_step = conn.execute(
            "SELECT * FROM clearance_steps WHERE student_id = ? AND term_id = ? AND step_number = ?",
            (step["student_id"], step["term_id"], step["step_number"] + 1),
        ).fetchone()
        if next_step and next_step["status"] == "Locked":
            conn.execute(
                "UPDATE clearance_steps SET status = 'Pending', updated_at = ? WHERE id = ?",
                (ts, next_step["id"]),
            )
        recompute_enrollment_readiness(conn, step["student_id"], step["term_id"])
        create_notification(
            conn,
            step["student_id"],
            f"Step {step['step_number']} Approved ({step['office_title']})",
            f"Batch approved by {reviewer}.",
            "success",
        )
        approved_count += 1

    if approved_count:
        log_audit(conn, "Batch Clearance Approval", f"{approved_count} student(s) @ {session.get('office_title')}", f"Batch approved by {reviewer}.")
    conn.commit()
    conn.close()
    flash(f"Batch approved {approved_count} student clearance record(s).", "success")
    return redirect(url_for("office.dashboard"))


@office_bp.route("/cor/save", methods=["POST"])
@login_required(roles=["adviser", "office", "registrar", "admin"])
def save_cor_subject():
    conn = get_db()
    term = get_selected_term(conn)
    if not term["is_active"]:
        conn.close()
        flash("Archived terms cannot be edited.", "warning")
        return redirect(url_for("auth.portal_redirect"))

    student_id = request.form.get("student_id", type=int)
    subject_id = request.form.get("subject_id", type=int)
    subject_code = request.form.get("subject_code", "").strip().upper()
    subject_title = request.form.get("subject_title", "").strip()
    units = request.form.get("units", type=float) or 3.0
    section_name = request.form.get("section_name", "").strip()
    schedule_room = request.form.get("schedule_room", "").strip()
    faculty_name = request.form.get("faculty_name", "").strip()

    if not all([student_id, subject_code, subject_title, section_name, schedule_room, faculty_name]):
        conn.close()
        flash("All COR fields (Code, Title, Units, Section, Schedule/Room, Faculty) are required.", "danger")
        return redirect(request.referrer or url_for("auth.portal_redirect"))

    student = conn.execute("SELECT * FROM users WHERE id = ?", (student_id,)).fetchone()
    ts = now_str()

    if subject_id:
        old = conn.execute("SELECT * FROM cor_subjects WHERE id = ?", (subject_id,)).fetchone()
        conn.execute(
            """UPDATE cor_subjects
               SET subject_code = ?, subject_title = ?, units = ?, section_name = ?,
                   schedule_room = ?, faculty_name = ?, updated_at = ?
               WHERE id = ? AND student_id = ?""",
            (subject_code, subject_title, units, section_name, schedule_room, faculty_name, ts, subject_id, student_id),
        )
        old_desc = f"{old['subject_code']} ({old['units']}u, {old['schedule_room']}, {old['faculty_name']})" if old else "N/A"
        new_desc = f"{subject_code} ({units}u, {schedule_room}, {faculty_name})"
        log_audit(conn, "COR Subject Updated", f"{student['username']} ({student['full_name']})", f"From [{old_desc}] -> To [{new_desc}]")
        flash(f"Updated COR subject {subject_code} for {student['full_name']}.", "success")
    else:
        conn.execute(
            """INSERT INTO cor_subjects
               (student_id, term_id, subject_code, subject_title, units, section_name, schedule_room, faculty_name, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (student_id, term["id"], subject_code, subject_title, units, section_name, schedule_room, faculty_name, ts),
        )
        log_audit(conn, "COR Subject Added", f"{student['username']} ({student['full_name']})", f"Added {subject_code} - {subject_title} ({units} units)")
        flash(f"Added COR subject {subject_code} for {student['full_name']}.", "success")

    create_notification(
        conn,
        student_id,
        "Certificate of Registration (COR) Updated",
        f"Subject {subject_code} ({subject_title}) was updated by {session['full_name']}.",
        "info",
    )
    conn.commit()
    conn.close()
    return redirect(request.referrer or url_for("auth.portal_redirect"))


@office_bp.route("/cor/delete/<int:subject_id>", methods=["POST"])
@login_required(roles=["adviser", "office", "registrar", "admin"])
def delete_cor_subject(subject_id):
    conn = get_db()
    subj = conn.execute("SELECT * FROM cor_subjects WHERE id = ?", (subject_id,)).fetchone()
    if subj:
        student = conn.execute("SELECT * FROM users WHERE id = ?", (subj["student_id"],)).fetchone()
        conn.execute("DELETE FROM cor_subjects WHERE id = ?", (subject_id,))
        log_audit(conn, "COR Subject Removed", f"{student['username']} ({student['full_name']})", f"Removed {subj['subject_code']} - {subj['subject_title']}")
        conn.commit()
        flash(f"Removed {subj['subject_code']} from COR.", "info")
    conn.close()
    return redirect(request.referrer or url_for("auth.portal_redirect"))


@office_bp.route("/tuition/update", methods=["POST"])
@login_required(roles=["office", "admin"])
def update_tuition():
    if session.get("role") == "office" and session.get("office_key") != "cashier":
        flash("Only the Cashier or Admin can modify tuition fee balances.", "danger")
        return redirect(url_for("office.dashboard"))

    conn = get_db()
    term = get_selected_term(conn)
    if not term["is_active"]:
        conn.close()
        flash("Archived term balances are read-only.", "warning")
        return redirect(request.referrer or url_for("auth.portal_redirect"))

    student_id = request.form.get("student_id", type=int)
    entry_type = request.form.get("entry_type", "Payment").strip()
    amount = request.form.get("amount", type=float) or 0.0
    reference_no = request.form.get("reference_no", "").strip()
    description = request.form.get("description", "").strip()

    if not student_id or amount <= 0 or not reference_no:
        conn.close()
        flash("Student, positive amount, and Official Receipt / Reference No. are required.", "danger")
        return redirect(request.referrer or url_for("auth.portal_redirect"))

    acct = conn.execute(
        "SELECT * FROM tuition_accounts WHERE student_id = ? AND term_id = ?",
        (student_id, term["id"]),
    ).fetchone()
    student = conn.execute("SELECT * FROM users WHERE id = ?", (student_id,)).fetchone()
    ts = now_str()

    if not acct:
        conn.execute(
            "INSERT INTO tuition_accounts (student_id, term_id, total_assessment, total_paid, balance, status, updated_at) VALUES (?, ?, 0, 0, 0, 'Unpaid', ?)",
            (student_id, term["id"], ts),
        )
        acct = conn.execute(
            "SELECT * FROM tuition_accounts WHERE student_id = ? AND term_id = ?",
            (student_id, term["id"]),
        ).fetchone()

    assess = float(acct["total_assessment"])
    paid = float(acct["total_paid"])

    if entry_type == "Assessment":
        assess += amount
    elif entry_type == "Payment":
        paid += amount
    elif entry_type == "Scholarship":
        paid += amount
    elif entry_type == "Adjustment":
        assess = max(0.0, assess - amount)

    balance = max(0.0, round(assess - paid, 2))
    status = "Fully Paid" if balance <= 0.0 else ("Partial Balance" if paid > 0 else "Unpaid")

    conn.execute(
        """UPDATE tuition_accounts
           SET total_assessment = ?, total_paid = ?, balance = ?, status = ?, updated_at = ?
           WHERE id = ?""",
        (round(assess, 2), round(paid, 2), balance, status, ts, acct["id"]),
    )
    conn.execute(
        """INSERT INTO tuition_ledger
           (student_id, term_id, entry_type, description, reference_no, amount, recorded_by, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            student_id,
            term["id"],
            entry_type,
            description or f"{entry_type} recorded via WIC Portal",
            reference_no,
            round(amount, 2),
            session["full_name"],
            ts,
        ),
    )

    create_notification(
        conn,
        student_id,
        f"Tuition Ledger Updated ({entry_type})",
        f"{entry_type} of PHP {amount:,.2f} (Ref: {reference_no}). Remaining Balance: PHP {balance:,.2f}.",
        "info",
    )
    log_audit(
        conn,
        f"Tuition {entry_type} Recorded",
        f"{student['username']} ({student['full_name']})",
        f"Amount: PHP {amount:,.2f} | Ref: {reference_no} | New Balance: PHP {balance:,.2f} ({status})",
    )
    conn.commit()
    conn.close()

    flash(f"Tuition ledger updated for {student['full_name']}. Remaining balance: PHP {balance:,.2f}.", "success")
    return redirect(request.referrer or url_for("auth.portal_redirect"))


@office_bp.route("/documents/update/<int:req_id>", methods=["POST"])
@login_required(roles=["office", "registrar", "admin"])
def update_document_request(req_id):
    conn = get_db()
    req = conn.execute("SELECT * FROM document_requests WHERE id = ?", (req_id,)).fetchone()
    if not req:
        conn.close()
        flash("Document request not found.", "danger")
        return redirect(request.referrer or url_for("auth.portal_redirect"))

    new_status = request.form.get("status", "").strip()
    remarks = request.form.get("remarks", "").strip()
    ts = now_str()

    conn.execute(
        """UPDATE document_requests
           SET status = ?, remarks = ?, handled_by = ?, updated_at = ?
           WHERE id = ?""",
        (new_status, remarks, session["full_name"], ts, req_id),
    )
    student = conn.execute("SELECT * FROM users WHERE id = ?", (req["student_id"],)).fetchone()
    create_notification(
        conn,
        req["student_id"],
        f"Document Request {req['tracking_code']}: {new_status}",
        f"Your request for {req['document_type']} is now '{new_status}'. {remarks}",
        "success" if new_status in ("Ready for Release / Pickup", "Completed") else "info",
    )
    log_audit(
        conn,
        "Document Request Updated",
        f"{req['tracking_code']} ({student['username']})",
        f"Status -> {new_status}. Remarks: {remarks or 'None'}",
    )
    conn.commit()
    conn.close()

    flash(f"Document request {req['tracking_code']} updated to '{new_status}'.", "success")
    return redirect(request.referrer or url_for("auth.portal_redirect"))
