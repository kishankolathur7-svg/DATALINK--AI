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