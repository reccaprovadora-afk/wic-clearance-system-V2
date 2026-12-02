import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = os.environ.get("WIC_SECRET_KEY", "wic-capstone-2026-secure-secret-key")
    DATABASE_PATH = os.path.join(BASE_DIR, "wic_clearance.db")
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
    STATIC_FOLDER = os.path.join(BASE_DIR, "static")
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 MB upload limit
    ALLOWED_EXTENSIONS = {"pdf", "jpg", "jpeg", "png"}

    CLEARANCE_STEPS = [
        {
            "step_number": 1,
            "office_key": "subject_teachers",
            "title": "Subject Teachers Signature",
            "role_group": "Adviser",
            "instructions": "Upload signed subject clearance slip or final class card / grade verification sheet.",
            "sample_form": "WIC-FORM-01: Subject Teacher Clearance Routing Slip (PDF/Scan)"
        },
        {
            "step_number": 2,
            "office_key": "cashier",
            "title": "Cashier",
            "role_group": "Office",
            "instructions": "Upload latest Official Receipt (OR) or promissory approval notice verifying tuition settlement.",
            "sample_form": "WIC-FORM-02: Statement of Account & Official Receipt Verification"
        },
        {
            "step_number": 3,
            "office_key": "library_custodian",
            "title": "Libraries/Property Custodian",
            "role_group": "Office",
            "instructions": "Upload Library Borrower's Card clearance or laboratory/property return slip.",
            "sample_form": "WIC-FORM-03: Library & Property Accountability Clearance"
        },
        {
            "step_number": 4,
            "office_key": "academic_affair",
            "title": "Academic Affair Officer",
            "role_group": "Office",
            "instructions": "Upload Academic Standing & Curriculum Evaluation checklist signed by your department.",
            "sample_form": "WIC-FORM-04: Academic Affairs Advising & Load Verification"
        },
        {
            "step_number": 5,
            "office_key": "processing_officer",
            "title": "Processing Officer",
            "role_group": "Office",
            "instructions": "Upload accomplished Enlistment & Pre-Registration Processing Form.",
            "sample_form": "WIC-FORM-05: Enrollment Processing & Data Verification Slip"
        },
        {
            "step_number": 6,
            "office_key": "guidance_marketing",
            "title": "Guidance Marketing Officer",
            "role_group": "Office",
            "instructions": "Upload Guidance Exit/Continuation Interview slip and student handbook acknowledgment.",
            "sample_form": "WIC-FORM-06: Guidance Counseling & Student Affairs Clearance"
        },
        {
            "step_number": 7,
            "office_key": "registrar_shs",
            "title": "Registrar SHS Coordinator",
            "role_group": "Office",
            "instructions": "Upload certified birth certificate / Form 137 / TOR credential checklist confirmation.",
            "sample_form": "WIC-FORM-07: Registrar Academic Credentials & Records Clearance"
        },
        {
            "step_number": 8,
            "office_key": "school_admin",
            "title": "School Administrator",
            "role_group": "Admin",
            "instructions": "Final institutional endorsement after all 7 prior office clearances are verified.",
            "sample_form": "WIC-FORM-08: Final Executive Clearance Endorsement"
        },
    ]

    DEFICIENCY_TAGS = [
        "Incomplete / Unclear Scan",
        "Missing Signature or Stamp",
        "Unsettled Balance / Pending Receipt",
        "Unreturned Library / Lab Property",
        "Missing Academic Credential (Form 137 / TOR / PSA)",
        "Incorrect Document Uploaded",
        "Needs Personal Appearance at Office",
    ]
