import io

import pandas as pd
import pytest

from app import create_app
from routes import files as file_routes

from services.data_cleaning import (
    clean_missing_values,
    clean_duplicate_rows,
    clean_empty_columns,
    save_cleaned_dataset
)


@pytest.fixture
def client(tmp_path, monkeypatch):

    uploads = tmp_path / "uploads"
    cleaned = tmp_path / "cleaned"

    uploads.mkdir()
    cleaned.mkdir()

    monkeypatch.setattr(
        file_routes,
        "UPLOAD_FOLDER",
        str(uploads)
    )

    monkeypatch.setattr(
        file_routes,
        "CLEANED_FOLDER",
        str(cleaned)
    )

    application = create_app({
        "TESTING": True,
        "DATABASE_PATH": str(tmp_path / "test.db"),
        "SESSION_COOKIE_SECURE": False
    })

    return application.test_client()


def register_and_login(client, email):

    registration = client.post(
        "/api/auth/register",
        json={
            "name": "Test User",
            "email": email,
            "password": "TestPassword123"
        }
    )

    assert registration.status_code == 201

    response = client.post(
        "/api/auth/login",
        json={
            "email": email,
            "password": "TestPassword123"
        }
    )

    assert response.status_code == 200

    return response.json["user"]["id"]


def upload_dataset(client, user_id):

    csv_data = (
        "name,marks,empty\n"
        "Alice,80,\n"
        "Alice,80,\n"
        "Bob,,\n"
        "David,60,\n"
    )

    response = client.post(
        "/api/files/upload",
        data={
            "user_id": str(user_id),
            "file": (
                io.BytesIO(csv_data.encode()),
                "students.csv"
            )
        },
        content_type="multipart/form-data"
    )

    assert response.status_code == 201

    return response.json["file"]["id"]


# UNIT TESTS

def test_reviewed_repair_can_be_saved_as_owned_version(client):
    owner = register_and_login(client, "repair-version@example.com")
    file_id = upload_dataset(client, owner)
    original = client.get(f"/api/files/{file_id}/download").data
    preview = client.post(f"/api/files/{file_id}/repair/preview", json={"method": "median", "excluded_positions": []})
    assert preview.status_code == 200
    token = preview.json["preview_token"]
    assert client.post(f"/api/files/{file_id}/repair/save", json={"preview_token": "bad"}).status_code == 400
    saved = client.post(f"/api/files/{file_id}/repair/save", json={"preview_token": token})
    assert saved.status_code == 201
    child = saved.json["file"]["id"]
    assert saved.json["transformation"]["summary"]["repaired_values"] == 1
    assert client.get(f"/api/files/{file_id}/download").data == original
    repaired = pd.read_csv(io.BytesIO(client.get(f"/api/files/{child}/download").data))
    assert repaired["marks"].isna().sum() == 0
    lineage = client.get(f"/api/files/{child}/lineage").json["parent"]
    assert lineage["id"] == file_id
    assert lineage["operation"]["operation"] == "repair_median"
    with client.application.app_context():
        _, original_path = file_routes.get_file_path(file_id, owner)
    with open(original_path, "ab") as source:
        source.write(b"\n")
    assert client.post(f"/api/files/{file_id}/repair/save", json={"preview_token": token}).status_code == 409
    client.post("/api/auth/logout")
    register_and_login(client, "repair-version-other@example.com")
    assert client.post(f"/api/files/{file_id}/repair/save", json={"preview_token": token}).status_code == 403
    assert client.get(f"/api/files/{child}/download").status_code == 404


