import os
import hashlib

from io import BytesIO
from pathlib import Path

from flask import (
    Blueprint,
    request,
    jsonify,
    session,
    current_app,
    send_file
)

from itsdangerous import (
    URLSafeTimedSerializer,
    BadSignature,
    SignatureExpired
)

from werkzeug.utils import secure_filename

from routes.files import (
    get_file_path,
    read_dataset,
    make_json_safe
)

from services.intelligent_repair import (
    repair_dataset,
    benchmark_repairs
)


repair_bp = Blueprint(
    "repair",
    __name__,
    url_prefix="/api/files"
)

VALID_METHODS = {
    "median",
    "knn",
    "iterative"
}

PREVIEW_EXPIRY = 900


# ============================================================
# ERROR HANDLING
# ============================================================

class RepairError(Exception):

    def __init__(self, message, status=400):

        super().__init__(message)

        self.message = message

        self.status = status


@repair_bp.errorhandler(RepairError)
def handle_repair_error(error):

    return jsonify({

        "success": False,

        "message": error.message

    }), error.status


@repair_bp.errorhandler(Exception)
def handle_unexpected_error(error):

    from werkzeug.exceptions import HTTPException

    if isinstance(error, HTTPException):
        return error

    current_app.logger.exception(
        "Dataset repair failed"
    )

    return jsonify({

        "success": False,

        "message": "Dataset repair failed. Check the backend terminal."

    }), 500


# ============================================================
# AUTHENTICATION AND DATASET ACCESS
# ============================================================

def get_authenticated_user():

    user_id = session.get("user_id")

    if (
        not isinstance(user_id, int)
        or isinstance(user_id, bool)
        or user_id <= 0
    ):

        raise RepairError(
            "Please log in first",
            401
        )

    return user_id


def load_owned_dataset(file_id):

    user_id = get_authenticated_user()

    file, file_path = get_file_path(
        file_id,
        user_id
    )

    if file is None or not os.path.isfile(file_path):

        raise RepairError(
            "File not found",
            404
        )

    fingerprint = calculate_fingerprint(file_path)

    dataframe = read_dataset(
        file_path,
        file["file_type"]
    )

    if dataframe.empty:

        raise RepairError(
            "Dataset is empty"
        )

    if calculate_fingerprint(file_path) != fingerprint:

        raise RepairError(
            "The dataset changed while being read. Please retry.",
            409
        )

    return user_id, file, dataframe, fingerprint


# ============================================================
# FILE FINGERPRINT
# ============================================================

def calculate_fingerprint(file_path):

    with open(file_path, "rb") as file:

        return hashlib.file_digest(
            file,
            "sha256"
        ).hexdigest()


# ============================================================
# REQUEST VALIDATION
# ============================================================

def get_request_data():

    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        raise RepairError(
            "A JSON object is required"
        )

    return data


def get_excluded_positions(data, dataframe):

    positions = data.get(
        "excluded_positions",
        []
    )

    if not isinstance(positions, list):

        raise RepairError(
            "excluded_positions must be a list"
        )

    for position in positions:

        if (
            type(position) is not int
            or position < 0
            or position >= len(dataframe.columns)
        ):

            raise RepairError(
                "Invalid excluded column position"
            )

    return sorted(set(positions))


def get_repair_method(data):

    method = data.get("method", "median")

    if (
        not isinstance(method, str)
        or method not in VALID_METHODS
    ):

        raise RepairError(
            "Unsupported repair method"
        )

    return method


def get_serializer():

    return URLSafeTimedSerializer(

        current_app.secret_key,

        salt="dataset-repair-preview"
    )


# ============================================================
# DATASET SCHEMA
# ============================================================

@repair_bp.route(
    "/<int:file_id>/repair/schema",
    methods=["GET"]
)
def repair_schema(file_id):

    user_id, file, dataframe, fingerprint = (
        load_owned_dataset(file_id)
    )

    columns = []

    for position, column in enumerate(dataframe.columns):

        series = dataframe.iloc[:, position]

        columns.append({

            "position": position,

            "name": str(column),

            "dtype": str(series.dtype),

            "missing_values": int(
                series.isna().sum()
            )
        })

    return jsonify(make_json_safe({

        "success": True,

        "file_id": file_id,

        "rows": len(dataframe),

        "columns": columns

    }))


# ============================================================
# BENCHMARK REPAIR METHODS
# ============================================================

@repair_bp.route(
    "/<int:file_id>/repair/benchmark",
    methods=["POST"]
)
def run_repair_benchmark(file_id):

    user_id, file, dataframe, fingerprint = (
        load_owned_dataset(file_id)
    )

    data = get_request_data()

    excluded = get_excluded_positions(
        data,
        dataframe
    )

    try:

        report = benchmark_repairs(
            dataframe,
            excluded_positions=excluded
        )

    except ValueError:

        raise RepairError(
            "Unable to benchmark the selected columns"
        )

    return jsonify(make_json_safe({

        "success": True,

        "benchmark": report

    }))


