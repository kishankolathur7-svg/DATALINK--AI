import io

import numpy as np
import pandas as pd
import pytest

from app import create_app
from routes import files as file_routes
from services.automl import run_experiment, predict_dataset, explain_prediction, sample_in_row_order
from sklearn.model_selection import train_test_split


def test_regression_uses_disjoint_splits_and_real_metrics():
    frame = pd.DataFrame({"x": np.arange(100), "category": ["a", "b"] * 50,
                          "target": np.arange(100) * 3.0 + 2})
    result = run_experiment(frame, 2, "regression")
    assert sum(result["split"].values()) == 100
    assert len(result["leaderboard"]) == 5
    assert result["test_metrics"]["mae"] < 2
    assert result["evaluation"]["p95_absolute_error"] >= 0
    assert result["feature_importance"][0]["column"] == "x"
    alternative = run_experiment(frame, 2, "regression", selection_metric="negative_rmse")
    assert alternative["selection_metric"] == alternative["importance_metric"] == "negative_rmse"


def test_saved_model_predicts_and_validates_columns():
    frame = pd.DataFrame({"x": np.arange(100), "target": np.arange(100) * -2.0})
    _, model = run_experiment(frame, 1, "regression", return_estimator=True)
    assert len(predict_dataset(pd.DataFrame({"x": [2, 5]}), model)) == 2
    explanation = explain_prediction(pd.DataFrame({"x": [2, 5]}), model, 1)
    assert explanation["output"]["kind"] == "prediction"
    assert explanation["effects"][0]["column"] == "x"
    with pytest.raises(ValueError, match="outside"):
        explain_prediction(pd.DataFrame({"x": [2]}), model, 2)
    with pytest.raises(ValueError, match="Missing required columns"):
        predict_dataset(pd.DataFrame({"wrong": [1]}), model)
    with pytest.raises(ValueError, match="numeric values"):
        predict_dataset(pd.DataFrame({"x": ["not a number"]}), model)
    model["features"][0].pop("reference")
    with pytest.raises(ValueError, match="predates"):
        explain_prediction(pd.DataFrame({"x": [2]}), model, 1)


def test_classification_and_invalid_inputs():
    frame = pd.DataFrame({"x": list(range(80)), "label": ["yes" if x >= 40 else "no" for x in range(80)]})
    result = run_experiment(frame, 1, "classification")
    assert result["test_metrics"]["accuracy"] >= .8
    assert result["test_metrics"]["roc_auc"] >= .8
    assert result["evaluation"]["roc"]["points"][0] == [0.0, 0.0]
    assert result["evaluation"]["roc"]["points"][-1] == [1.0, 1.0]
    assert sum(sum(row) for row in result["evaluation"]["confusion_matrix"]) == result["split"]["test"]
    assert run_experiment(frame, 1, "classification", selection_metric="f1_weighted")["selection_metric"] == "f1_weighted"
    with pytest.raises(ValueError, match="selection metric"):
        run_experiment(frame, 1, "classification", selection_metric="negative_mae")
    with pytest.raises(ValueError):
        run_experiment(frame, 5, "classification")
    with pytest.raises(ValueError):
        run_experiment(frame.iloc[:10], 1, "classification")


def test_feature_eligibility_does_not_use_held_out_rows():
    indices = np.arange(100)
    dev, test = train_test_split(indices, test_size=.2, random_state=42)
    train, validation = train_test_split(dev, test_size=.25, random_state=42)
    feature = np.full(100, np.nan)
    feature[np.concatenate([test, validation])] = 1
    frame = pd.DataFrame({"valid": indices, "held_out_only": feature, "target": indices * 2})
    result = run_experiment(frame, 2, "regression")
    assert "held_out_only" in result["excluded_columns"]


def test_duplicate_feature_vectors_are_grouped_across_splits():
    values = np.repeat(np.arange(100), 3)
    frame = pd.DataFrame({"x": values, "label": np.where(values >= 50, "high", "low")})
    result = run_experiment(frame, 1, "classification")
    assert result["split_method"] == "grouped_feature_vectors"
    assert result["duplicate_feature_rows"] == 200
    assert all(size % 3 == 0 for size in result["split"].values())
    too_few = pd.DataFrame({"x": [1, 2] * 20, "label": ["a", "b"] * 20})
    with pytest.raises(ValueError, match="grouped"):
        run_experiment(too_few, 1, "classification")