def test_automatic_drift_monitor_records_alerts_and_is_owner_scoped(client):
    owner = register_and_login(client, "monitor@example.com")
    def upload_values(offset):
        contents = "name,marks\n" + "".join(f"{'Alice' if i % 2 else 'Bob'},{i + offset}\n" for i in range(40))
        response = client.post("/api/files/upload", data={"user_id": str(owner),
            "file": (io.BytesIO(contents.encode()), "values.csv")})
        assert response.status_code == 201
        return response.json["file"]["id"]
    baseline = upload_values(0)
    assert client.put("/api/files/drift-monitor", json={"enabled": True, "baseline_id": baseline, "threshold": .2}).status_code == 200
    matching = upload_values(0)
    events = client.get("/api/files/drift-monitor").json["events"]
    assert events[0]["current_id"] == matching
    assert events[0]["status"] == "ok"
    upload_values(1000)
    events = client.get("/api/files/drift-monitor").json["events"]
    assert events[0]["status"] == "alert"
    assert any(item["column"] == "marks" for item in events[0]["summary"]["flagged_columns"])
    client.post(f"/api/files/{baseline}/archive")
    upload_values(0)
    assert client.get("/api/files/drift-monitor").json["events"][0]["status"] == "skipped"
    assert client.put("/api/files/drift-monitor", json={"enabled": False}).status_code == 200
    count = len(client.get("/api/files/drift-monitor").json["events"])
    upload_values(0)
    assert len(client.get("/api/files/drift-monitor").json["events"]) == count
    client.post("/api/auth/logout")
    register_and_login(client, "monitor-other@example.com")
    assert client.get("/api/files/drift-monitor").json["events"] == []
    assert client.put("/api/files/drift-monitor", json={"enabled": True, "baseline_id": matching, "threshold": .2}).status_code == 404


def test_drift_monitor_reports_inconclusive_schema_changes_and_errors(client):
    owner = register_and_login(client, "monitor-edge@example.com")
    baseline_csv = ("x\n" + "".join(f"{i}\n" for i in range(20))).encode()
    baseline = client.post("/api/files/upload", data={"user_id": str(owner), "file": (io.BytesIO(baseline_csv), "base.csv")}).json["file"]["id"]
    assert client.put("/api/files/drift-monitor", json={"enabled": True, "baseline_id": baseline, "threshold": .5}).status_code == 200
    client.post("/api/files/upload", data={"user_id": str(owner), "file": (io.BytesIO(b"x\n1\n2\n"), "tiny.csv")})
    event = client.get("/api/files/drift-monitor").json["events"][0]
    assert event["status"] == "inconclusive"
    assert event["summary"]["insufficient_columns"] == ["x"]
    changed = ("x,extra\n" + "".join(f"{i},a\n" for i in range(20))).encode()
    client.post("/api/files/upload", data={"user_id": str(owner), "file": (io.BytesIO(changed), "new.csv")})
    event = client.get("/api/files/drift-monitor").json["events"][0]
    assert event["status"] == "alert"
    assert event["summary"]["current_only"] == ["extra"]
    response = client.post("/api/files/upload", data={"user_id": str(owner), "file": (io.BytesIO(b"not an excel file"), "invalid.xlsx")})
    assert response.status_code == 201
    assert client.get("/api/files/drift-monitor").json["events"][0]["status"] == "error"
    assert client.put("/api/files/drift-monitor", json={"enabled": True, "baseline_id": baseline, "threshold": True}).status_code == 400


def test_extended_cleaning_creates_versions_and_records_changes(client):
    owner = register_and_login(client, "extended-clean@example.com")
    csv = b"value,label\n1, a \n2,b \n3,c\n4,d\n100,e\n"
    uploaded = client.post("/api/files/upload", data={"user_id": str(owner), "file": (io.BytesIO(csv), "dirty.csv")})
    file_id = uploaded.json["file"]["id"]
    clipped = client.post(f"/api/files/{file_id}/clean-version", json={"operation": "clip_iqr"})
    assert clipped.status_code == 201
    assert clipped.json["transformation"]["summary"]["changed_cells"] == 1
    values = pd.read_csv(io.BytesIO(client.get(f"/api/files/{clipped.json['file']['id']}/download").data))["value"]
    assert values.max() == 7
    trimmed = client.post(f"/api/files/{file_id}/clean-version", json={"operation": "trim_whitespace"})
    assert trimmed.status_code == 201
    assert trimmed.json["transformation"]["summary"]["changed_cells"] == 2
    result = pd.read_csv(io.BytesIO(client.get(f"/api/files/{trimmed.json['file']['id']}/download").data))
    assert result["label"].iloc[0] == "a"
    assert client.get(f"/api/files/{file_id}/download").data == csv


def test_distribution_boxplot_uses_iqr_whiskers(client):
    owner = register_and_login(client, "boxplot@example.com")
    response = client.post("/api/files/upload", data={
        "user_id": str(owner), "file": (io.BytesIO(b"x\n1\n2\n3\n4\n100\n"), "box.csv")
    })
    file_id = response.json["file"]["id"]
    box = client.get(f"/api/files/{file_id}/distribution?column=0").json["distribution"]["box"]
    assert box == {"q1": 2.0, "median": 3.0, "q3": 4.0, "lower_whisker": 1.0,
                   "upper_whisker": 4.0, "outlier_count": 1, "observations": 5}