# ============================================================
# REPAIR PREVIEW
# ============================================================

@repair_bp.route(
    "/<int:file_id>/repair/preview",
    methods=["POST"]
)
def preview_repair(file_id):

    user_id, file, dataframe, fingerprint = (
        load_owned_dataset(file_id)
    )

    data = get_request_data()

    method = get_repair_method(data)

    excluded = get_excluded_positions(
        data,
        dataframe
    )

    try:

        result = repair_dataset(
            dataframe,
            method=method,
            excluded_positions=excluded
        )

    except ValueError:

        raise RepairError(
            "The selected method cannot repair this dataset"
        )

    repaired = result["dataframe"]

    changes = []

    # Collect up to 20 examples of repaired missing values.

    for position in range(len(dataframe.columns)):

        original_column = dataframe.iloc[:, position]

        repaired_column = repaired.iloc[:, position]

        changed = (
            original_column.isna()
            & repaired_column.notna()
        )

        indexes = changed.to_numpy().nonzero()[0]

        for row_position in indexes:

            changes.append({

                "row_position": int(row_position),

                "column_position": position,

                "column": str(
                    dataframe.columns[position]
                ),

                "before": None,

                "after": make_json_safe(
                    repaired.iloc[row_position, position]
                )
            })

            if len(changes) >= 20:
                break

        if len(changes) >= 20:
            break

    # Sign the exact repair configuration.

    token = get_serializer().dumps({

        "user_id": user_id,

        "file_id": file_id,

        "method": method,

        "excluded_positions": excluded,

        "fingerprint": fingerprint

    })

    return jsonify(make_json_safe({

        "success": True,

        "summary": result["summary"],

        "changes": changes,

        "preview_token": token,

        "expires_in_seconds": PREVIEW_EXPIRY,

        "message": "Review the repair before downloading. The original dataset is unchanged."

    }))


# ============================================================
# DOWNLOAD APPROVED REPAIR
# ============================================================

def recreate_approved_repair(file_id):

    user_id = get_authenticated_user()

    data = get_request_data()

    token = data.get("preview_token")

    if not isinstance(token, str) or not token:

        raise RepairError(
            "A valid preview token is required"
        )

    try:

        approval = get_serializer().loads(

            token,

            max_age=PREVIEW_EXPIRY
        )

    except SignatureExpired:

        raise RepairError(
            "The preview expired. Generate a new preview.",
            400
        )

    except BadSignature:

        raise RepairError(
            "Invalid preview token",
            400
        )

    if (
        approval["user_id"] != user_id
        or approval["file_id"] != file_id
    ):

        raise RepairError(
            "Access denied",
            403
        )

    _, file, dataframe, fingerprint = (
        load_owned_dataset(file_id)
    )

    if approval["fingerprint"] != fingerprint:

        raise RepairError(
            "The dataset changed. Generate a new preview.",
            409
        )

    method = get_repair_method(approval)

    excluded = get_excluded_positions(
        approval,
        dataframe
    )

    try:

        result = repair_dataset(

            dataframe,

            method=method,

            excluded_positions=excluded
        )

    except ValueError:

        raise RepairError(
            "Unable to recreate the selected repair"
        )

    return user_id, file, result, approval


@repair_bp.route(
    "/<int:file_id>/repair/download",
    methods=["POST"]
)
def download_repair(file_id):

    _, file, result, approval = recreate_approved_repair(file_id)
    repaired = result["dataframe"]
    method = approval["method"]

    csv_data = repaired.to_csv(
        index=False
    ).encode("utf-8-sig")

    original_name = secure_filename(
        Path(file["original_name"]).stem
    )

    if not original_name:
        original_name = "dataset"

    download_name = (
        f"{original_name}_{method}_repaired.csv"
    )

    response = send_file(

        BytesIO(csv_data),

        mimetype="text/csv",

        as_attachment=True,

        download_name=download_name
    )

    response.headers["Cache-Control"] = "no-store"

    return response


@repair_bp.route("/<int:file_id>/repair/save", methods=["POST"])
def save_repair_version(file_id):
    from routes.files import save_derived_version

    user_id, file, result, approval = recreate_approved_repair(file_id)
    details = {"operation": "repair_" + approval["method"],
               "excluded_positions": approval["excluded_positions"],
               "summary": make_json_safe(result["summary"])}
    try:
        version = save_derived_version(file, user_id, result["dataframe"], details)
    except ValueError as error:
        raise RepairError(str(error)) from error
    return jsonify({"success": True, "file": version, "transformation": details}), 201
