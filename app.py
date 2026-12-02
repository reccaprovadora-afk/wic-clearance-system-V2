from flask import Flask, jsonify, redirect, url_for, session
from werkzeug.exceptions import RequestEntityTooLarge
from config import Config
from database import init_db, get_db
from routes.auth import auth_bp
from routes.student import student_bp
from routes.office import office_bp
from routes.admin import admin_bp
from routes.verify import verify_bp


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    init_db(force_reset=False)

    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(office_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(verify_bp)

    @app.errorhandler(RequestEntityTooLarge)
    def handle_large_file(_err):
        return jsonify({"ok": False, "error": "File exceeds the 5 MB upload limit."}), 413

    @app.context_processor
    def inject_global_context():
        uid = session.get("user_id")
        if not uid:
            return {"unread_notifications": 0, "notifications_list": [], "all_terms": []}
        conn = get_db()
        notifs = conn.execute(
            "SELECT * FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT 12",
            (uid,),
        ).fetchall()
        unread = sum(1 for n in notifs if n["is_read"] == 0)
        terms = conn.execute("SELECT * FROM terms ORDER BY is_active DESC, id DESC").fetchall()
        conn.close()
        return {
            "unread_notifications": unread,
            "notifications_list": notifs,
            "all_terms": terms,
        }

    @app.route("/")
    def index():
        if "user_id" in session:
            return redirect(url_for("auth.portal_redirect"))
        return redirect(url_for("auth.login"))

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
