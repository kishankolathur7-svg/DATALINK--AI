import io

from app import create_app
from routes import files as file_routes


def test_complete_owned_dataset_workflow(tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    monkeypatch.setattr(file_routes, "UPLOAD_FOLDER", str(uploads))
    app = create_app({"TESTING": True, "DATABASE_PATH": str(tmp_path / "app.db"),
                      "MODEL_FOLDER": str(tmp_path / "models"), "SESSION_COOKIE_SECURE": False})
    client = app.test_client()
    assert client.post("/api/auth/register", json={"name": "Workflow user", "email": "workflow@example.com",
                                                  "password": "TestPassword123"}).status_code == 201
    login = client.post("/api/auth/login", json={"email": "workflow@example.com", "password": "TestPassword123"})
    user_id = login.json["user"]["id"]
    original = ("value,label\n" + "".join(f"{'' if i == 3 else i},{'high' if i >= 40 else 'low'}\n" for i in range(80))).encode()
    upload = client.post("/api/files/upload", data={"user_id": str(user_id), "file": (io.BytesIO(original), "workflow.csv")})
    assert upload.status_code == 201
    root = upload.json["file"]["id"]
    structured = client.post(f"/api/files/{root}/structure", json={"operation": "rename", "position": 0, "name": "number"})
    assert structured.status_code == 201
    structured_id = structured.json["file"]["id"]
    feature = client.post(f"/api/files/{structured_id}/features", json={"operation": "log1p", "first": 0, "name": "log_number"})
    assert feature.status_code == 201
    feature_id = feature.json["file"]["id"]
    cleaned = client.post(f"/api/files/{feature_id}/clean-version", json={"operation": "trim_whitespace"})
    assert cleaned.status_code == 201
    cleaned_id = cleaned.json["file"]["id"]
    preview = client.post(f"/api/files/{cleaned_id}/repair/preview", json={"method": "median", "excluded_positions": [1]})
    assert preview.status_code == 200
    assert preview.json["summary"]["repaired_values"] == 2
    repair = client.post(f"/api/files/{cleaned_id}/repair/save", json={"preview_token": preview.json["preview_token"]})
    assert repair.status_code == 201
    final_id = repair.json["file"]["id"]
    versions = client.get(f"/api/files/{final_id}/versions").json["versions"]
    assert [entry["id"] for entry in versions] == [root, structured_id, feature_id, cleaned_id, final_id]
    assert client.get(f"/api/files/{root}/download").data == original
    assert client.get(f"/api/files/{final_id}/explore").status_code == 200
    assert client.get(f"/api/files/{final_id}/report.html").status_code == 200
    experiment = client.post(f"/api/files/{final_id}/experiments", json={"target": 1, "task": "classification"})
    assert experiment.status_code == 201
    experiment_id = experiment.json["id"]
    base = f"/api/files/{final_id}/experiments/{experiment_id}"
    assert client.get(f"{base}/predict?dataset={final_id}").status_code == 200
    assert client.get(f"{base}/explain?dataset={final_id}&row=1").status_code == 200
    assert client.get(f"{base}/report.html").status_code == 200
    assert client.post(f"/api/files/{final_id}/archive").status_code == 200
    assert client.get(f"{base}/predict?dataset={final_id}").status_code == 404
    assert client.post(f"/api/files/{final_id}/restore").status_code == 200
    assert client.get(f"{base}/predict?dataset={final_id}").status_code == 200
    client.post("/api/auth/logout")
    assert client.get(f"{base}/predict?dataset={final_id}").status_code == 401
