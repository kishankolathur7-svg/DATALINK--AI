from contextlib import closing

from flask import (
    Flask,
    jsonify,
    send_from_directory,
    redirect,
    session,
    current_app
)

from config import Config

from database import (
    initialize_database,
    get_db_connection
)

from routes.auth import auth_bp, logout
from routes.files import files_bp

from services.security import (
    validate_request_origin,
    protect_file_routes
)


def create_app(test_config=None):

    app = Flask(__name__)

    app.config.from_object(Config)

    if test_config:
        app.config.update(test_config)

    secret_key = app.config.get("SECRET_KEY")

    if not secret_key or len(secret_key) < 32:

        raise RuntimeError(
            "Configure a secure SECRET_KEY "
            "in your .env file."
        )

    with app.app_context():

        initialize_database()

    app.register_blueprint(auth_bp)

    app.register_blueprint(files_bp)

    app.before_request(
        validate_request_origin
    )

    app.before_request(
        protect_file_routes
    )

    # Compatibility with the existing dashboard JavaScript.
    app.add_url_rule(
        "/api/logout",
        endpoint="legacy_logout",
        view_func=logout,
        methods=["POST"]
    )

    @app.route("/")
    def home():

        return send_from_directory(
            app.config["FRONTEND_FOLDER"],
            "index.html"
        )

    @app.route("/<path:filename>")
    def frontend_files(filename):

        if filename == "dashboard.html":

            if not session.get("user_id"):

                return redirect("/login.html")

        return send_from_directory(
            app.config["FRONTEND_FOLDER"],
            filename
        )

    @app.route("/api/health")
    def health():

        return jsonify({
            "success": True,
            "status": "healthy",
            "service": "Data Link AI",
            "version": "2.0"
        })

    @app.route("/api/db-test")
    def database_test():

        try:

            with closing(
                get_db_connection()
            ) as connection:

                connection.execute("SELECT 1")

            return jsonify({
                "success": True,
                "database": "connected"
            })

        except Exception:

            current_app.logger.exception(
                "Database connection failed"
            )

            return jsonify({
                "success": False,
                "database": "connection failed"
            }), 500

    @app.errorhandler(413)
    def file_too_large(error):

        return jsonify({
            "success": False,
            "message": "Request exceeds upload size limit"
        }), 413

    return app


app = create_app()


if __name__ == "__main__":

    app.run(
        host="127.0.0.1",
        port=app.config["PORT"],
        debug=False
    )