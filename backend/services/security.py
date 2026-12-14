from flask import (
    request,
    session,
    jsonify,
    current_app
)


def validate_request_origin():

    if not request.path.startswith("/api/"):
        return None

    fetch_site = request.headers.get("Sec-Fetch-Site")

    if fetch_site in ("cross-site", "same-site"):

        return jsonify({
            "success": False,
            "message": "Cross-origin request rejected"
        }), 403

    origin = request.headers.get("Origin")

    if origin and origin != current_app.config["APP_ORIGIN"]:

        return jsonify({
            "success": False,
            "message": "Invalid request origin"
        }), 403

    return None


def protect_file_routes():

    if request.blueprint != "files":
        return None

    authenticated_user = session.get("user_id")

    if not isinstance(authenticated_user, int):

        return jsonify({
            "success": False,
            "message": "Please log in again"
        }), 401

    requested_ids = []

    requested_ids.extend(
        request.args.getlist("user_id")
    )

    requested_ids.extend(
        request.form.getlist("user_id")
    )

    if request.is_json:

        data = request.get_json(silent=True)

        if not isinstance(data, dict):

            return jsonify({
                "success": False,
                "message": "Invalid JSON request"
            }), 400

        if "user_id" in data:

            requested_ids.append(
                data["user_id"]
            )

    for requested_id in requested_ids:

        if str(requested_id) != str(authenticated_user):

            return jsonify({
                "success": False,
                "message": "Access denied"
            }), 403

    return None