import os

from flask import (
    Blueprint,
    session,
    request,
    jsonify,
    current_app
)

from routes.files import (
    get_file_path,
    read_dataset
)

from services.data_diagnostics import (
    build_diagnostics
)


intelligence_bp = Blueprint(
    "intelligence",
    __name__,
    url_prefix="/api/files"
)


@intelligence_bp.route(
    "/<int:file_id>/intelligence",
    methods=["GET"]
)
def dataset_intelligence(file_id):

    user_id = session.get("user_id")

    if not isinstance(user_id, int):

        return jsonify({
            "success": False,
            "message": "Authentication required"
        }), 401

    target = request.args.get("target")

    try:

        target_index = (
            int(target)
            if target is not None
            else None
        )

    except ValueError:

        return jsonify({
            "success": False,
            "message": "Invalid target column"
        }), 400

    try:

        file, file_path = get_file_path(
            file_id,
            user_id
        )

        if file is None or not file_path:

            return jsonify({
                "success": False,
                "message": "Dataset not found"
            }), 404

        if not os.path.isfile(file_path):

            return jsonify({
                "success": False,
                "message": "Dataset file is missing"
            }), 404

        dataframe = read_dataset(
            file_path,
            file["file_type"]
        )

        if target_index is not None:

            if not 0 <= target_index < dataframe.shape[1]:

                return jsonify({
                    "success": False,
                    "message": "Invalid target column"
                }), 400

        report = build_diagnostics(
            dataframe,
            target_index
        )

        return jsonify({
            "success": True,
            "file_id": file_id,
            "report": report
        })

    except Exception:

        current_app.logger.exception(
            "Dataset intelligence failed"
        )

        return jsonify({
            "success": False,
            "message": "Could not analyze dataset"
        }), 500