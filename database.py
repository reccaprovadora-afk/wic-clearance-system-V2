import os
import sqlite3
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash
from config import Config


def get_db():
    conn = sqlite3.connect(Config.DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def ensure_directories_and_logo():
    os.makedirs(Config.UPLOAD_FOLDER, exist_ok=True)
    os.makedirs(Config.STATIC_FOLDER, exist_ok=True)
    gitkeep = os.path.join(Config.UPLOAD_FOLDER, ".gitkeep")
    if not os.path.exists(gitkeep):
        with open(gitkeep, "w", encoding="utf-8") as f:
            f.write("")

    logo_path = os.path.join(Config.STATIC_FOLDER, "logo.jpg")
    if not os.path.exists(logo_path):
        svg_crest = """<svg xmlns="http://www.w3.org/2000/svg" width="240" height="240" viewBox="0 0 240 240">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#4A151B"/>
      <stop offset="100%" stop-color="#2E0C10"/>
    </linearGradient>
  </defs>
  <rect width="240" height="240" rx="120" fill="url(#bg)"/>
  <circle cx="120" cy="120" r="108" fill="none" stroke="#D4AF37" stroke-width="6"/>
  <circle cx="120" cy="120" r="96" fill="none" stroke="#D4AF37" stroke-width="1.5" stroke-dasharray="4 3"/>
  <path d="M70 72 L170 72 L170 128 C170 162 120 184 120 184 C120 184 70 162 70 128 Z" fill="#3B1E12" stroke="#D4AF37" stroke-width="4"/>
  <text x="120" y="124" text-anchor="middle" fill="#D4AF37" font-family="Georgia, serif" font-weight="bold" font-size="34" letter-spacing="2">WIC</text>
  <text x="120" y="148" text-anchor="middle" fill="#FFFFFF" font-family="Arial, sans-serif" font-weight="bold" font-size="9" letter-spacing="1.5">EST. 1998</text>
  <text x="120" y="46" text-anchor="middle" fill="#F5E6B8" font-family="Arial, sans-serif" font-weight="bold" font-size="10" letter-spacing="1">WINZELLE INT'L</text>
  <text x="120" y="206" text-anchor="middle" fill="#F5E6B8" font-family="Arial, sans-serif" font-weight="bold" font-size="10" letter-spacing="1">COLLEGE INC.</text>
</svg>"""
        with open(logo_path, "w", encoding="utf-8") as f:
            f.write(svg_crest)


def init_db(force_reset=False):
    ensure_directories_and_logo()
    if force_reset and os.path.exists(Config.DATABASE_PATH):
        os.remove(Config.DATABASE_PATH)

    conn = get_db()
    cur = conn.cursor()

    cur.executescript("""
    CREATE TABLE IF NOT EXISTS terms (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        is_active INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS programs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        level_group TEXT NOT NULL CHECK(level_group IN ('SHS', 'College')),
        code TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS sections (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        program_id INTEGER NOT NULL,
        year_level TEXT NOT NULL,
        name TEXT NOT NULL,
        UNIQUE(program_id, year_level, name),
        FOREIGN KEY (program_id) REFERENCES programs(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        full_name TEXT NOT NULL,
        role TEXT NOT NULL CHECK(role IN ('student', 'adviser', 'office', 'registrar', 'admin')),
        office_key TEXT,
        office_title TEXT,
        program_code TEXT,
        year_level TEXT,
        section_name TEXT,
        assigned_subject TEXT,
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS student_enrollments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        term_id INTEGER NOT NULL,
        program_code TEXT NOT NULL,
        year_level TEXT NOT NULL,
        section_name TEXT NOT NULL,
        enrollment_status TEXT NOT NULL DEFAULT 'Pending Clearance',
        enrolled_at TEXT,
        enrolled_by TEXT,
        verification_code TEXT UNIQUE NOT NULL,
        UNIQUE(student_id, term_id),
        FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (term_id) REFERENCES terms(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS clearance_steps (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        term_id INTEGER NOT NULL,
        step_number INTEGER NOT NULL,
        office_key TEXT NOT NULL,
        office_title TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'Locked',
        student_notes TEXT,
        student_file TEXT,
        student_file_orig TEXT,
        office_remarks TEXT,
        deficiency_tag TEXT,
        hold_reason TEXT,
        office_file TEXT,
        office_file_orig TEXT,
        reviewed_by TEXT,
        submitted_at TEXT,
        updated_at TEXT,
        UNIQUE(student_id, term_id, step_number),
        FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (term_id) REFERENCES terms(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS cor_subjects (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        term_id INTEGER NOT NULL,
        subject_code TEXT NOT NULL,
        subject_title TEXT NOT NULL,
        units REAL NOT NULL DEFAULT 3.0,
        section_name TEXT NOT NULL,
        schedule_room TEXT NOT NULL,
        faculty_name TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (term_id) REFERENCES terms(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS tuition_accounts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        term_id INTEGER NOT NULL,
        total_assessment REAL NOT NULL DEFAULT 0.0,
        total_paid REAL NOT NULL DEFAULT 0.0,
        balance REAL NOT NULL DEFAULT 0.0,
        status TEXT NOT NULL DEFAULT 'Unpaid',
        updated_at TEXT NOT NULL,
        UNIQUE(student_id, term_id),
        FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (term_id) REFERENCES terms(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS tuition_ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        term_id INTEGER NOT NULL,
        entry_type TEXT NOT NULL CHECK(entry_type IN ('Assessment', 'Payment', 'Adjustment', 'Scholarship')),
        description TEXT NOT NULL,
        reference_no TEXT NOT NULL,
        amount REAL NOT NULL,
        recorded_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (term_id) REFERENCES terms(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS document_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tracking_code TEXT UNIQUE NOT NULL,
        student_id INTEGER NOT NULL,
        term_id INTEGER NOT NULL,
        document_type TEXT NOT NULL,
        copies INTEGER NOT NULL DEFAULT 1,
        purpose TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'Pending',
        remarks TEXT,
        handled_by TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (term_id) REFERENCES terms(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        message TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT 'info',
        is_read INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS audit_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        actor_username TEXT NOT NULL,
        actor_name TEXT NOT NULL,
        actor_role TEXT NOT NULL,
        action TEXT NOT NULL,
        target_info TEXT NOT NULL,
        details TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """)

    existing = cur.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if existing == 0:
        seed_initial_data(conn)

    conn.commit()
    conn.close()


def seed_initial_data(conn):
    cur = conn.cursor()
    now = datetime.now()
    ts = lambda delta_hours=0: (now - timedelta(hours=delta_hours)).strftime("%Y-%m-%d %H:%M:%S")

    cur.execute(
        "INSERT INTO terms (code, name, is_active, created_at) VALUES (?, ?, ?, ?)",
        ("2025-2026-2", "AY 2025–2026 | 2nd Semester (Archived)", 0, ts(2400)),
    )
    archived_term_id = cur.lastrowid

    cur.execute(
        "INSERT INTO terms (code, name, is_active, created_at) VALUES (?, ?, ?, ?)",
        ("2026-2027-1", "AY 2026–2027 | 1st Semester (Active)", 1, ts(72)),
    )
    active_term_id = cur.lastrowid

    programs_data = [
        ("SHS", "STEM", "Science, Technology, Engineering, and Mathematics"),
        ("SHS", "ABM", "Accountancy, Business, and Management"),
        ("SHS", "HUMSS", "Humanities and Social Sciences"),
        ("SHS", "TVL-ICT", "Technical-Vocational-Livelihood (ICT Programming)"),
        ("College", "BSIS", "Bachelor of Science in Information Systems"),
        ("College", "BSIT", "Bachelor of Science in Information Technology"),
        ("College", "BSBA", "Bachelor of Science in Business Administration"),
    ]
    prog_ids = {}
    for lvl, code, name in programs_data:
        cur.execute(
            "INSERT INTO programs (level_group, code, name, created_at) VALUES (?, ?, ?, ?)",
            (lvl, code, name, ts(500)),
        )
        prog_ids[code] = cur.lastrowid

    sections_data = [
        ("STEM", "Grade 11", "11-Newton"),
        ("STEM", "Grade 12", "12-Einstein"),
        ("ABM", "Grade 11", "11-Pacioli"),
        ("HUMSS", "Grade 12", "12-Rizal"),
        ("TVL-ICT", "Grade 12", "12-Turing"),
        ("BSIS", "1st Year", "BSIS-1A"),
        ("BSIS", "3rd Year", "BSIS-3A"),
        ("BSIS", "4th Year", "BSIS-4A"),
        ("BSIT", "2nd Year", "BSIT-2A"),
        ("BSBA", "1st Year", "BSBA-1A"),
    ]
    for pcode, ylvl, sname in sections_data:
        cur.execute(
            "INSERT INTO sections (program_id, year_level, name) VALUES (?, ?, ?)",
            (prog_ids[pcode], ylvl, sname),
        )

    staff_users = [
        ("admin", "Admin@2026", "Dr. Victoriano M. Reyes", "admin", "school_admin", "System & School Administrator", None, None, None, None),
        ("registrar", "Registrar@2026", "Prof. Clarissa D. Santos", "registrar", "registrar_shs", "Registrar / SHS Coordinator", None, None, None, None),
        ("adviser.bsis", "Adviser@2026", "Engr. Marco Paolo Cruz", "adviser", "subject_teachers", "Subject Teachers Signature", "BSIS", "4th Year", "BSIS-4A", "Capstone Project 2 & IS Strategy"),
        ("adviser.stem", "Adviser@2026", "Ms. Camille Joy Mendoza", "adviser", "subject_teachers", "Subject Teachers Signature", "STEM", "Grade 12", "12-Einstein", "General Physics 2 & Practical Research"),
        ("cashier", "Cashier@2026", "Ms. Bernadette L. Flores", "office", "cashier", "Cashier", None, None, None, None),
        ("library", "Library@2026", "Mr. Rafael T. Gomez", "office", "library_custodian", "Libraries/Property Custodian", None, None, None, None),
        ("academic", "Academic@2026", "Dr. Helena R. Navarro", "office", "academic_affair", "Academic Affair Officer", None, None, None, None),
        ("processing", "Process@2026", "Mr. Jericho V. Bautista", "office", "processing_officer", "Processing Officer", None, None, None, None),
        ("guidance", "Guidance@2026", "Ms. Patricia Anne Lim", "office", "guidance_marketing", "Guidance Marketing Officer", None, None, None, None),
    ]
    for uname, pwd, fname, role, okey, otitle, pcode, ylvl, sname, subj in staff_users:
        cur.execute(
            """INSERT INTO users (username, password_hash, full_name, role, office_key, office_title,
               program_code, year_level, section_name, assigned_subject, is_active, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)""",
            (uname, generate_password_hash(pwd), fname, role, okey, otitle, pcode, ylvl, sname, subj, ts(400)),
        )

    students_seed = [
        ("2023-00101", "Student@2026", "Andrea Nicole Villanueva", "BSIS", "4th Year", "BSIS-4A", "ready_for_enrollment"),
        ("2023-00102", "Student@2026", "Gabriel Luis Fernandez", "BSIS", "4th Year", "BSIS-4A", "mid_progress"),
        ("2024-00215", "Student@2026", "Katrina Mae Tolentino", "BSIT", "2nd Year", "BSIT-2A", "returned_item"),
        ("2025-00308", "Student@2026", "Joshua Miguel Aquino", "BSBA", "1st Year", "BSBA-1A", "hold_item"),
        ("2025-11001", "Student@2026", "Sophia Beatrice Del Rosario", "STEM", "Grade 12", "12-Einstein", "officially_enrolled"),
        ("2026-11042", "Student@2026", "Ethan Ezekiel Ramirez", "ABM", "Grade 11", "11-Pacioli", "fresh_start"),
    ]

    for sid_no, pwd, fname, pcode, ylvl, sname, scenario in students_seed:
        cur.execute(
            """INSERT INTO users (username, password_hash, full_name, role, program_code, year_level, section_name, is_active, created_at)
               VALUES (?, ?, ?, 'student', ?, ?, ?, 1, ?)""",
            (sid_no, generate_password_hash(pwd), fname, pcode, ylvl, sname, ts(300)),
        )
        uid = cur.lastrowid

        arch_vcode = f"WIC-2526-{sid_no.replace('-', '')}"
        cur.execute(
            """INSERT INTO student_enrollments
               (student_id, term_id, program_code, year_level, section_name, enrollment_status, enrolled_at, enrolled_by, verification_code)
               VALUES (?, ?, ?, ?, ?, 'OFFICIALLY ENROLLED', ?, 'Prof. Clarissa D. Santos (Registrar)', ?)""",
            (uid, archived_term_id, pcode, ylvl, sname, ts(2000), arch_vcode),
        )
        for st in Config.CLEARANCE_STEPS:
            cur.execute(
                """INSERT INTO clearance_steps
                   (student_id, term_id, step_number, office_key, office_title, status, student_notes, office_remarks, reviewed_by, submitted_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, 'Approved', 'Completed prior term requirement.', 'Verified & Cleared.', 'WIC Automated Archive', ?, ?)""",
                (uid, archived_term_id, st["step_number"], st["office_key"], st["title"], ts(2050), ts(2010)),
            )
        cur.execute(
            """INSERT INTO cor_subjects (student_id, term_id, subject_code, subject_title, units, section_name, schedule_room, faculty_name, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (uid, archived_term_id, f"{pcode}-PREV1", f"{pcode} Core Foundation (Archived Term)", 3.0, sname, "MWF 09:00-10:00 AM / Rm 204", "WIC Faculty", ts(2000)),
        )
        cur.execute(
            """INSERT INTO tuition_accounts (student_id, term_id, total_assessment, total_paid, balance, status, updated_at)
               VALUES (?, ?, 18500.00, 18500.00, 0.00, 'Fully Paid', ?)""",
            (uid, archived_term_id, ts(2000)),
        )

        vcode = f"WIC-2627-{sid_no.replace('-', '')}"
        enr_status = "OFFICIALLY ENROLLED" if scenario == "officially_enrolled" else (
            "Ready for Enrollment" if scenario == "ready_for_enrollment" else "Pending Clearance"
        )
        enrolled_at = ts(2) if scenario == "officially_enrolled" else None
        enrolled_by = "Prof. Clarissa D. Santos (Registrar)" if scenario == "officially_enrolled" else None

        cur.execute(
            """INSERT INTO student_enrollments
               (student_id, term_id, program_code, year_level, section_name, enrollment_status, enrolled_at, enrolled_by, verification_code)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (uid, active_term_id, pcode, ylvl, sname, enr_status, enrolled_at, enrolled_by, vcode),
        )

        for st in Config.CLEARANCE_STEPS:
            snum = st["step_number"]
            status = "Locked"
            s_notes = None
            o_remarks = None
            d_tag = None
            hold_reason = None
            rev_by = None
            sub_at = None
            upd_at = None

            if scenario in ("officially_enrolled", "ready_for_enrollment"):
                status = "Approved"
                s_notes = "Uploaded signed clearance proof and verification slip."
                o_remarks = "Documents verified complete. Cleared."
                rev_by = st["title"]
                sub_at = ts(30 - snum)
                upd_at = ts(24 - snum)
            elif scenario == "mid_progress":
                if snum <= 3:
                    status = "Approved"
                    s_notes = "Submitted required verification attachment."
                    o_remarks = "Verified and approved."
                    rev_by = st["title"]
                    sub_at = ts(20 - snum)
                    upd_at = ts(18 - snum)
                elif snum == 4:
                    status = "Submitted / Under Review"
                    s_notes = "Attached Academic Curriculum Evaluation Checklist for 4th Year."
                    sub_at = ts(3)
                    upd_at = ts(3)
                else:
                    status = "Locked"
            elif scenario == "returned_item":
                if snum == 1:
                    status = "Approved"
                    s_notes = "Signed subject class card attached."
                    o_remarks = "Cleared by Subject Teacher."
                    rev_by = "Subject Teachers Signature"
                    sub_at = ts(15)
                    upd_at = ts(12)
                elif snum == 2:
                    status = "Returned with Remarks"
                    s_notes = "Uploaded preliminary payment slip."
                    o_remarks = "Please upload the validated Official Receipt (OR) showing midterm installment settlement."
                    d_tag = "Unsettled Balance / Pending Receipt"
                    rev_by = "Ms. Bernadette L. Flores (Cashier)"
                    sub_at = ts(10)
                    upd_at = ts(5)
                else:
                    status = "Locked"
            elif scenario == "hold_item":
                if snum in (1, 2):
                    status = "Approved"
                    s_notes = "Cleared initial requirements."
                    o_remarks = "Approved."
                    rev_by = st["title"]
                    sub_at = ts(16 - snum)
                    upd_at = ts(14 - snum)
                elif snum == 3:
                    status = "Clearance Hold"
                    s_notes = "Submitted library card."
                    o_remarks = "Hold placed pending return of borrowed reference book."
                    hold_reason = "Unreturned Library Book: Principles of Management (Acc. #LIB-4419)"
                    rev_by = "Mr. Rafael T. Gomez (Libraries/Property Custodian)"
                    sub_at = ts(8)
                    upd_at = ts(4)
                else:
                    status = "Locked"
            elif scenario == "fresh_start":
                status = "Pending" if snum == 1 else "Locked"

            cur.execute(
                """INSERT INTO clearance_steps
                   (student_id, term_id, step_number, office_key, office_title, status, student_notes,
                    office_remarks, deficiency_tag, hold_reason, reviewed_by, submitted_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (uid, active_term_id, snum, st["office_key"], st["title"], status, s_notes,
                 o_remarks, d_tag, hold_reason, rev_by, sub_at, upd_at),
            )

        if pcode in ("BSIS", "BSIT"):
            subjects = [
                ("IS-401", "Capstone Project & Systems Implementation 2", 3.0, sname, "MWF 08:00–09:00 AM / CompLab 1", "Engr. Marco Paolo Cruz"),
                ("IS-402", "Enterprise Resource Planning & Governance", 3.0, sname, "MWF 10:00–11:00 AM / Rm 302", "Dr. Helena R. Navarro"),
                ("IS-403", "Information Assurance & Cybersecurity", 3.0, sname, "TTH 01:00–02:30 PM / CompLab 2", "Engr. Marco Paolo Cruz"),
                ("GE-108", "Ethics & Professional Practice in Computing", 3.0, sname, "TTH 03:00–04:30 PM / Rm 205", "Prof. Clarissa D. Santos"),
            ]
        elif pcode == "BSBA":
            subjects = [
                ("BA-101", "Principles of Management & Organization", 3.0, sname, "MWF 09:00–10:00 AM / Rm 104", "Dr. Helena R. Navarro"),
                ("BA-102", "Financial Accounting & Reporting", 3.0, sname, "MWF 11:00–12:00 NN / Rm 106", "Ms. Bernadette L. Flores"),
                ("GE-101", "Understanding the Self", 3.0, sname, "TTH 09:00–10:30 AM / Rm 201", "Ms. Patricia Anne Lim"),
            ]
        else:
            subjects = [
                ("SHS-RES2", "Practical Research 2 (Quantitative)", 4.0, sname, "MWF 08:00–09:20 AM / SHS-201", "Ms. Camille Joy Mendoza"),
                ("SHS-PHY2", "General Physics 2 / Applied Strand Subject", 4.0, sname, "MWF 10:00–11:20 AM / SciLab A", "Ms. Camille Joy Mendoza"),
                ("SHS-EAPP", "English for Academic & Professional Purposes", 4.0, sname, "TTH 01:00–03:00 PM / SHS-105", "Prof. Clarissa D. Santos"),
            ]

        for scode, stitle, units, sec, sched, fac in subjects:
            cur.execute(
                """INSERT INTO cor_subjects
                   (student_id, term_id, subject_code, subject_title, units, section_name, schedule_room, faculty_name, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (uid, active_term_id, scode, stitle, units, sec, sched, fac, ts(48)),
            )

        if scenario in ("officially_enrolled", "ready_for_enrollment"):
            assess, paid, bal, tstat = 22500.00, 22500.00, 0.00, "Fully Paid"
        elif scenario == "returned_item":
            assess, paid, bal, tstat = 22500.00, 12000.00, 10500.00, "Partial Balance"
        else:
            assess, paid, bal, tstat = 21000.00, 15000.00, 6000.00, "Partial Balance"

        cur.execute(
            """INSERT INTO tuition_accounts (student_id, term_id, total_assessment, total_paid, balance, status, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (uid, active_term_id, assess, paid, bal, tstat, ts(24)),
        )
        cur.execute(
            """INSERT INTO tuition_ledger (student_id, term_id, entry_type, description, reference_no, amount, recorded_by, created_at)
               VALUES (?, ?, 'Assessment', 'Tuition & Miscellaneous Fee Assessment (AY 2026-2027 1st Sem)', ?, ?, 'WIC Cashier System', ?)""",
            (uid, active_term_id, f"ASSESS-{sid_no}", assess, ts(60)),
        )
        if paid > 0:
            cur.execute(
                """INSERT INTO tuition_ledger (student_id, term_id, entry_type, description, reference_no, amount, recorded_by, created_at)
                   VALUES (?, ?, 'Payment', 'Installment Payment via WIC Cashier Window 1', ?, ?, 'Ms. Bernadette L. Flores', ?)""",
                (uid, active_term_id, f"OR-{sid_no.replace('-', '')}-01", paid, ts(24)),
            )

        if scenario == "ready_for_enrollment":
            cur.execute(
                """INSERT INTO document_requests
                   (tracking_code, student_id, term_id, document_type, copies, purpose, status, remarks, handled_by, created_at, updated_at)
                   VALUES (?, ?, ?, 'Certificate of Grades', 2, 'Scholarship Renewal Application', 'Ready for Release / Pickup',
                           'Signed and sealed. Claim at Registrar Window 2 with valid WIC ID.', 'Prof. Clarissa D. Santos', ?, ?)""",
                (f"REQ-2026-{uid}01", uid, active_term_id, ts(36), ts(6)),
            )
            cur.execute(
                """INSERT INTO notifications (user_id, title, message, category, is_read, created_at)
                   VALUES (?, 'All 8 Clearance Steps Approved!',
                           'Your digital clearance is 8/8 complete and queued for Registrar OFFICIALLY ENROLLED confirmation.',
                           'success', 0, ?)""",
                (uid, ts(4)),
            )
        elif scenario == "returned_item":
            cur.execute(
                """INSERT INTO document_requests
                   (tracking_code, student_id, term_id, document_type, copies, purpose, status, remarks, handled_by, created_at, updated_at)
                   VALUES (?, ?, ?, 'Certificate of Enrollment', 1, 'Internship Requirement', 'Processing',
                           'Currently verifying enrollment load.', 'Prof. Clarissa D. Santos', ?, ?)""",
                (f"REQ-2026-{uid}02", uid, active_term_id, ts(18), ts(10)),
            )
            cur.execute(
                """INSERT INTO notifications (user_id, title, message, category, is_read, created_at)
                   VALUES (?, 'Clearance Step 2 Returned with Remarks',
                           'Cashier returned your submission: Please upload the validated Official Receipt (OR).',
                           'warning', 0, ?)""",
                (uid, ts(5)),
            )
        elif scenario == "hold_item":
            cur.execute(
                """INSERT INTO notifications (user_id, title, message, category, is_read, created_at)
                   VALUES (?, 'Clearance Hold Issued (Step 3)',
                           'Libraries/Property Custodian placed a hold: Unreturned Library Book (Acc. #LIB-4419).',
                           'danger', 0, ?)""",
                (uid, ts(4)),
            )
        elif scenario == "officially_enrolled":
            cur.execute(
                """INSERT INTO notifications (user_id, title, message, category, is_read, created_at)
                   VALUES (?, 'Status: OFFICIALLY ENROLLED',
                           'Congratulations! The Registrar has officially confirmed your enrollment for AY 2026-2027 1st Semester.',
                           'success', 0, ?)""",
                (uid, ts(2)),
            )

    sample_logs = [
        ("registrar", "Prof. Clarissa D. Santos", "registrar", "OFFICIALLY ENROLLED Approved", "2025-11001 (Sophia Beatrice Del Rosario)", "Confirmed 8/8 clearance completion and stamped OFFICIALLY ENROLLED.", ts(2)),
        ("academic", "Dr. Helena R. Navarro", "office", "Clearance Step 8 Approved", "2023-00101 (Andrea Nicole Villanueva)", "All 8 steps cleared; student queued for Registrar final enrollment.", ts(4)),
        ("library", "Mr. Rafael T. Gomez", "office", "Clearance Hold Issued", "2025-00308 (Joshua Miguel Aquino)", "Hold reason: Unreturned Library Book: Principles of Management (Acc. #LIB-4419).", ts(4)),
        ("cashier", "Ms. Bernadette L. Flores", "office", "Clearance Step 2 Returned", "2024-00215 (Katrina Mae Tolentino)", "Tag: Unsettled Balance / Pending Receipt.", ts(5)),
    ]
    for au, an, ar, act, tgt, det, cat in sample_logs:
        cur.execute(
            """INSERT INTO audit_logs (actor_username, actor_name, actor_role, action, target_info, details, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (au, an, ar, act, tgt, det, cat),
        )
