import re
import sqlite3

from flask import (
    Blueprint,
    request,
    jsonify,
    session,
    current_app
)

from werkzeug.security import check_password_hash

from models.user import (
    create_user,
    get_user_by_email,
    get_user_by_id
)


auth_bp = Blueprint(
    "auth",
    __name__,
    url_prefix="/api/auth"
)


def valid_email(email):

    return (
        len(email) <= 254
        and bool(
            re.fullmatch(
                r"[^@\s]+@[^@\s]+\.[^@\s]+",
                email
            )
        )
    )


def error_response(message, status):

    return jsonify({
        "success": False,
        "message": message
    }), status


@auth_bp.route("/register", methods=["POST"])
def register():

    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        return error_response(
            "Valid JSON is required",
            400
        )

    name = data.get("name", "")
    email = data.get("email", "")
    password = data.get("password", "")

    if not all(
        isinstance(value, str)
        for value in (name, email, password)
    ):

        return error_response(
            "All fields must be text",
            400
        )

    name = name.strip()
    email = email.strip().lower()

    if not 2 <= len(name) <= 100:

        return error_response(
            "Name must contain 2 to 100 characters",
            400
        )

    if not valid_email(email):

        return error_response(
            "Invalid email address",
            400
        )

    if not 8 <= len(password) <= 128:

        return error_response(
            "Password must contain 8 to 128 characters",
            400
        )

    try:

        user_id = create_user(
            name,
            email,
            password
        )

        return jsonify({
            "success": True,
            "message": "Registration successful",
            "user_id": user_id
        }), 201

    except sqlite3.IntegrityError:

        return error_response(
            "Email already registered",
            409
        )

    except Exception:

        current_app.logger.exception(
            "Registration failed"
        )

        return error_response(
            "Registration failed",
            500
        )


@auth_bp.route("/login", methods=["POST"])
def login():

    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        return error_response(
            "Valid JSON is required",
            400
        )

    email = data.get("email", "")
    password = data.get("password", "")

    if not isinstance(email, str) or not isinstance(password, str):

        return error_response(
            "Invalid credentials",
            400
        )

    email = email.strip().lower()

    if not valid_email(email) or not 1 <= len(password) <= 128:

        return error_response(
            "Invalid email or password",
            401
        )

    try:

        user = get_user_by_email(email)

        if not user or not check_password_hash(
            user["password_hash"],
            password
        ):

            return error_response(
                "Invalid email or password",
                401
            )

        session.clear()

        session["user_id"] = int(user["id"])

        session.permanent = True

        return jsonify({
            "success": True,
            "message": "Login successful",
            "user": {
                "id": user["id"],
                "name": user["name"],
                "email": user["email"]
            }
        }), 200

    except Exception:

        current_app.logger.exception(
            "Login failed"
        )

        return error_response(
            "Login failed",
            500
        )


@auth_bp.route("/logout", methods=["POST"])
def logout():

    session.clear()

    return jsonify({
        "success": True,
        "message": "Logout successful"
    }), 200


@auth_bp.route("/me", methods=["GET"])
def current_user():

    user_id = session.get("user_id")

    if not isinstance(user_id, int):

        return error_response(
            "Not authenticated",
            401
        )

    user = get_user_by_id(user_id)

    if user is None:

        session.clear()

        return error_response(
            "User not found",
            401
        )

    return jsonify({
        "success": True,
        "user": {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"]
        }
    }), 200