def test_failed_upload_removes_only_new_file_and_hides_internal_errors(client, tmp_path, monkeypatch):
    owner = register_and_login(client, "upload-failure@example.com")
    existing = tmp_path / "uploads" / "existing.csv"
    existing.write_bytes(b"private data")
    def fail_connection():
        raise RuntimeError("sensitive internal failure")
    monkeypatch.setattr(file_routes, "get_db_connection", fail_connection)
    response = client.post("/api/files/upload", data={"user_id": str(owner), "file": (io.BytesIO(b"a\n1\n"), "data.csv")})
    assert response.status_code == 500
    assert b"sensitive internal failure" not in response.data
    assert list((tmp_path / "uploads").iterdir()) == [existing]
    assert existing.read_bytes() == b"private data"
    listing = client.get(f"/api/files/list?user_id={owner}")
    assert listing.status_code == 500
    assert b"sensitive internal failure" not in listing.data


def test_upload_checks_actual_file_size(client, tmp_path, monkeypatch):
    owner = register_and_login(client, "upload-size@example.com")
    monkeypatch.setattr(file_routes, "MAX_FILE_SIZE", 5)
    ok = client.post("/api/files/upload", data={"user_id": str(owner), "file": (io.BytesIO(b"a\n1\n"), "data.csv")})
    assert ok.status_code == 201
    too_large = client.post("/api/files/upload", data={"user_id": str(owner), "file": (io.BytesIO(b"a\n1234\n"), "large.csv")})
    assert too_large.status_code == 400
    assert len(list((tmp_path / "uploads").iterdir())) == 1


def test_structure_creates_owned_versions_without_changing_original(client):
    owner = register_and_login(client, "structure@example.com")
    original = b"value,label\n12,a\nbad,b\n"
    uploaded = client.post("/api/files/upload", data={"user_id": str(owner), "file": (io.BytesIO(original), "input.csv")})
    file_id = uploaded.json["file"]["id"]
    converted = client.post(f"/api/files/{file_id}/structure", json={"operation": "to_numeric", "position": 0})
    assert converted.status_code == 201
    assert converted.json["transformation"]["newly_missing"] == 1
    child = converted.json["file"]["id"]
    result = pd.read_csv(io.BytesIO(client.get(f"/api/files/{child}/download").data))
    assert result["value"].iloc[0] == 12
    assert pd.isna(result["value"].iloc[1])
    assert client.get(f"/api/files/{file_id}/download").data == original
    assert client.get(f"/api/files/{child}/lineage").json["parent"]["operation"]["operation"] == "structure_to_numeric"
    assert client.post(f"/api/files/{file_id}/structure", json={"operation": "rename", "position": 0, "name": "label"}).status_code == 400
    renamed = client.post(f"/api/files/{file_id}/structure", json={"operation": "rename", "position": 0, "name": "amount"})
    assert renamed.status_code == 201
    assert b"amount,label" in client.get(f"/api/files/{renamed.json['file']['id']}/download").data
    dropped = client.post(f"/api/files/{file_id}/structure", json={"operation": "drop", "position": 1})
    assert dropped.status_code == 201
    assert list(pd.read_csv(io.BytesIO(client.get(f"/api/files/{dropped.json['file']['id']}/download").data)).columns) == ["value"]
    assert client.post(f"/api/files/{file_id}/structure", json={"operation": "reorder", "position": 0, "name": 0}).status_code == 400
    assert client.post(f"/api/files/{file_id}/structure", json={"operation": "reorder", "position": 0, "name": "1"}).status_code == 400
    reordered = client.post(f"/api/files/{file_id}/structure", json={"operation": "reorder", "position": 0, "name": 1})
    assert reordered.status_code == 201
    assert reordered.json["transformation"]["destination"] == 1
    reordered_id = reordered.json["file"]["id"]
    assert list(pd.read_csv(io.BytesIO(client.get(f"/api/files/{reordered_id}/download").data)).columns) == ["label", "value"]
    assert client.get(f"/api/files/{reordered_id}/lineage").json["parent"]["operation"]["operation"] == "structure_reorder"
    assert client.get(f"/api/files/{file_id}/download").data == original
    client.post("/api/auth/logout")
    register_and_login(client, "structure-other@example.com")
    assert client.post(f"/api/files/{file_id}/structure", json={"operation": "drop", "position": 0}).status_code == 404
    assert client.post(f"/api/files/{file_id}/structure", json={"operation": "reorder", "position": 0, "name": 1}).status_code == 404


