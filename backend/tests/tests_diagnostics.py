import io

import pandas as pd
import pytest

from app import create_app
from routes import files as file_routes

from services.data_diagnostics import (
    build_diagnostics,
    leakage_report
)


def test_correlation():

    dataframe = pd.DataFrame({
        "a": list(range(12)),
        "b": [value * 2 for value in range(12)]
    })

    report = build_diagnostics(dataframe)

    pairs = report["correlations"]["pairs"]

    assert pairs[0]["correlation"] == 1.0


def test_quality_score():

    dataframe = pd.DataFrame({
        "marks": [10, 20, 30, 40]
    })

    report = build_diagnostics(dataframe)

    assert report["quality"]["score"] == 100.0


def test_target_leakage():

    dataframe = pd.DataFrame({
        "target": list(range(12)),
        "copy": list(range(12))
    })

    report = leakage_report(
        dataframe,
        target_index=0
    )

    assert len(report["warnings"]) == 1

    assert report["warnings"][0]["column"] == "copy"


def test_target_required():

    dataframe = pd.DataFrame({
        "marks": [10, 20, 30]
    })

    report = leakage_report(dataframe)

    assert report["status"] == "target_required"


@pytest.fixture
def client(tmp_path, monkeypatch):

    uploads = tmp_path / "uploads"

    uploads.mkdir()

    monkeypatch.setattr(
        file_routes,
        "UPLOAD_FOLDER",
        str(uploads)
    )

    application = create_app({
        "TESTING": True,
        "DATABASE_PATH": str(tmp_path / "test.db"),
        "SESSION_COOKIE_SECURE": False
    })

    return application.test_client()


def login_as(client, email):

    credentials = {
        "name": "Test Student",
        "email": email,
        "password": "TestPassword123"
    }

    response = client.post(
        "/api/auth/register",
        json=credentials
    )

    assert response.status_code == 201

    response = client.post(
        "/api/auth/login",
        json=credentials
    )

    assert response.status_code == 200

    return response.json["user"]["id"]


def test_api_requires_login(client):

    response = client.get(
        "/api/files/1/intelligence"
    )

    assert response.status_code == 401


def test_api_dataset_ownership(client):

    user_id = login_as(
        client,
        "owner@example.com"
    )

    response = client.post(
        "/api/files/upload",
        data={
            "user_id": str(user_id),
            "file": (
                io.BytesIO(b"marks\n10\n20\n30\n"),
                "marks.csv"
            )
        },
        content_type="multipart/form-data"
    )

    assert response.status_code == 201

    file_id = response.json["file"]["id"]

    response = client.get(
        f"/api/files/{file_id}/intelligence"
    )

    assert response.status_code == 200

    assert response.json["report"]["profile"]["summary"]["rows"] == 3

    response = client.get(
        f"/api/files/{file_id}/intelligence?target=999"
    )

    assert response.status_code == 400

    client.post("/api/auth/logout")

    login_as(
        client,
        "another@example.com"
    )

    response = client.get(
        f"/api/files/{file_id}/intelligence"
    )

    assert response.status_code == 404