def test_entity_grouping_keeps_entities_together_and_excludes_identifier():
    ids = np.repeat(np.arange(100), 2)
    frame = pd.DataFrame({"entity": ids, "x": ids, "label": np.where(ids >= 50, "high", "low")})
    result, model = run_experiment(frame, 2, "classification", group_position=0, return_estimator=True)
    assert result["split_method"] == "grouped_entity"
    assert result["group_column"] == "entity"
    assert all(size % 2 == 0 for size in result["split"].values())
    assert [item["name"] for item in model["features"]] == ["x"]
    assert len(predict_dataset(pd.DataFrame({"x": [1, 80]}), model)) == 2
    with pytest.raises(ValueError, match="different from the target"):
        run_experiment(frame, 2, "classification", group_position=2)
    with pytest.raises(ValueError, match="cannot be combined"):
        run_experiment(frame, 2, "classification", group_position=0, split_strategy="chronological")
    frame.loc[0, "entity"] = np.nan
    with pytest.raises(ValueError, match="cannot be missing"):
        run_experiment(frame, 2, "classification", group_position=0)


def test_chronological_split_uses_existing_row_order(monkeypatch):
    import services.automl as automl
    def reject_random(*args, **kwargs):
        raise AssertionError("Chronological evaluation must not use random splitting")
    monkeypatch.setattr(automl, "train_test_split", reject_random)
    values = np.arange(100)
    frame = pd.DataFrame({"x": values, "label": np.where(values % 2, "a", "b")})
    result = run_experiment(frame, 1, "classification", split_strategy="chronological")
    assert result["split_method"] == "chronological"
    assert result["split"] == {"train": 60, "validation": 20, "test": 20}
    frame["label"] = np.where(values < 60, "a", "b")
    with pytest.raises(ValueError, match="time-ordered"):
        run_experiment(frame, 1, "classification", split_strategy="chronological")


def test_sampling_keeps_original_row_order_even_with_reversed_index():
    source = pd.DataFrame({"sequence": range(5100)}, index=range(5099, -1, -1))
    sampled = sample_in_row_order(source)
    assert len(sampled) == 5000
    assert sampled["sequence"].is_monotonic_increasing
    assert sampled.index.is_monotonic_decreasing