def test_scatter_returns_numeric_pairs_and_checks_ownership(client):
    owner = register_and_login(client, "scatter@example.com")
    csv = b"x,y,label\n1,2,a\n3,,b\n4,8,c\n"
    uploaded = client.post("/api/files/upload", data={"user_id": str(owner), "file": (io.BytesIO(csv), "points.csv")})
    file_id = uploaded.json["file"]["id"]
    response = client.get(f"/api/files/{file_id}/scatter?x=0&y=1")
    assert response.status_code == 200
    assert response.json["scatter"]["points"] == [[1.0, 2.0], [4.0, 8.0]]
    assert client.get(f"/api/files/{file_id}/scatter?x=0&y=2").status_code == 400
    assert client.get(f"/api/files/{file_id}/scatter?x=0&y=9").status_code == 400
    client.post("/api/auth/logout")
    register_and_login(client, "scatter-other@example.com")
    assert client.get(f"/api/files/{file_id}/scatter?x=0&y=1").status_code == 404


def test_local_ai_analysis_labels_fallback_and_enforces_ownership(client, monkeypatch):
    import services.local_ai as local_ai
    owner = register_and_login(client, "local-ai@example.com")
    file_id = upload_dataset(client, owner)
    monkeypatch.setattr(local_ai, "analyze_dataset_locally", lambda summary: "Local test advice")
    response = client.get(f"/api/files/{file_id}/ai-analysis")
    assert response.status_code == 200
    assert response.json["analysis_source"] == "local_ai"
    def unavailable(summary):
        raise RuntimeError("model unavailable")
    monkeypatch.setattr(local_ai, "analyze_dataset_locally", unavailable)
    response = client.get(f"/api/files/{file_id}/ai-analysis")
    assert response.status_code == 200
    assert response.json["analysis_source"] == "statistical_fallback"
    client.post("/api/auth/logout")
    register_and_login(client, "local-ai-other@example.com")
    assert client.get(f"/api/files/{file_id}/ai-analysis").status_code == 404


def test_workspace_overview_counts_only_current_users_active_data(client):
    owner = register_and_login(client, "overview@example.com")
    file_id = upload_dataset(client, owner)
    response = client.get("/api/files/overview")
    assert response.json["datasets"] == 1
    assert response.json["storage_bytes"] > 0
    assert response.json["experiments"] == 0
    client.post("/api/auth/logout")
    register_and_login(client, "overview-other@example.com")
    assert client.get("/api/files/overview").json["datasets"] == 0
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "overview@example.com", "password": "TestPassword123"})
    assert client.post(f"/api/files/{file_id}/archive").status_code == 200
    assert client.get("/api/files/overview").json["datasets"] == 0


def test_clean_version_records_history_and_preserves_original(client):
    owner = register_and_login(client, "clean-version@example.com")
    file_id = upload_dataset(client, owner)
    original = client.get(f"/api/files/{file_id}/download").data
    response = client.post(f"/api/files/{file_id}/clean-version", json={"operation": "duplicates"})
    assert response.status_code == 201
    assert response.json["transformation"]["summary"]["duplicates_removed"] == 1
    child = response.json["file"]["id"]
    assert client.get(f"/api/files/{file_id}/download").data == original
    assert client.get(f"/api/files/{child}/lineage").json["parent"]["operation"]["operation"] == "clean_duplicates"
    assert len(pd.read_csv(io.BytesIO(client.get(f"/api/files/{child}/download").data))) == 3
    assert client.post(f"/api/files/{file_id}/clean-version", json={"operation": "bad"}).status_code == 400
    client.post("/api/auth/logout")
    register_and_login(client, "clean-version-other@example.com")
    assert client.post(f"/api/files/{file_id}/clean-version", json={"operation": "duplicates"}).status_code == 404


