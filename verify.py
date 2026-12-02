from flask import Blueprint, render_template
from database import get_db

verify_bp = Blueprint("verify", __name__)


@verify_bp.route("/verify/<string:reference_code>")
def verify_record(reference_code):
    conn = get_db()
    record = conn.execute(
        """SELECT se.*, u.username AS student_no, u.full_name, t.name AS term_name, t.code AS term_code
           FROM student_enrollments se
           JOIN users u ON u.id = se.student_id
           JOIN terms t ON t.id = se.term_id
           WHERE UPPER(se.verification_code) = UPPER(?)""",
        (reference_code.strip(),),
    ).fetchone()

    steps = []
    if record:
        steps = conn.execute(
            "SELECT * FROM clearance_steps WHERE student_id = ? AND term_id = ? ORDER BY step_number ASC",
            (record["student_id"], record["term_id"]),
        ).fetchall()

    conn.close()
    return render_template(
        "verify.html",
        reference_code=reference_code,
        record=record,
        steps=steps,
    )
