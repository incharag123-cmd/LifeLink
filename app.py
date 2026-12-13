"""LifeLink – Community Blood Donor Registry and Emergency Request System."""

import os
from flask import Flask, jsonify, render_template, request
from config import Config
from database import init_db
from routes.api_admin import api_admin_bp
from routes.api_donors import api_donors_bp
from routes.api_requests import api_requests_bp
from routes.api_telephony import api_telephony_bp
from routes.pages import pages_bp


def create_app(test_config: dict | None = None, seed_db: bool = True) -> Flask:
    """Application factory for LifeLink."""
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object(Config)

    if test_config:
        app.config.update(test_config)

    init_db(db_path=app.config["DATABASE_PATH"], seed=seed_db)

    app.register_blueprint(pages_bp)
    app.register_blueprint(api_donors_bp)
    app.register_blueprint(api_requests_bp)
    app.register_blueprint(api_telephony_bp)
    app.register_blueprint(api_admin_bp)

    @app.errorhandler(404)
    def handle_404(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Resource not found."}), 404
        return render_template("index.html", active_page="home"), 404

    @app.errorhandler(500)
    def handle_500(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "An unexpected server error occurred."}), 500
        return jsonify({"error": "An unexpected server error occurred."}), 500

    return app


app = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_ENV", "development") == "development"
    app.run(host="0.0.0.0", port=5000, debug=True)