def test_explicit_missing_token_creates_owned_version(client):
    owner = register_and_login(client, "missing-token@example.com")
    original = b"name,score\nunknown,1\nknown,2\nunknown,3\n"
    file_id = client.post("/api/files/upload", data={"user_id": str(owner),
        "file": (io.BytesIO(original), "tokens.csv")}).json["file"]["id"]
    url = f"/api/files/{file_id}/clean-version"
    assert client.post(url, json={"operation": "replace_missing_token", "position": 0, "token": ""}).status_code == 400
    assert client.post(url, json={"operation": "replace_missing_token", "position": 1, "token": "1"}).status_code == 400
    response = client.post(url, json={"operation": "replace_missing_token", "position": 0, "token": "unknown"})
    assert response.status_code == 201
    assert response.json["transformation"]["summary"]["changed_cells"] == 2
    child = response.json["file"]["id"]
    assert pd.read_csv(io.BytesIO(client.get(f"/api/files/{child}/download").data))["name"].isna().sum() == 2
    assert client.get(f"/api/files/{file_id}/download").data == original
    assert client.get(f"/api/files/{child}/lineage").json["parent"]["operation"]["operation"] == "clean_replace_missing_token"
    client.post("/api/auth/logout")
    register_and_login(client, "missing-token-other@example.com")
    assert client.post(url, json={"operation": "replace_missing_token", "position": 0, "token": "unknown"}).status_code == 404


def test_drift_comparison_requires_ownership_of_both_datasets(client):
    owner = register_and_login(client, "drift@example.com")
    first = upload_dataset(client, owner)
    second = upload_dataset(client, owner)
    response = client.get(f"/api/files/{first}/drift?current={second}")
    assert response.status_code == 200
    assert response.json["comparison"]["columns"][0]["total_variation"] == 0
    client.post("/api/auth/logout")
    other = register_and_login(client, "drift-other@example.com")
    third = upload_dataset(client, other)
    assert client.get(f"/api/files/{third}/drift?current={first}").status_code == 404


def test_feature_version_preserves_original_and_checks_ownership(client):
    owner = register_and_login(client, "feature@example.com")
    csv = b"a,b\n4,2\n6,0\n"
    uploaded = client.post("/api/files/upload", data={"user_id": str(owner), "file": (io.BytesIO(csv), "input.csv")})
    file_id = uploaded.json["file"]["id"]
    response = client.post(f"/api/files/{file_id}/features", json={"operation": "divide", "first": 0, "second": 1, "name": "ratio"})
    assert response.status_code == 201
    child = response.json["file"]["id"]
    assert response.json["transformation"]["missing"] == 1
    assert client.get(f"/api/files/{file_id}/download").data == csv
    assert b"ratio" in client.get(f"/api/files/{child}/download").data
    assert client.get(f"/api/files/{child}/lineage").json["parent"]["id"] == file_id
    versions = client.get(f"/api/files/{child}/versions").json["versions"]
    assert [version["id"] for version in versions] == [file_id, child]
    assert versions[1]["operation"]["name"] == "ratio"
    client.post(f"/api/files/{file_id}/archive")
    assert client.get(f"/api/files/{child}/versions").json["versions"][0]["archived"] is True
    client.post("/api/auth/logout")
    register_and_login(client, "feature-other@example.com")
    assert client.get(f"/api/files/{child}/lineage").status_code == 404
    assert client.get(f"/api/files/{child}/versions").status_code == 404
    assert client.post(f"/api/files/{file_id}/features", json={"operation": "log1p", "first": 0, "name": "log"}).status_code == 404


def test_html_report_escapes_dataset_content_and_checks_ownership(client):
    owner = register_and_login(client, "report@example.com")
    response = client.post("/api/files/upload", data={
        "user_id": str(owner), "file": (io.BytesIO(b"<script>,value\nx,5\n"), "data.csv")
    }, content_type="multipart/form-data")
    file_id = response.json["file"]["id"]
    report = client.get(f"/api/files/{file_id}/report.html")
    assert report.status_code == 200
    assert b"&lt;script&gt;" in report.data
    assert b"<script>" not in report.data
    assert b"Data quality" in report.data
    assert b"Numeric correlations" in report.data
    assert "attachment" in report.headers["Content-Disposition"]
    client.post("/api/auth/logout")
    register_and_login(client, "report-other@example.com")
    assert client.get(f"/api/files/{file_id}/report.html").status_code == 404


