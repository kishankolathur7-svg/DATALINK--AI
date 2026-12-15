from flask import Blueprint, request, jsonify, session, current_app
from werkzeug.utils import secure_filename

import os
import uuid
import math
import json
import threading
import pandas as pd

from database import get_db_connection

from services.data_quality import analyze_data_quality

from services.data_cleaning import (
    clean_missing_values,
    clean_duplicate_rows,
    find_empty_columns,
    clean_empty_columns,
    save_cleaned_dataset,
    trim_text_whitespace,
    replace_missing_token,
    clip_iqr_outliers
)


# ============================================================
# BLUEPRINT AND CONFIGURATION
# ============================================================

files_bp = Blueprint("files", __name__, url_prefix="/api/files")

BASE_DIR = os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))
)

PROJECT_ROOT = os.path.abspath(
    os.path.join(BASE_DIR, "..")
)

UPLOAD_FOLDER = os.path.join(PROJECT_ROOT, "uploads")
CLEANED_FOLDER = os.path.join(PROJECT_ROOT, "cleaned")

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(CLEANED_FOLDER, exist_ok=True)

ALLOWED_EXTENSIONS = {"csv", "xlsx", "xls"}
MAX_FILE_SIZE = 50 * 1024 * 1024
EXPERIMENT_LOCK = threading.BoundedSemaphore(1)
EXPERIMENT_LEASE_SECONDS = 7200


# ============================================================
# JSON SAFE CONVERSION
# ============================================================

def make_json_safe(value):

    if value is None:
        return None

    if isinstance(value, dict):
        return {
            str(key): make_json_safe(item)
            for key, item in value.items()
        }

    if isinstance(value, (list, tuple, set)):
        return [make_json_safe(item) for item in value]

    if hasattr(value, "item"):
        try:
            value = value.item()
        except Exception:
            pass

    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return value

    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            return None
        return value.isoformat()

    try:
        missing = pd.isna(value)

        if isinstance(missing, bool):
            if missing:
                return None

    except Exception:
        pass

    return value


# ============================================================
# FILE HELPERS
# ============================================================

def allowed_file(filename):

    if not filename:
        return False

    if "." not in filename:
        return False

    extension = filename.rsplit(".", 1)[1].lower()

    return extension in ALLOWED_EXTENSIONS


def get_file_path(file_id, user_id):

    connection = get_db_connection()

    try:
        file = connection.execute(
            """
            SELECT
                id,
                original_name,
                stored_name,
                file_type,
                file_size
            FROM uploaded_files
            WHERE id = ?
            AND user_id = ?
            AND archived_at IS NULL
            """,
            (file_id, user_id)
        ).fetchone()

    finally:
        connection.close()

    if file is None:
        return None, None

    file_path = os.path.join(
        UPLOAD_FOLDER,
        file["stored_name"]
    )

    return file, file_path


def read_dataset(file_path, file_type):

    file_type = str(file_type).lower()

    if file_type == "csv":
        return pd.read_csv(file_path)

    if file_type in {"xlsx", "xls"}:
        return pd.read_excel(file_path)

    raise ValueError("Unsupported file type")


def get_user_id():

    user_id = request.args.get("user_id")

    if user_id is None:
        user_id = request.form.get("user_id")

    if user_id is None:
        return None

    try:
        return int(user_id)

    except (TypeError, ValueError):
        return None


# ============================================================
# UPLOAD DATASET
# ============================================================