def test_experiment_api_ownership_and_history(tmp_path, monkeypatch):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setattr(file_routes, "UPLOAD_FOLDER", str(upload_dir))
    app = create_app({"TESTING": True, "DATABASE_PATH": str(tmp_path / "test.db"), "MODEL_FOLDER": str(tmp_path / "models"), "SESSION_COOKIE_SECURE": False})
    client = app.test_client()
    def register(email):
        client.post("/api/auth/register", json={"name": "Test", "email": email, "password": "TestPassword123"})
        return client.post("/api/auth/login", json={"email": email, "password": "TestPassword123"}).json["user"]["id"]
    owner = register("model-owner@example.com")
    csv = "x,label\n" + "".join(f"{i},{'yes' if i >= 40 else 'no'}\n" for i in range(80))
    response = client.post("/api/files/upload", data={"user_id": str(owner), "file": (io.BytesIO(csv.encode()), "data.csv")})
    file_id = response.json["file"]["id"]
    response = client.post(f"/api/files/{file_id}/experiments", json={"target": 1, "task": "classification"})
    assert response.status_code == 201
    experiment_id = response.json["id"]
    assert len(response.json["result"]["dataset_sha256"]) == 64
    assert response.json["result"]["model_saved"] is True
    prediction = client.get(f"/api/files/{file_id}/experiments/{experiment_id}/predict?dataset={file_id}")
    assert prediction.status_code == 200
    assert prediction.data.startswith(b"row_number,prediction\r\n")
    assert len(prediction.data.splitlines()) == 81
    explanation = client.get(f"/api/files/{file_id}/experiments/{experiment_id}/explain?dataset={file_id}&row=1")
    assert explanation.status_code == 200
    assert explanation.json["explanation"]["output"]["kind"] == "class_probability"
    assert explanation.json["explanation"]["effects"][0]["column"] == "x"
    assert client.get(f"/api/files/{file_id}/experiments/{experiment_id}/explain?dataset={file_id}&row=0").status_code == 400
    file_routes.EXPERIMENT_LOCK.acquire()
    try:
        assert client.post(f"/api/files/{file_id}/experiments", json={"target": 1, "task": "classification"}).status_code == 429
    finally:
        file_routes.EXPERIMENT_LOCK.release()
    with app.app_context():
        lease = file_routes.acquire_training_lease()
        assert lease is not None
        assert file_routes.acquire_training_lease() is None
    try:
        assert client.post(f"/api/files/{file_id}/experiments", json={"target": 1, "task": "classification"}).status_code == 429
    finally:
        with app.app_context():
            file_routes.release_training_lease(lease)
    with app.app_context():
        stale = file_routes.acquire_training_lease()
        from database import get_db_connection
        db = get_db_connection()
        db.execute("UPDATE training_leases SET expires_at = 0 WHERE owner_token = ?", (stale,))
        db.commit()
        db.close()
        replacement = file_routes.acquire_training_lease()
        assert replacement and replacement != stale
        file_routes.release_training_lease(stale)
        assert file_routes.acquire_training_lease() is None
        file_routes.release_training_lease(replacement)
    report = client.get(f"/api/files/{file_id}/experiments/{experiment_id}/report.html")
    assert report.status_code == 200
    assert b"Held-out test metrics" in report.data
    assert len(client.get(f"/api/files/{file_id}/experiments").json["experiments"]) == 1
    grouped_csv = "entity,x,label\n" + "".join(
        f"{i // 2},{i // 2},{'high' if i // 2 >= 50 else 'low'}\n" for i in range(200))
    grouped_upload = client.post("/api/files/upload", data={"user_id": str(owner),
        "file": (io.BytesIO(grouped_csv.encode()), "grouped.csv")})
    grouped_id = grouped_upload.json["file"]["id"]
    grouped = client.post(f"/api/files/{grouped_id}/experiments", json={"target": 2, "task": "classification", "group_position": 0})
    assert grouped.status_code == 201
    assert grouped.json["result"]["group_column"] == "entity"
    assert grouped.json["result"]["split_method"] == "grouped_entity"
    grouped_report = client.get(f"/api/files/{grouped_id}/experiments/{grouped.json['id']}/report.html")
    assert b"grouped by entity" in grouped_report.data
    from database import get_db_connection
    with app.app_context():
        connection = get_db_connection()
        model_name = connection.execute("SELECT model_name FROM experiments WHERE id = ?", (experiment_id,)).fetchone()["model_name"]
        connection.close()
    (tmp_path / "models" / model_name).write_bytes(b"tampered model")
    assert client.get(f"/api/files/{file_id}/experiments/{experiment_id}/predict?dataset={file_id}").status_code == 409
    assert client.get(f"/api/files/{file_id}/experiments/{experiment_id}/explain?dataset={file_id}&row=1").status_code == 409
    client.post("/api/auth/logout")
    other = register("model-other@example.com")
    other_upload = client.post("/api/files/upload", data={"user_id": str(other), "file": (io.BytesIO(b"x\n1\n"), "other.csv")})
    other_file = other_upload.json["file"]["id"]
    assert client.get(f"/api/files/{file_id}/experiments").status_code == 404
    assert client.get(f"/api/files/{file_id}/experiments/{experiment_id}/report.html").status_code == 404
    assert client.get(f"/api/files/{file_id}/experiments/{experiment_id}/predict?dataset={file_id}").status_code == 404
    assert client.get(f"/api/files/{file_id}/experiments/{experiment_id}/explain?dataset={file_id}&row=1").status_code == 404
    assert client.post(f"/api/files/{file_id}/experiments", json={"target": 1, "task": "classification"}).status_code == 404
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "model-owner@example.com", "password": "TestPassword123"})
    assert client.get(f"/api/files/{file_id}/experiments/{experiment_id}/explain?dataset={other_file}&row=1").status_code == 404