def test_archive_and_restore_preserves_data_and_ownership(client):
    owner = register_and_login(client, "archive@example.com")
    file_id = upload_dataset(client, owner)
    assert client.post(f"/api/files/{file_id}/archive").status_code == 200
    assert client.get(f"/api/files/list?user_id={owner}").json["files"] == []
    assert client.get(f"/api/files/{file_id}/download").status_code == 404
    assert client.get("/api/files/archived").json["files"][0]["id"] == file_id
    assert [event["action"] for event in client.get("/api/files/activity").json["events"]] == ["archived", "uploaded"]
    client.post("/api/auth/logout")
    register_and_login(client, "archive-other@example.com")
    assert client.get("/api/files/archived").json["files"] == []
    assert client.get("/api/files/activity").json["events"] == []
    assert client.post(f"/api/files/{file_id}/restore").status_code == 404
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "archive@example.com", "password": "TestPassword123"})
    assert client.post(f"/api/files/{file_id}/restore").status_code == 200
    assert client.get("/api/files/activity").json["events"][0]["action"] == "restored"
    assert client.get(f"/api/files/{file_id}/download").data.startswith(b"name,marks,empty\n")
    assert client.post(f"/api/files/{file_id}/restore").status_code == 404


def test_distribution_handles_columns_and_ownership(client):
    owner = register_and_login(client, "chart@example.com")
    file_id = upload_dataset(client, owner)
    response = client.get(f"/api/files/{file_id}/distribution?column=1&bins=5")
    assert response.status_code == 200
    distribution = response.json["distribution"]
    assert distribution["kind"] == "numeric"
    assert distribution["missing"] == 1
    assert sum(item["count"] for item in distribution["bins"]) == 3
    categorical = client.get(f"/api/files/{file_id}/distribution?column=0").json["distribution"]
    assert categorical["kind"] == "categorical"
    assert sum(item["count"] for item in categorical["values"]) == 4
    assert client.get(f"/api/files/{file_id}/distribution?column=99").status_code == 400
    assert client.get(f"/api/files/{file_id}/distribution?column=0&bins=100").status_code == 400
    client.post("/api/auth/logout")
    register_and_login(client, "chart-other@example.com")
    assert client.get(f"/api/files/{file_id}/distribution?column=0").status_code == 404


def test_original_download_requires_ownership(client):
    owner = register_and_login(client, "download@example.com")
    file_id = upload_dataset(client, owner)
    response = client.get(f"/api/files/{file_id}/download")
    assert response.status_code == 200
    assert response.data.startswith(b"name,marks,empty\n")
    assert "attachment" in response.headers["Content-Disposition"]
    client.post("/api/auth/logout")
    assert client.get(f"/api/files/{file_id}/download").status_code == 401
    register_and_login(client, "other-download@example.com")
    assert client.get(f"/api/files/{file_id}/download").status_code == 404


def test_exploration_statistics_and_ownership(client):
    owner = register_and_login(client, "explore@example.com")
    file_id = upload_dataset(client, owner)
    response = client.get(f"/api/files/{file_id}/explore")
    assert response.status_code == 200
    analysis = response.json["analysis"]
    assert analysis["rows"] == 4
    assert analysis["duplicate_rows"] == 1
    assert {finding["type"] for finding in analysis["findings"]} >= {"missing", "duplicates", "high_missing"}
    marks = analysis["columns"][1]
    assert marks["missing"] == 1
    assert marks["mean"] == pytest.approx(220 / 3)
    assert marks["median"] == 80
    client.post("/api/auth/logout")
    register_and_login(client, "different@example.com")
    assert client.get(f"/api/files/{file_id}/explore").status_code == 404


def test_statistics_export_escapes_spreadsheet_formulas(client):
    owner = register_and_login(client, "export@example.com")
    response = client.post("/api/files/upload", data={
        "user_id": str(owner), "file": (io.BytesIO(b"=danger,number\nhello,5\n"), "data.csv")
    }, content_type="multipart/form-data")
    file_id = response.json["file"]["id"]
    exported = client.get(f"/api/files/{file_id}/statistics.csv")
    assert exported.status_code == 200
    assert "'=danger" in exported.get_data(as_text=True)
    client.post("/api/auth/logout")
    register_and_login(client, "another@example.com")
    assert client.get(f"/api/files/{file_id}/statistics.csv").status_code == 404