@files_bp.route("/upload", methods=["POST"])
def upload_file():

    from flask import current_app
    created_path = None
    try:

        user_id = request.form.get("user_id")

        if user_id is None:
            return jsonify({
                "success": False,
                "message": "User ID is required"
            }), 400

        try:
            user_id = int(user_id)

        except ValueError:
            return jsonify({
                "success": False,
                "message": "Invalid user ID"
            }), 400

        if "file" not in request.files:
            return jsonify({
                "success": False,
                "message": "No file was uploaded"
            }), 400

        uploaded_file = request.files["file"]

        if not uploaded_file.filename:
            return jsonify({
                "success": False,
                "message": "No file selected"
            }), 400

        if not allowed_file(uploaded_file.filename):
            return jsonify({
                "success": False,
                "message": "Unsupported file type. Only CSV, XLSX and XLS files are allowed."
            }), 400

        original_name = secure_filename(
            uploaded_file.filename
        )

        if not allowed_file(original_name):
            return jsonify({"success": False, "message": "Invalid file name"}), 400

        extension = original_name.rsplit(".", 1)[1].lower()

        stored_name = f"{uuid.uuid4().hex}.{extension}"

        file_path = os.path.join(
            UPLOAD_FOLDER,
            stored_name
        )

        with open(file_path, "xb") as destination:
            created_path = file_path
            uploaded_file.save(destination)

        if not os.path.exists(file_path):
            return jsonify({
                "success": False,
                "message": "Failed to save uploaded file"
            }), 500

        file_size = os.path.getsize(file_path)
        if file_size > MAX_FILE_SIZE:
            return jsonify({"success": False, "message": "File size exceeds 50 MB limit"}), 400

        connection = get_db_connection()

        try:

            cursor = connection.execute(
                """
                INSERT INTO uploaded_files
                (
                    user_id,
                    original_name,
                    stored_name,
                    file_type,
                    file_size
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    original_name,
                    stored_name,
                    extension,
                    file_size
                )
            )

            connection.execute(
                "INSERT INTO dataset_events (file_id, user_id, action, detail) VALUES (?, ?, ?, ?)",
                (cursor.lastrowid, user_id, "uploaded", original_name)
            )

            connection.commit()
            created_path = None

            file_id = cursor.lastrowid

        finally:
            connection.close()

        try:
            record_upload_drift(user_id, file_id)
        except Exception:
            current_app.logger.exception("Automatic drift monitoring failed")

        return jsonify(make_json_safe({

            "success": True,

            "message": "File uploaded successfully",

            "file": {
                "id": file_id,
                "name": original_name,
                "type": extension,
                "size": file_size
            }

        })), 201

    except Exception:
        current_app.logger.exception("File upload failed")

        return jsonify({
            "success": False,
            "message": "Could not upload file"
        }), 500
    finally:
        if created_path is not None:
            try:
                os.remove(created_path)
            except FileNotFoundError:
                pass
            except OSError:
                current_app.logger.exception("Could not remove incomplete upload")


# ============================================================
# LIST DATASETS
# ============================================================

@files_bp.route("/list", methods=["GET"])
def list_files():

    user_id = get_user_id()

    if user_id is None:
        return jsonify({
            "success": False,
            "message": "Valid user ID is required"
        }), 400

    try:

        connection = get_db_connection()

        try:

            rows = connection.execute(
                """
                SELECT
                    id,
                    original_name,
                    file_type,
                    file_size,
                    uploaded_at
                FROM uploaded_files
                WHERE user_id = ?
                AND archived_at IS NULL
                ORDER BY uploaded_at DESC
                """,
                (user_id,)
            ).fetchall()

        finally:
            connection.close()

        files = []

        for row in rows:

            files.append({
                "id": row["id"],
                "name": row["original_name"],
                "type": row["file_type"],
                "size": row["file_size"],
                "uploaded_at": row["uploaded_at"]
            })

        return jsonify(make_json_safe({
            "success": True,
            "files": files
        }))

    except Exception:

        current_app.logger.exception("Could not load files")
        return jsonify({
            "success": False,
            "message": "Could not load files"
        }), 500


# ============================================================
# BASIC DATASET ANALYSIS
# ============================================================

@files_bp.route("/<int:file_id>/download", methods=["GET"])
def download_file(file_id):
    from flask import send_file

    file, path = get_file_path(file_id, session.get("user_id"))
    if file is None or not os.path.isfile(path):
        return jsonify({"success": False, "message": "File not found"}), 404
    return send_file(path, as_attachment=True, download_name=file["original_name"])


@files_bp.route("/<int:file_id>/rename", methods=["PATCH"])
def rename_file(file_id):
    user_id = session.get("user_id")
    data = request.get_json(silent=True)
    name = data.get("name") if isinstance(data, dict) else None
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 255:
        return jsonify({"success": False, "message": "Name must be 1 to 255 characters"}), 400
    name = name.strip()
    if any(ord(character) < 32 for character in name):
        return jsonify({"success": False, "message": "Name contains control characters"}), 400
    connection = get_db_connection()
    try:
        result = connection.execute(
            "UPDATE uploaded_files SET original_name = ? WHERE id = ? AND user_id = ? AND archived_at IS NULL",
            (name, file_id, user_id)
        )
        if not result.rowcount:
            return jsonify({"success": False, "message": "File not found"}), 404
        connection.execute(
            "INSERT INTO dataset_events (file_id, user_id, action, detail) VALUES (?, ?, ?, ?)",
            (file_id, user_id, "renamed", name)
        )
        connection.commit()
        return jsonify({"success": True, "id": file_id, "name": name})
    finally:
        connection.close()


@files_bp.route("/<int:file_id>/archive", methods=["POST"])
def archive_file(file_id):
    connection = get_db_connection()
    try:
        result = connection.execute(
            "UPDATE uploaded_files SET archived_at = CURRENT_TIMESTAMP "
            "WHERE id = ? AND user_id = ? AND archived_at IS NULL",
            (file_id, session.get("user_id"))
        )
        if not result.rowcount:
            return jsonify({"success": False, "message": "File not found"}), 404
        connection.execute(
            "INSERT INTO dataset_events (file_id, user_id, action) VALUES (?, ?, ?)",
            (file_id, session.get("user_id"), "archived")
        )
        connection.commit()
        return jsonify({"success": True})
    finally:
        connection.close()


@files_bp.route("/archived", methods=["GET"])
def archived_files():
    connection = get_db_connection()
    try:
        rows = connection.execute(
            "SELECT id, original_name, archived_at FROM uploaded_files "
            "WHERE user_id = ? AND archived_at IS NOT NULL ORDER BY archived_at DESC, id DESC",
            (session.get("user_id"),)
        ).fetchall()
        return jsonify({"success": True, "files": [dict(row) for row in rows]})
    finally:
        connection.close()


@files_bp.route("/<int:file_id>/restore", methods=["POST"])
def restore_file(file_id):
    connection = get_db_connection()
    try:
        result = connection.execute(
            "UPDATE uploaded_files SET archived_at = NULL "
            "WHERE id = ? AND user_id = ? AND archived_at IS NOT NULL",
            (file_id, session.get("user_id"))
        )
        if not result.rowcount:
            return jsonify({"success": False, "message": "File not found"}), 404
        connection.execute(
            "INSERT INTO dataset_events (file_id, user_id, action) VALUES (?, ?, ?)",
            (file_id, session.get("user_id"), "restored")
        )
        connection.commit()
        return jsonify({"success": True})
    finally:
        connection.close()


@files_bp.route("/activity", methods=["GET"])
def dataset_activity():
    connection = get_db_connection()
    try:
        rows = connection.execute(
            "SELECT e.file_id, e.action, e.detail, e.created_at, f.original_name "
            "FROM dataset_events e JOIN uploaded_files f ON f.id = e.file_id "
            "WHERE e.user_id = ? AND f.user_id = ? ORDER BY e.id DESC LIMIT 50",
            (session.get("user_id"), session.get("user_id"))
        ).fetchall()
        return jsonify({"success": True, "events": [dict(row) for row in rows]})
    finally:
        connection.close()


@files_bp.route("/overview", methods=["GET"])
def dataset_overview():
    user_id = session.get("user_id")
    connection = get_db_connection()
    try:
        datasets = connection.execute(
            "SELECT COUNT(*) AS count, COALESCE(SUM(file_size), 0) AS size FROM uploaded_files WHERE user_id = ? AND archived_at IS NULL",
            (user_id,)).fetchone()
        experiment_count = connection.execute(
            "SELECT COUNT(*) AS count FROM experiments WHERE user_id = ?", (user_id,)).fetchone()["count"]
        return jsonify({"success": True, "datasets": datasets["count"], "storage_bytes": datasets["size"], "experiments": experiment_count})
    finally:
        connection.close()


def record_upload_drift(user_id, current_id):
    """Compare a new upload against the owner's enabled baseline, if configured."""
    from services.drift import compare_datasets

    connection = get_db_connection()
    try:
        monitor = connection.execute(
            "SELECT baseline_file_id, threshold FROM drift_monitors WHERE user_id = ? AND enabled = 1",
            (user_id,)).fetchone()
    finally:
        connection.close()
    if monitor is None or monitor["baseline_file_id"] == current_id:
        return
    baseline_id, threshold = monitor["baseline_file_id"], monitor["threshold"]
    baseline, baseline_path = get_file_path(baseline_id, user_id)
    current, current_path = get_file_path(current_id, user_id)
    if baseline is None or current is None or not os.path.isfile(baseline_path) or not os.path.isfile(current_path):
        status = "skipped"
        summary = {"message": "Baseline or uploaded file is unavailable; restore the baseline if it is archived."}
    else:
        try:
            comparison = compare_datasets(read_dataset(baseline_path, baseline["file_type"]),
                                          read_dataset(current_path, current["file_type"]))
            compared = [column for column in comparison["columns"] if column["kind"] in {"numeric", "categorical"}
                        and min(column["reference_observations"], column["current_observations"]) >= 10]
            flagged = [{"column": column["column"], "distance": column.get("ks_statistic", column.get("total_variation"))}
                       for column in compared if column.get("ks_statistic", column.get("total_variation")) > threshold]
            mismatched = [column["column"] for column in comparison["columns"] if column["kind"] == "type_mismatch"]
            insufficient = [column["column"] for column in comparison["columns"] if column["kind"] == "insufficient_data" or
                            (column["kind"] in {"numeric", "categorical"} and
                             min(column["reference_observations"], column["current_observations"]) < 10)]
            changed_schema = bool(comparison["reference_only"] or comparison["current_only"] or mismatched)
            status = "alert" if flagged or changed_schema else ("inconclusive" if insufficient or not compared else "ok")
            summary = {"compared_columns": len(compared), "flagged_columns": flagged,
                       "reference_only": comparison["reference_only"], "current_only": comparison["current_only"],
                       "type_mismatch": mismatched, "insufficient_columns": insufficient,
                       "reference_sampled_rows": comparison["reference_sampled_rows"],
                       "current_sampled_rows": comparison["current_sampled_rows"]}
        except Exception:
            current_app.logger.exception("Drift comparison failed for an uploaded dataset")
            status = "error"
            summary = {"message": "Comparison failed; check file formats and column limits."}
    connection = get_db_connection()
    try:
        connection.execute(
            "INSERT INTO drift_events (user_id, baseline_file_id, current_file_id, threshold, status, summary_json) VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, baseline_id, current_id, threshold, status, json.dumps(make_json_safe(summary), allow_nan=False)))
        connection.commit()
    finally:
        connection.close()


@files_bp.route("/drift-monitor", methods=["GET", "PUT"])
def drift_monitor():
    user_id = session.get("user_id")
    if request.method == "PUT":
        data = request.get_json(silent=True) or {}
        enabled = data.get("enabled")
        if type(enabled) is not bool:
            return jsonify({"success": False, "message": "Enabled must be true or false"}), 400
        connection = get_db_connection()
        try:
            if not enabled:
                connection.execute("UPDATE drift_monitors SET enabled = 0, updated_at = CURRENT_TIMESTAMP WHERE user_id = ?", (user_id,))
            else:
                baseline_id, threshold = data.get("baseline_id"), data.get("threshold")
                if type(baseline_id) is not int or type(threshold) not in (int, float) or not 0 <= threshold <= 1 or not math.isfinite(threshold):
                    return jsonify({"success": False, "message": "Choose a baseline and threshold between 0 and 1"}), 400
                baseline, path = get_file_path(baseline_id, user_id)
                if baseline is None or not os.path.isfile(path):
                    return jsonify({"success": False, "message": "Baseline dataset not found"}), 404
                connection.execute("""
                    INSERT INTO drift_monitors (user_id, baseline_file_id, threshold, enabled) VALUES (?, ?, ?, 1)
                    ON CONFLICT(user_id) DO UPDATE SET baseline_file_id=excluded.baseline_file_id,
                        threshold=excluded.threshold, enabled=1, updated_at=CURRENT_TIMESTAMP
                """, (user_id, baseline_id, float(threshold)))
            connection.commit()
            return jsonify({"success": True})
        finally:
            connection.close()
    connection = get_db_connection()
    try:
        monitor = connection.execute(
            "SELECT baseline_file_id, threshold, enabled, updated_at FROM drift_monitors WHERE user_id = ?", (user_id,)).fetchone()
        events = connection.execute("""
            SELECT e.id, e.baseline_file_id, e.current_file_id, e.threshold, e.status, e.summary_json,
                   e.created_at, b.original_name AS baseline_name, c.original_name AS current_name
            FROM drift_events e JOIN uploaded_files b ON b.id = e.baseline_file_id AND b.user_id = e.user_id
            JOIN uploaded_files c ON c.id = e.current_file_id AND c.user_id = e.user_id
            WHERE e.user_id = ? ORDER BY e.id DESC LIMIT 50
        """, (user_id,)).fetchall()
        return jsonify({"success": True, "monitor": dict(monitor) if monitor else None,
                        "events": [{"id": row["id"], "baseline_id": row["baseline_file_id"],
                                    "current_id": row["current_file_id"], "baseline_name": row["baseline_name"],
                                    "current_name": row["current_name"], "threshold": row["threshold"],
                                    "status": row["status"], "summary": json.loads(row["summary_json"]),
                                    "created_at": row["created_at"]} for row in events]})
    finally:
        connection.close()


def acquire_training_lease():
    """Acquire the shared SQLite training slot, allowing expired crash leases to recover."""
    import time
    token = uuid.uuid4().hex
    now = int(time.time())
    connection = get_db_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM training_leases WHERE slot = 1 AND expires_at <= ?", (now,))
        result = connection.execute(
            "INSERT OR IGNORE INTO training_leases (slot, owner_token, expires_at) VALUES (1, ?, ?)",
            (token, now + EXPERIMENT_LEASE_SECONDS))
        connection.commit()
        return token if result.rowcount else None
    finally:
        connection.close()


def release_training_lease(token):
    connection = get_db_connection()
    try:
        connection.execute("DELETE FROM training_leases WHERE slot = 1 AND owner_token = ?", (token,))
        connection.commit()
    finally:
        connection.close()


@files_bp.route("/<int:file_id>/experiments", methods=["GET", "POST"])
def experiments(file_id):
    import hashlib
    from flask import current_app
    from services.automl import run_experiment

    user_id = session.get("user_id")
    file, path = get_file_path(file_id, user_id)
    if file is None or not os.path.isfile(path):
        return jsonify({"success": False, "message": "File not found"}), 404
    if request.method == "GET":
        connection = get_db_connection()
        try:
            rows = connection.execute(
                "SELECT id, result_json, created_at, model_name FROM experiments WHERE file_id = ? AND user_id = ? ORDER BY id DESC LIMIT 50",
                (file_id, user_id)).fetchall()
            return jsonify({"success": True, "experiments": [
                {"id": row["id"], "created_at": row["created_at"], "model_available": bool(row["model_name"]), "result": json.loads(row["result_json"])}
                for row in rows]})
        finally:
            connection.close()
    data = request.get_json(silent=True) or {}
    if not EXPERIMENT_LOCK.acquire(blocking=False):
        return jsonify({"success": False, "message": "Another experiment is running; please retry shortly"}), 429
    generated_model = None
    lease_token = None
    try:
        import joblib
        lease_token = acquire_training_lease()
        if lease_token is None:
            return jsonify({"success": False, "message": "Another experiment is running; please retry shortly"}), 429
        def file_digest():
            digest = hashlib.sha256()
            with open(path, "rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(chunk)
            return digest.hexdigest()

        before = file_digest()
        frame = read_dataset(path, file["file_type"])
        if before != file_digest():
            return jsonify({"success": False, "message": "Dataset changed while being read; retry"}), 409
        raw_result, model = run_experiment(frame, data.get("target"), data.get("task"), return_estimator=True,
                                           selection_metric=data.get("selection_metric"),
                                           split_strategy=data.get("split_strategy", "automatic"),
                                           group_position=data.get("group_position"))
        result = make_json_safe(raw_result)
        result["dataset_sha256"] = before
        result["model_saved"] = True
        model_directory = current_app.config["MODEL_FOLDER"]
        os.makedirs(model_directory, exist_ok=True)
        model_name = f"{uuid.uuid4().hex}.joblib"
        candidate_model = os.path.join(model_directory, model_name)
        descriptor = os.open(candidate_model, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        generated_model = candidate_model
        with os.fdopen(descriptor, "wb") as destination:
            joblib.dump(model, destination, compress=3)
        with open(candidate_model, "rb") as source:
            model_hash = hashlib.file_digest(source, "sha256").hexdigest()
        connection = get_db_connection()
        try:
            cursor = connection.execute(
                "INSERT INTO experiments (file_id, user_id, result_json, model_name, model_sha256) VALUES (?, ?, ?, ?, ?)",
                (file_id, user_id, json.dumps(result, allow_nan=False), model_name, model_hash))
            connection.commit()
            generated_model = None
            experiment_id = cursor.lastrowid
        finally:
            connection.close()
        return jsonify({"success": True, "id": experiment_id, "result": result}), 201
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    except Exception:
        current_app.logger.exception("Experiment failed")
        return jsonify({"success": False, "message": "Could not run experiment"}), 422
    finally:
        try:
            try:
                if generated_model and os.path.isfile(generated_model):
                    os.remove(generated_model)
            finally:
                if lease_token:
                    release_training_lease(lease_token)
        finally:
            EXPERIMENT_LOCK.release()


class ModelAccessError(Exception):
    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


def load_owned_model(user_id, file_id, experiment_id):
    import hashlib
    import io
    import re
    import joblib
    from flask import current_app

    connection = get_db_connection()
    try:
        row = connection.execute(
            "SELECT model_name, model_sha256 FROM experiments WHERE id = ? AND file_id = ? AND user_id = ?",
            (experiment_id, file_id, user_id)).fetchone()
    finally:
        connection.close()
    if row is None or not row["model_name"]:
        raise ModelAccessError("Saved model not found", 404)
    if not re.fullmatch(r"[0-9a-f]{32}\.joblib", row["model_name"]):
        raise ModelAccessError("Saved model is invalid", 409)
    path = os.path.join(current_app.config["MODEL_FOLDER"], row["model_name"])
    try:
        with open(path, "rb") as source:
            model_bytes = source.read(100 * 1024 * 1024 + 1)
    except FileNotFoundError:
        raise ModelAccessError("Saved model not found", 404)
    if len(model_bytes) > 100 * 1024 * 1024 or hashlib.sha256(model_bytes).hexdigest() != row["model_sha256"]:
        raise ModelAccessError("Saved model integrity check failed", 409)
    # Only application-generated models whose bytes match the recorded digest are loaded.
    return joblib.load(io.BytesIO(model_bytes))


@files_bp.route("/<int:file_id>/experiments/<int:experiment_id>/predict", methods=["GET"])
def predict_experiment(file_id, experiment_id):
    import csv
    import io
    from flask import Response, current_app
    from services.automl import predict_dataset

    user_id = session.get("user_id")
    training_file, _ = get_file_path(file_id, user_id)
    try:
        prediction_id = int(request.args.get("dataset", ""))
    except ValueError:
        return jsonify({"success": False, "message": "Choose a dataset for prediction"}), 400
    prediction_file, prediction_path = get_file_path(prediction_id, user_id)
    if training_file is None or prediction_file is None or not os.path.isfile(prediction_path):
        return jsonify({"success": False, "message": "Dataset not found"}), 404
    try:
        model = load_owned_model(user_id, file_id, experiment_id)
        frame = read_dataset(prediction_path, prediction_file["file_type"])
        predictions = predict_dataset(frame, model)
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["row_number", "prediction"])
        for index, prediction in enumerate(predictions, 1):
            value = prediction.item() if hasattr(prediction, "item") else prediction
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
                value = "'" + value
            writer.writerow([index, value])
        return Response(output.getvalue(), mimetype="text/csv", headers={
            "Content-Disposition": 'attachment; filename="predictions.csv"', "X-Content-Type-Options": "nosniff"})
    except ModelAccessError as error:
        return jsonify({"success": False, "message": str(error)}), error.status
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    except Exception:
        current_app.logger.exception("Prediction failed")
        return jsonify({"success": False, "message": "Could not generate predictions"}), 422


@files_bp.route("/<int:file_id>/experiments/<int:experiment_id>/explain", methods=["GET"])
def explain_experiment(file_id, experiment_id):
    from flask import current_app
    from services.automl import explain_prediction

    user_id = session.get("user_id")
    training_file, _ = get_file_path(file_id, user_id)
    try:
        dataset_id = int(request.args.get("dataset", ""))
        row_number = int(request.args.get("row", ""))
    except ValueError:
        return jsonify({"success": False, "message": "Choose a dataset and valid row number"}), 400
    source, path = get_file_path(dataset_id, user_id)
    if training_file is None or source is None or not os.path.isfile(path):
        return jsonify({"success": False, "message": "Dataset not found"}), 404
    try:
        model = load_owned_model(user_id, file_id, experiment_id)
        result = explain_prediction(read_dataset(path, source["file_type"]), model, row_number)
        return jsonify(make_json_safe({"success": True, "explanation": result}))
    except ModelAccessError as error:
        return jsonify({"success": False, "message": str(error)}), error.status
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    except Exception:
        current_app.logger.exception("Local explanation failed")
        return jsonify({"success": False, "message": "Could not explain prediction"}), 422


def save_derived_version(file, user_id, dataframe, details):
    """Persist a new owned version and its lineage without modifying its parent."""
    generated_path = None
    try:
        if dataframe.empty or not len(dataframe.columns):
            raise ValueError("The result must contain at least one row and one column")
        stored_name = f"{uuid.uuid4().hex}.csv"
        candidate_path = os.path.join(UPLOAD_FOLDER, stored_name)
        with open(candidate_path, "x", encoding="utf-8", newline="") as destination:
            generated_path = candidate_path
            dataframe.to_csv(destination, index=False)
        size = os.path.getsize(generated_path)
        if size > MAX_FILE_SIZE:
            raise ValueError("Derived dataset exceeds the 50 MB limit")
        display_name = f"{os.path.splitext(file['original_name'])[0][:200]} - derived.csv"
        connection = get_db_connection()
        try:
            cursor = connection.execute(
                "INSERT INTO uploaded_files (user_id, original_name, stored_name, file_type, file_size) VALUES (?, ?, ?, 'csv', ?)",
                (user_id, display_name, stored_name, size))
            child_id = cursor.lastrowid
            connection.execute("INSERT INTO dataset_lineage (child_id, parent_id, user_id, operation_json) VALUES (?, ?, ?, ?)",
                               (child_id, file["id"], user_id, json.dumps(make_json_safe(details), allow_nan=False)))
            connection.execute("INSERT INTO dataset_events (file_id, user_id, action, detail) VALUES (?, ?, ?, ?)",
                               (child_id, user_id, "derived", display_name))
            connection.commit()
            generated_path = None
        finally:
            connection.close()
        return {"id": child_id, "name": display_name}
    finally:
        if generated_path and os.path.isfile(generated_path):
            os.remove(generated_path)


@files_bp.route("/<int:file_id>/features", methods=["POST"])
def create_feature_version(file_id):
    from flask import current_app
    from services.feature_engineering import engineer_feature

    user_id = session.get("user_id")
    file, path = get_file_path(file_id, user_id)
    if file is None or not os.path.isfile(path):
        return jsonify({"success": False, "message": "File not found"}), 404
    data = request.get_json(silent=True) or {}
    try:
        original = read_dataset(path, file["file_type"])
        derived, details = engineer_feature(original, data.get("operation"), data.get("first"), data.get("second"), data.get("name"))
        child = save_derived_version(file, user_id, derived, details)
        return jsonify({"success": True, "file": child, "transformation": details}), 201
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    except Exception:
        current_app.logger.exception("Feature engineering failed")
        return jsonify({"success": False, "message": "Could not create derived dataset"}), 422


@files_bp.route("/<int:file_id>/experiments/<int:experiment_id>/report.html", methods=["GET"])
def experiment_report(file_id, experiment_id):
    from flask import Response, render_template_string

    user_id = session.get("user_id")
    file, _ = get_file_path(file_id, user_id)
    if file is None:
        return jsonify({"success": False, "message": "File not found"}), 404
    connection = get_db_connection()
    try:
        row = connection.execute(
            "SELECT result_json, created_at FROM experiments WHERE id = ? AND file_id = ? AND user_id = ?",
            (experiment_id, file_id, user_id)).fetchone()
    finally:
        connection.close()
    if row is None:
        return jsonify({"success": False, "message": "Experiment not found"}), 404
    report = json.loads(row["result_json"])
    html = render_template_string("""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><title>Experiment report</title>
<style>body{font-family:system-ui,sans-serif;max-width:1000px;margin:2rem auto;padding:0 1rem;color:#172033}table{border-collapse:collapse;width:100%}th,td{border:1px solid #b7c2d0;padding:.5rem;text-align:left;overflow-wrap:anywhere}th{background:#eef2f7}</style></head>
<body><h1>Experiment report</h1><p>Dataset: {{ name }}</p><p>Created: {{ created }} UTC</p>
<p>Task: {{ report.task }}; target: {{ report.target }}; selected model: {{ report.selected_model }}</p>
<p>Dataset SHA-256: {{ report.dataset_sha256 }}</p><p>Rows used: {{ report.rows_used }}{% if report.sampled %} (sampled){% endif %}. Train: {{ report.split.train }}, validation: {{ report.split.validation }}, test: {{ report.split.test }}.</p>
{% if report.get('split_method') == 'grouped_feature_vectors' %}<p>{{ report.duplicate_feature_rows }} repeated feature rows were grouped to keep identical input vectors in the same split. Class proportions may differ between splits.</p>{% endif %}
{% if report.get('split_method') == 'grouped_entity' %}<p>Records were grouped by {{ report.group_column }}, which was excluded from model inputs. Exact feature duplicates belonging to different entities may still appear in different splits.</p>{% endif %}
{% if report.get('split_method') == 'chronological' %}<p>Rows were split in their existing order, without verifying timestamps. Confirm that the source is sorted chronologically and that features do not contain future information.</p>{% endif %}
<h2>Validation leaderboard</h2><p>Selection metric: {{ report.selection_metric }} (higher is better).</p>
<table><thead><tr><th>Model</th><th>Validation score</th></tr></thead><tbody>{% for item in report.leaderboard %}<tr><td>{{ item.model }}</td><td>{{ item.validation_score }}</td></tr>{% endfor %}</tbody></table>
<h2>Held-out test metrics</h2><ul>{% for name, value in report.test_metrics.items() %}<li>{{ name }}: {{ value }}</li>{% endfor %}</ul>
<h2>Permutation importance</h2><p>Measured on held-out test data using {{ report.get('importance_metric', report.selection_metric) }}; associations are not causal.</p>
<table><thead><tr><th>Feature</th><th>Importance</th></tr></thead><tbody>{% for item in report.feature_importance %}<tr><td>{{ item.column }}</td><td>{{ item.importance }}</td></tr>{% endfor %}</tbody></table>
<p>Repeated decisions based on this test set can overfit it. Review columns for target leakage and evaluate on new data before deployment.</p></body></html>""", name=file["original_name"], created=row["created_at"], report=report)
    return Response(html, mimetype="text/html", headers={
        "Content-Disposition": 'attachment; filename="experiment-report.html"',
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    })


@files_bp.route("/<int:file_id>/clean-version", methods=["POST"])
def create_clean_version(file_id):
    from flask import current_app

    user_id = session.get("user_id")
    file, path = get_file_path(file_id, user_id)
    if file is None or not os.path.isfile(path):
        return jsonify({"success": False, "message": "File not found"}), 404
    data = request.get_json(silent=True) or {}
    operation = data.get("operation")
    try:
        original = read_dataset(path, file["file_type"])
        if not isinstance(operation, str):
            raise ValueError("Unknown cleaning operation")
        if operation == "duplicates":
            result = clean_duplicate_rows(original)
        elif operation == "empty_columns":
            result = clean_empty_columns(original)
        elif operation == "trim_whitespace":
            result = trim_text_whitespace(original)
        elif operation == "replace_missing_token":
            result = replace_missing_token(original, data.get("position"), data.get("token"))
        elif operation == "clip_iqr":
            result = clip_iqr_outliers(original)
        elif operation in {"mean", "median", "mode", "drop_rows"}:
            result = clean_missing_values(original, operation)
        else:
            raise ValueError("Unknown cleaning operation")
        details = {"operation": "clean_" + operation, "summary": make_json_safe(result["summary"])}
        child = save_derived_version(file, user_id, result["dataframe"], details)
        return jsonify({"success": True, "file": child, "transformation": details}), 201
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    except Exception:
        current_app.logger.exception("Cleaning failed")
        return jsonify({"success": False, "message": "Could not create cleaned dataset"}), 422


@files_bp.route("/<int:file_id>/structure", methods=["POST"])
def structure_file(file_id):
    from flask import current_app
    from services.structuring import structure_dataset

    user_id = session.get("user_id")
    file, path = get_file_path(file_id, user_id)
    if file is None or not os.path.isfile(path):
        return jsonify({"success": False, "message": "File not found"}), 404
    data = request.get_json(silent=True) or {}
    try:
        frame = read_dataset(path, file["file_type"])
        derived, details = structure_dataset(frame, data.get("operation"), data.get("position"), data.get("name"))
        child = save_derived_version(file, user_id, derived, details)
        return jsonify({"success": True, "file": child, "transformation": details}), 201
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    except Exception:
        current_app.logger.exception("Dataset structuring failed")
        return jsonify({"success": False, "message": "Could not structure dataset"}), 422


@files_bp.route("/<int:file_id>/drift", methods=["GET"])
def compare_drift(file_id):
    from flask import current_app
    from services.drift import compare_datasets

    user_id = session.get("user_id")
    reference, reference_path = get_file_path(file_id, user_id)
    try:
        other_id = int(request.args.get("current", ""))
    except ValueError:
        return jsonify({"success": False, "message": "Choose a comparison dataset"}), 400
    current, current_path = get_file_path(other_id, user_id)
    if reference is None or current is None or not os.path.isfile(reference_path) or not os.path.isfile(current_path):
        return jsonify({"success": False, "message": "Dataset not found"}), 404
    try:
        report = compare_datasets(read_dataset(reference_path, reference["file_type"]),
                                  read_dataset(current_path, current["file_type"]))
        return jsonify({"success": True, "comparison": report})
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    except Exception:
        current_app.logger.exception("Drift comparison failed")
        return jsonify({"success": False, "message": "Could not compare datasets"}), 422


@files_bp.route("/<int:file_id>/lineage", methods=["GET"])
def dataset_lineage(file_id):
    user_id = session.get("user_id")
    file, _ = get_file_path(file_id, user_id)
    if file is None:
        return jsonify({"success": False, "message": "File not found"}), 404
    connection = get_db_connection()
    try:
        row = connection.execute(
            "SELECT parent_id, operation_json, created_at FROM dataset_lineage WHERE child_id = ? AND user_id = ?",
            (file_id, user_id)).fetchone()
        parent = None if row is None else {"id": row["parent_id"], "operation": json.loads(row["operation_json"]), "created_at": row["created_at"]}
        return jsonify({"success": True, "parent": parent})
    finally:
        connection.close()


@files_bp.route("/<int:file_id>/versions", methods=["GET"])
def dataset_versions(file_id):
    user_id = session.get("user_id")
    file, _ = get_file_path(file_id, user_id)
    if file is None:
        return jsonify({"success": False, "message": "File not found"}), 404
    connection = get_db_connection()
    try:
        # Bound traversal even if a database has been manually modified into a cycle.
        ancestors = connection.execute("""
            WITH RECURSIVE ancestry(id, depth) AS (
                SELECT ?, 0
                UNION ALL
                SELECT d.parent_id, ancestry.depth + 1 FROM dataset_lineage d
                JOIN ancestry ON d.child_id = ancestry.id
                JOIN uploaded_files parent ON parent.id = d.parent_id AND parent.user_id = ?
                WHERE d.user_id = ? AND ancestry.depth < 100
            ) SELECT id, depth FROM ancestry ORDER BY depth DESC LIMIT 1
        """, (file_id, user_id, user_id)).fetchone()
        if ancestors["depth"] >= 100:
            return jsonify({"success": False, "message": "Dataset lineage is too deep"}), 422
        rows = connection.execute("""
            WITH RECURSIVE versions(id, parent_id, depth, operation_json) AS (
                SELECT ?, NULL, 0, NULL
                UNION ALL
                SELECT d.child_id, d.parent_id, versions.depth + 1, d.operation_json
                FROM dataset_lineage d JOIN versions ON d.parent_id = versions.id
                JOIN uploaded_files child ON child.id = d.child_id AND child.user_id = ?
                WHERE d.user_id = ? AND versions.depth < 100
            )
            SELECT v.id, v.parent_id, v.depth, v.operation_json, f.original_name, f.uploaded_at, f.archived_at
            FROM versions v JOIN uploaded_files f ON f.id = v.id AND f.user_id = ?
            ORDER BY v.depth, v.id LIMIT 1001
        """, (ancestors["id"], user_id, user_id, user_id)).fetchall()
        truncated = len(rows) > 1000
        return jsonify({"success": True, "truncated": truncated, "versions": [
            {"id": row["id"], "parent_id": row["parent_id"], "depth": row["depth"],
             "name": row["original_name"], "created_at": row["uploaded_at"],
             "archived": row["archived_at"] is not None,
             "operation": json.loads(row["operation_json"]) if row["operation_json"] else None}
            for row in rows[:1000]]})
    finally:
        connection.close()


@files_bp.route("/<int:file_id>/explore", methods=["GET"])
def explore_file(file_id):
    from services.exploratory import describe_dataset
    from flask import current_app

    file, path = get_file_path(file_id, session.get("user_id"))
    if file is None or not os.path.isfile(path):
        return jsonify({"success": False, "message": "File not found"}), 404
    try:
        return jsonify(make_json_safe({"success": True, "analysis": describe_dataset(
            read_dataset(path, file["file_type"])
        )}))
    except Exception:
        current_app.logger.exception("Dataset exploration failed")
        return jsonify({"success": False, "message": "Unable to analyze dataset"}), 422


@files_bp.route("/<int:file_id>/distribution", methods=["GET"])
def distribution_file(file_id):
    from flask import current_app
    from services.exploratory import column_distribution

    file, path = get_file_path(file_id, session.get("user_id"))
    if file is None or not os.path.isfile(path):
        return jsonify({"success": False, "message": "File not found"}), 404
    try:
        position = int(request.args.get("column", ""))
        bins = int(request.args.get("bins", "10"))
        if not 2 <= bins <= 30:
            raise ValueError("Bins must be between 2 and 30")
        chart = column_distribution(read_dataset(path, file["file_type"]), position, bins)
        return jsonify(make_json_safe({"success": True, "distribution": chart}))
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    except Exception:
        current_app.logger.exception("Dataset distribution failed")
        return jsonify({"success": False, "message": "Unable to build distribution"}), 422


@files_bp.route("/<int:file_id>/scatter", methods=["GET"])
def scatter_file(file_id):
    from flask import current_app
    from services.exploratory import scatter_data

    file, path = get_file_path(file_id, session.get("user_id"))
    if file is None or not os.path.isfile(path):
        return jsonify({"success": False, "message": "File not found"}), 404
    try:
        x = int(request.args.get("x", ""))
        y = int(request.args.get("y", ""))
        return jsonify({"success": True, "scatter": scatter_data(read_dataset(path, file["file_type"]), x, y)})
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    except Exception:
        current_app.logger.exception("Scatter plot failed")
        return jsonify({"success": False, "message": "Unable to build scatter plot"}), 422


@files_bp.route("/<int:file_id>/statistics.csv", methods=["GET"])
def export_statistics(file_id):
    from io import StringIO
    import csv
    from flask import Response, current_app
    from services.exploratory import describe_dataset

    file, path = get_file_path(file_id, session.get("user_id"))
    if file is None or not os.path.isfile(path):
        return jsonify({"success": False, "message": "File not found"}), 404
    try:
        report = describe_dataset(read_dataset(path, file["file_type"]))
        output = StringIO(newline="")
        fields = ["name", "dtype", "kind", "missing", "unique", "mean", "median",
                  "variance", "standard_deviation", "minimum", "q25", "q75", "maximum"]
        writer = csv.writer(output)
        writer.writerow(fields)
        for column in report["columns"]:
            values = []
            for field in fields:
                value = make_json_safe(column.get(field))
                if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
                    value = "'" + value
                values.append(value)
            writer.writerow(values)
        return Response(output.getvalue(), mimetype="text/csv", headers={
            "Content-Disposition": 'attachment; filename="dataset-statistics.csv"',
            "X-Content-Type-Options": "nosniff"
        })
    except Exception:
        current_app.logger.exception("Statistics export failed")
        return jsonify({"success": False, "message": "Unable to export statistics"}), 422


@files_bp.route("/<int:file_id>/report.html", methods=["GET"])
def export_html_report(file_id):
    from flask import Response, current_app, render_template_string
    from services.exploratory import describe_dataset
    from services.data_profiling import profile_dataset
    from services.data_diagnostics import quality_report, correlation_report

    file, path = get_file_path(file_id, session.get("user_id"))
    if file is None or not os.path.isfile(path):
        return jsonify({"success": False, "message": "File not found"}), 404
    try:
        frame = read_dataset(path, file["file_type"])
        report = make_json_safe(describe_dataset(frame))
        quality = make_json_safe(quality_report(profile_dataset(frame)))
        schema = [{"position": position, "semantic_type": "numeric"}
                  for position in range(frame.shape[1])
                  if pd.api.types.is_numeric_dtype(frame.iloc[:, position])
                  and not pd.api.types.is_bool_dtype(frame.iloc[:, position])]
        correlations = make_json_safe(correlation_report(frame, schema))
        html = render_template_string("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Dataset report</title><style>body{font-family:system-ui,sans-serif;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#172033}table{border-collapse:collapse;width:100%}th,td{border:1px solid #b7c2d0;padding:.5rem;text-align:left}th{background:#eef2f7}th,td{overflow-wrap:anywhere}</style></head>
<body><h1>Dataset report</h1><h2>{{ name }}</h2>
<p>{{ report.rows }} rows; {{ report.columns|length }} columns; {{ report.duplicate_rows }} duplicate rows.</p>
<h2>Data quality</h2><p>Quality score: {{ quality.score if quality.score is not none else 'Not available' }} / 100.</p>
<p>This score combines completeness (50%), row uniqueness (30%) and finite-value checks (20%); it is a screening measure, not a guarantee of correctness.</p>
<ul>{% for key, value in quality.components.items() %}<li>{{ key }}: {{ value }} / 100</li>{% endfor %}</ul>
<h2>Automated observations</h2><ul>{% for finding in report.findings %}<li>{{ finding.message }}</li>{% endfor %}</ul>
<h2>Column statistics</h2>
<p>Statistics are computed from the full uploaded dataset. Standard deviation uses the sample denominator.</p>
<table><thead><tr><th>Column</th><th>Type</th><th>Missing</th><th>Distinct</th><th>Mean</th><th>Median</th><th>Standard deviation</th><th>Minimum</th><th>Maximum</th></tr></thead><tbody>
{% for col in report.columns %}<tr><td>{{ col.name }}</td><td>{{ col.dtype }}</td><td>{{ col.missing }}</td><td>{{ col.unique }}</td>{% for key in ['mean','median','standard_deviation','minimum','maximum'] %}<td>{{ col.get(key) if col.get(key) is not none else '—' }}</td>{% endfor %}</tr>{% endfor %}
</tbody></table><h2>Numeric correlations</h2><p>Up to 20 strongest Pearson correlations among the first 30 numeric columns, using at least five complete pairs. Correlation does not imply causation.</p>
<table><thead><tr><th>Column A</th><th>Column B</th><th>Correlation</th><th>Pairs</th></tr></thead><tbody>
{% for pair in correlations.pairs %}<tr><td>{{ pair.left }}</td><td>{{ pair.right }}</td><td>{{ pair.correlation }}</td><td>{{ pair.observations }}</td></tr>{% else %}<tr><td colspan="4">No eligible correlations.</td></tr>{% endfor %}</tbody></table></body></html>""", name=file["original_name"], report=report, quality=quality, correlations=correlations)
        return Response(html, mimetype="text/html", headers={
            "Content-Disposition": 'attachment; filename="dataset-report.html"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"
        })
    except Exception:
        current_app.logger.exception("HTML report failed")
        return jsonify({"success": False, "message": "Unable to generate report"}), 422

@files_bp.route("/<int:file_id>/analyze", methods=["GET"])
def analyze_file(file_id):

    user_id = get_user_id()

    if user_id is None:
        return jsonify({
            "success": False,
            "message": "Valid user ID is required"
        }), 400

    try:

        file, file_path = get_file_path(file_id, user_id)

        if file is None:
            return jsonify({
                "success": False,
                "message": "File not found"
            }), 404

        if not os.path.exists(file_path):
            return jsonify({
                "success": False,
                "message": "Uploaded file no longer exists"
            }), 404

        dataframe = read_dataset(
            file_path,
            file["file_type"]
        )

        row_count = len(dataframe)
        column_count = len(dataframe.columns)

        missing_values = {}
        total_missing = 0

        for column in dataframe.columns:

            missing_count = int(
                dataframe[column].isna().sum()
            )

            missing_values[str(column)] = missing_count

            total_missing += missing_count

        duplicate_rows = int(
            dataframe.duplicated().sum()
        )

        numeric_columns = []
        text_columns = []
        date_columns = []
        other_columns = []

        for column in dataframe.columns:

            dtype = dataframe[column].dtype

            column_name = str(column)

            if pd.api.types.is_numeric_dtype(dtype):

                numeric_columns.append(column_name)

            elif pd.api.types.is_datetime64_any_dtype(dtype):

                date_columns.append(column_name)

            elif (
                pd.api.types.is_object_dtype(dtype)
                or pd.api.types.is_string_dtype(dtype)
            ):

                text_columns.append(column_name)

            else:

                other_columns.append(column_name)

        preview_json = dataframe.head(10).to_json(
            orient="records",
            date_format="iso"
        )

        preview = json.loads(preview_json)

        columns = []

        for column in dataframe.columns:

            columns.append({

                "name": str(column),

                "type": str(dataframe[column].dtype),

                "missing": int(
                    dataframe[column].isna().sum()
                ),

                "unique": int(
                    dataframe[column].nunique(dropna=True)
                )
            })

        response = {

            "success": True,

            "file": {
                "id": file["id"],
                "name": file["original_name"],
                "type": file["file_type"]
            },

            "summary": {
                "rows": row_count,
                "columns": column_count,
                "missing_values": total_missing,
                "duplicate_rows": duplicate_rows,
                "numeric_columns": len(numeric_columns),
                "text_columns": len(text_columns),
                "date_columns": len(date_columns),
                "other_columns": len(other_columns)
            },

            "missing_values": missing_values,

            "column_types": {
                "numeric": numeric_columns,
                "text": text_columns,
                "date": date_columns,
                "other": other_columns
            },

            "columns": columns,

            "preview": preview
        }

        return jsonify(make_json_safe(response))

    except Exception:

        current_app.logger.exception("Could not analyze dataset")
        return jsonify({
            "success": False,
            "message": "Could not analyze dataset"
        }), 500


# ============================================================
# DATA QUALITY REPORT
# ============================================================

@files_bp.route("/<int:file_id>/quality", methods=["GET"])
def quality_report(file_id):

    user_id = get_user_id()

    if user_id is None:
        return jsonify({
            "success": False,
            "message": "Valid user ID is required"
        }), 400

    try:

        file, file_path = get_file_path(file_id, user_id)

        if file is None:
            return jsonify({
                "success": False,
                "message": "File not found"
            }), 404

        if not os.path.exists(file_path):
            return jsonify({
                "success": False,
                "message": "Uploaded file no longer exists"
            }), 404

        dataframe = read_dataset(
            file_path,
            file["file_type"]
        )

        quality = analyze_data_quality(dataframe)

        response = {

            "success": True,

            "file": {
                "id": file["id"],
                "name": file["original_name"]
            },

            "quality": quality
        }

        return jsonify(make_json_safe(response))

    except Exception:

        current_app.logger.exception("Could not analyze data quality")
        return jsonify({
            "success": False,
            "message": "Could not analyze data quality"
        }), 500


# ============================================================
# FIND EMPTY COLUMNS
# ============================================================

@files_bp.route("/<int:file_id>/empty-columns", methods=["GET"])
def empty_columns(file_id):

    user_id = get_user_id()

    if user_id is None:
        return jsonify({
            "success": False,
            "message": "Valid user ID is required"
        }), 400

    try:

        file, file_path = get_file_path(file_id, user_id)

        if file is None:
            return jsonify({
                "success": False,
                "message": "File not found"
            }), 404

        if not os.path.exists(file_path):
            return jsonify({
                "success": False,
                "message": "Uploaded file no longer exists"
            }), 404

        dataframe = read_dataset(
            file_path,
            file["file_type"]
        )

        empty_columns_found = find_empty_columns(dataframe)

        return jsonify(make_json_safe({

            "success": True,

            "file": {
                "id": file["id"],
                "name": file["original_name"]
            },

            "total_columns": len(dataframe.columns),

            "empty_columns_count": len(empty_columns_found),

            "empty_columns": empty_columns_found

        }))

    except Exception:

        current_app.logger.exception("Could not find empty columns")
        return jsonify({
            "success": False,
            "message": "Could not find empty columns"
        }), 500


# ============================================================
# CLEAN MISSING VALUES
# ============================================================

@files_bp.route("/<int:file_id>/clean-missing", methods=["POST"])
def clean_missing(file_id):

    user_id = request.args.get("user_id")

    if user_id is None:
        user_id = request.form.get("user_id")

    if user_id is None:

        body = request.get_json(silent=True) or {}

        user_id = body.get("user_id")

    try:
        user_id = int(user_id)

    except (TypeError, ValueError):
        return jsonify({
            "success": False,
            "message": "Valid user ID is required"
        }), 400

    data = request.get_json(silent=True) or {}

    strategy = data.get("strategy")
    custom_value = data.get("custom_value")

    if not strategy:
        return jsonify({
            "success": False,
            "message": "Cleaning strategy is required"
        }), 400

    try:

        file, file_path = get_file_path(file_id, user_id)

        if file is None:
            return jsonify({
                "success": False,
                "message": "File not found"
            }), 404

        if not os.path.exists(file_path):
            return jsonify({
                "success": False,
                "message": "Uploaded file no longer exists"
            }), 404

        dataframe = read_dataset(
            file_path,
            file["file_type"]
        )

        result = clean_missing_values(
            dataframe,
            strategy,
            custom_value
        )

        saved_file = save_cleaned_dataset(
            result["dataframe"],
            file["original_name"],
            CLEANED_FOLDER,
            suffix="missing_cleaned"
        )

        return jsonify(make_json_safe({

            "success": True,

            "message": "Missing values cleaned successfully",

            "file": {
                "id": file["id"],
                "original_name": file["original_name"]
            },

            "cleaned_file": {
                "filename": saved_file["filename"]
            },

            "summary": result["summary"]

        }))

    except Exception:

        current_app.logger.exception("Could not clean missing values")
        return jsonify({
            "success": False,
            "message": "Could not clean missing values"
        }), 500


# ============================================================
# REMOVE DUPLICATE ROWS
# ============================================================

@files_bp.route("/<int:file_id>/clean-duplicates", methods=["POST"])
def clean_duplicates(file_id):

    user_id = request.args.get("user_id")

    if user_id is None:
        user_id = request.form.get("user_id")

    if user_id is None:

        body = request.get_json(silent=True) or {}

        user_id = body.get("user_id")

    try:
        user_id = int(user_id)

    except (TypeError, ValueError):
        return jsonify({
            "success": False,
            "message": "Valid user ID is required"
        }), 400

    try:

        file, file_path = get_file_path(file_id, user_id)

        if file is None:
            return jsonify({
                "success": False,
                "message": "File not found"
            }), 404

        if not os.path.exists(file_path):
            return jsonify({
                "success": False,
                "message": "Uploaded file no longer exists"
            }), 404

        dataframe = read_dataset(
            file_path,
            file["file_type"]
        )

        result = clean_duplicate_rows(dataframe)

        saved_file = save_cleaned_dataset(
            result["dataframe"],
            file["original_name"],
            CLEANED_FOLDER,
            suffix="duplicates_cleaned"
        )

        return jsonify(make_json_safe({

            "success": True,

            "message": "Duplicate rows removed successfully",

            "file": {
                "id": file["id"],
                "original_name": file["original_name"]
            },

            "cleaned_file": {
                "filename": saved_file["filename"]
            },

            "summary": result["summary"]

        }))

    except Exception:

        current_app.logger.exception("Could not remove duplicate rows")
        return jsonify({
            "success": False,
            "message": "Could not remove duplicate rows"
        }), 500


# ============================================================
# CLEAN EMPTY COLUMNS
# ============================================================

@files_bp.route(
    "/<int:file_id>/clean-empty-columns",
    methods=["POST"]
)
def clean_empty_columns_route(file_id):

    user_id = request.args.get("user_id")

    if user_id is None:
        user_id = request.form.get("user_id")

    if user_id is None:

        body = request.get_json(silent=True) or {}

        user_id = body.get("user_id")

    try:
        user_id = int(user_id)

    except (TypeError, ValueError):
        return jsonify({
            "success": False,
            "message": "Valid user ID is required"
        }), 400

    try:

        file, file_path = get_file_path(file_id, user_id)

        if file is None:
            return jsonify({
                "success": False,
                "message": "File not found"
            }), 404

        if not os.path.exists(file_path):
            return jsonify({
                "success": False,
                "message": "Uploaded file no longer exists"
            }), 404

        dataframe = read_dataset(
            file_path,
            file["file_type"]
        )

        result = clean_empty_columns(dataframe)

        saved_file = save_cleaned_dataset(
            result["dataframe"],
            file["original_name"],
            CLEANED_FOLDER,
            suffix="empty_columns_cleaned"
        )

        return jsonify(make_json_safe({

            "success": True,

            "message": "Empty columns cleaned successfully",

            "file": {
                "id": file["id"],
                "original_name": file["original_name"]
            },

            "cleaned_file": {
                "filename": saved_file["filename"]
            },

            "summary": result["summary"]

        }))

    except Exception:

        current_app.logger.exception("Could not clean empty columns")
        return jsonify({
            "success": False,
            "message": "Could not clean empty columns"
        }), 500


# ============================================================
# LOCAL AI-POWERED DATASET ANALYSIS
# QWEN 3.5 + OPENVINO
# ============================================================

@files_bp.route(
    "/<int:file_id>/ai-analysis",
    methods=["GET"]
)
def ai_analyze_file(file_id):

    from flask import session, current_app

    from services.local_ai import (
        analyze_dataset_locally,
        build_statistical_report
    )

    # Authenticate the user using the Flask session.

    user_id = session.get("user_id")

    if (
        not isinstance(user_id, int)
        or isinstance(user_id, bool)
        or user_id <= 0
    ):

        return jsonify({
            "success": False,
            "message": "Please log in first"
        }), 401

    requested_user_id = request.args.get("user_id")

    if (
        requested_user_id is not None
        and requested_user_id != str(user_id)
    ):

        return jsonify({
            "success": False,
            "message": "Access denied"
        }), 403

    try:

        # Verify dataset ownership.

        file, file_path = get_file_path(
            file_id,
            user_id
        )

        if file is None or not os.path.isfile(file_path):

            return jsonify({
                "success": False,
                "message": "File not found"
            }), 404

        dataframe = read_dataset(
            file_path,
            file["file_type"]
        )

        if dataframe.empty or len(dataframe.columns) == 0:

            return jsonify({
                "success": False,
                "message": "The dataset is empty"
            }), 400

        rows, columns = dataframe.shape

        names = []
        seen = set()

        missing_values = {}
        missing_percentages = {}
        data_types = {}

        # Collect dataset statistics.

        for position, label in enumerate(dataframe.columns):

            name = str(label)

            while name in seen:
                name += " [duplicate]"

            seen.add(name)
            names.append(name)

            series = dataframe.iloc[:, position]

            count = int(series.isna().sum())

            missing_values[name] = count

            missing_percentages[name] = round(
                100 * count / rows,
                2
            )

            data_types[name] = str(series.dtype)

        summary = {

            "rows": int(rows),

            "columns": int(columns),

            "column_names": names,

            "data_types": data_types,

            "missing_values": missing_values,

            "missing_percentages": missing_percentages,

            "duplicate_rows": int(
                dataframe.duplicated().sum()
            )
        }

        # Local Qwen inference.

        try:

            analysis_text = analyze_dataset_locally(summary)

            if (
                not isinstance(analysis_text, str)
                or not analysis_text.strip()
            ):

                raise RuntimeError(
                    "Local AI returned no analysis"
                )

            analysis_source = "local_ai"

            message = "Local AI analysis completed successfully"

        # Statistical fallback if local inference fails.

        except Exception:

            current_app.logger.exception(
                "Local AI unavailable; using statistical fallback"
            )

            analysis_text = build_statistical_report(
                summary,
                fallback=True
            )

            analysis_source = "statistical_fallback"

            message = "Statistical analysis completed; local AI unavailable"

        # Return the result to the dashboard.

        return jsonify(make_json_safe({

            "success": True,

            "message": message,

            "file": {
                "id": file["id"],
                "name": file["original_name"]
            },

            "dataset_summary": {

                "rows": int(rows),

                "columns": int(columns),

                "duplicate_rows": summary["duplicate_rows"],

                "missing_values": missing_values,

                "missing_percentages": missing_percentages
            },

            "ai_analysis": analysis_text,

            "analysis_source": analysis_source

        })), 200

    except Exception:

        current_app.logger.exception(
            "Dataset analysis failed"
        )

        return jsonify({
            "success": False,
            "message": (
                "Unable to analyze the dataset. "
                "Check the backend terminal."
            )
        }), 500