def test_rename_dataset_respects_ownership_and_validates_input(client):
    owner = register_and_login(client, "owner@example.com")
    file_id = upload_dataset(client, owner)
    assert client.patch(f"/api/files/{file_id}/rename", json={"name": " "}).status_code == 400
    response = client.patch(f"/api/files/{file_id}/rename", json={"name": "Renamed dataset"})
    assert response.status_code == 200
    assert client.get(f"/api/files/list?user_id={owner}").json["files"][0]["name"] == "Renamed dataset"
    client.post("/api/auth/logout")
    register_and_login(client, "other@example.com")
    assert client.patch(f"/api/files/{file_id}/rename", json={"name": "Stolen"}).status_code == 404


def test_mean_imputation():

    dataframe = pd.DataFrame({
        "marks": [80, 60, None]
    })

    result = clean_missing_values(
        dataframe,
        "mean"
    )

    assert result["dataframe"]["marks"].iloc[2] == 70

    assert dataframe["marks"].isna().sum() == 1


def test_duplicate_removal():

    dataframe = pd.DataFrame({
        "marks": [80, 80, 60]
    })

    result = clean_duplicate_rows(dataframe)

    assert len(result["dataframe"]) == 2

    assert result["summary"]["duplicates_removed"] == 1


def test_empty_column_removal():

    dataframe = pd.DataFrame({
        "marks": [80, 60],
        "empty": [None, None]
    })

    result = clean_empty_columns(dataframe)

    assert "empty" not in result["dataframe"].columns

    assert result["summary"]["columns_removed"] == 1


def test_numeric_column_names():

    dataframe = pd.DataFrame({
        0: [None, None],
        1: [80, 60]
    })

    result = clean_empty_columns(dataframe)

    assert list(result["dataframe"].columns) == [1]


def test_invalid_strategy():

    dataframe = pd.DataFrame({
        "marks": [80, None]
    })

    with pytest.raises(ValueError):

        clean_missing_values(
            dataframe,
            "invalid_strategy"
        )


def test_save_without_overwriting(tmp_path):

    dataframe = pd.DataFrame({
        "marks": [80, 60]
    })

    first = save_cleaned_dataset(
        dataframe,
        "students.csv",
        tmp_path
    )

    second = save_cleaned_dataset(
        dataframe,
        "students.csv",
        tmp_path
    )

    assert first["filename"] != second["filename"]

    assert (tmp_path / first["filename"]).exists()

    assert (tmp_path / second["filename"]).exists()


# INTEGRATION TESTS

def test_dataset_upload(client):

    user_id = register_and_login(
        client,
        "upload@example.com"
    )

    file_id = upload_dataset(client, user_id)

    assert file_id > 0


def test_dataset_analysis(client):

    user_id = register_and_login(
        client,
        "analysis@example.com"
    )

    file_id = upload_dataset(client, user_id)

    response = client.get(
        f"/api/files/{file_id}/analyze",
        query_string={"user_id": user_id}
    )

    assert response.status_code == 200

    assert response.json["summary"]["rows"] == 4

    assert response.json["summary"]["columns"] == 3

    assert response.json["summary"]["duplicate_rows"] == 1


def test_data_quality(client):

    user_id = register_and_login(
        client,
        "quality@example.com"
    )

    file_id = upload_dataset(client, user_id)

    response = client.get(
        f"/api/files/{file_id}/quality",
        query_string={"user_id": user_id}
    )

    assert response.status_code == 200

    score = response.json["quality"]["quality_score"]

    assert 0 <= score <= 100


def test_empty_columns_api(client):

    user_id = register_and_login(
        client,
        "empty@example.com"
    )

    file_id = upload_dataset(client, user_id)

    response = client.get(
        f"/api/files/{file_id}/empty-columns",
        query_string={"user_id": user_id}
    )

    assert response.status_code == 200

    assert response.json["empty_columns_count"] == 1


def test_unsupported_file_type(client):

    user_id = register_and_login(
        client,
        "invalid@example.com"
    )

    response = client.post(
        "/api/files/upload",
        data={
            "user_id": str(user_id),
            "file": (
                io.BytesIO(b"Example text"),
                "invalid.txt"
            )
        },
        content_type="multipart/form-data"
    )

    assert response.status_code == 400


def test_dataset_ownership(client):

    first_user = register_and_login(
        client,
        "first@example.com"
    )

    file_id = upload_dataset(client, first_user)

    client.post("/api/auth/logout")

    second_user = register_and_login(
        client,
        "second@example.com"
    )

    response = client.get(
        f"/api/files/{file_id}/analyze",
        query_string={"user_id": second_user}
    )

    assert response.status_code == 404
