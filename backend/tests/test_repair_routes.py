import io

import pandas as pd
import pytest

from flask import Flask

import routes.repair as repair_routes


@pytest.fixture
def repair_client(tmp_path, monkeypatch):

    dataset = tmp_path / "sample.csv"

    pd.DataFrame({

        "feature_a": [
            1, 2, None, 4, 5, 6, 7, 8
        ],

        "feature_b": [
            2, 4, 6, 8, 10, 12, 14, 16
        ],

        "target": [
            0, 1, None, 1, 0, 1, 0, 1
        ]

    }).to_csv(dataset, index=False)

    def mock_get_file_path(file_id, user_id):

        if file_id != 1 or user_id != 5:

            return None, None

        return {

            "id": 1,

            "original_name": "sample.csv",

            "file_type": "csv"

        }, str(dataset)

    monkeypatch.setattr(

        repair_routes,

        "get_file_path",

        mock_get_file_path

    )

    app = Flask(__name__)

    app.config.update({

        "TESTING": True,

        "SECRET_KEY": "test-repair-secret-key-not-for-production"

    })

    app.register_blueprint(
        repair_routes.repair_bp
    )

    return app.test_client(), dataset


def login(client, user_id=5):

    with client.session_transaction() as session:

        session["user_id"] = user_id


def create_preview(client):

    return client.post(

        "/api/files/1/repair/preview",

        json={

            "method": "median",

            "excluded_positions": [2]

        }

    )


# ============================================================
# AUTHENTICATION TEST
# ============================================================

def test_unauthenticated_access(repair_client):

    client, dataset = repair_client

    response = client.get(
        "/api/files/1/repair/schema"
    )

    assert response.status_code == 401


# ============================================================
# DATASET SCHEMA TEST
# ============================================================

def test_repair_schema(repair_client):

    client, dataset = repair_client

    login(client)

    response = client.get(
        "/api/files/1/repair/schema"
    )

    assert response.status_code == 200

    data = response.get_json()

    assert data["success"] is True

    assert data["rows"] == 8

    assert len(data["columns"]) == 3


# ============================================================
# DATASET OWNERSHIP TEST
# ============================================================

def test_other_user_cannot_access_dataset(repair_client):

    client, dataset = repair_client

    login(client, user_id=6)

    response = client.get(
        "/api/files/1/repair/schema"
    )

    assert response.status_code == 404


# ============================================================
# BENCHMARK TEST
# ============================================================

def test_repair_benchmark(repair_client):

    client, dataset = repair_client

    login(client)

    response = client.post(

        "/api/files/1/repair/benchmark",

        json={

            "excluded_positions": [2]

        }

    )

    assert response.status_code == 200

    data = response.get_json()

    assert data["success"] is True

    assert "benchmark" in data

    assert data["benchmark"]["status"] in {
        "ok",
        "skipped"
    }


# ============================================================
# REPAIR PREVIEW TEST
# ============================================================

def test_repair_preview(repair_client):

    client, dataset = repair_client

    login(client)

    response = create_preview(client)

    assert response.status_code == 200

    data = response.get_json()

    assert data["success"] is True

    assert data["summary"]["repaired_values"] == 1

    assert data["preview_token"]

    assert data["changes"][0]["column"] == "feature_a"


# ============================================================
# INVALID METHOD TEST
# ============================================================

def test_invalid_method(repair_client):

    client, dataset = repair_client

    login(client)

    response = client.post(

        "/api/files/1/repair/preview",

        json={

            "method": "invalid_method"

        }

    )

    assert response.status_code == 400


# ============================================================
# COLUMN VALIDATION TEST
# ============================================================

def test_invalid_column_position(repair_client):

    client, dataset = repair_client

    login(client)

    response = client.post(

        "/api/files/1/repair/preview",

        json={

            "method": "median",

            "excluded_positions": [100]

        }

    )

    assert response.status_code == 400


# ============================================================
# DOWNLOAD REPAIRED DATASET
# ============================================================

def test_repaired_download(repair_client):

    client, dataset = repair_client

    login(client)

    original_bytes = dataset.read_bytes()

    preview = create_preview(client).get_json()

    response = client.post(

        "/api/files/1/repair/download",

        json={

            "preview_token": preview["preview_token"]

        }

    )

    assert response.status_code == 200

    assert response.mimetype == "text/csv"

    repaired = pd.read_csv(
        io.BytesIO(response.data)
    )

    assert repaired["feature_a"].isna().sum() == 0

    assert repaired["target"].isna().sum() == 1

    # The original dataset must not be overwritten.

    assert dataset.read_bytes() == original_bytes


# ============================================================
# INVALID TOKEN TEST
# ============================================================

def test_invalid_preview_token(repair_client):

    client, dataset = repair_client

    login(client)

    response = client.post(

        "/api/files/1/repair/download",

        json={

            "preview_token": "invalid-token"

        }

    )

    assert response.status_code == 400


# ============================================================
# CHANGED DATASET TEST
# ============================================================

def test_changed_dataset_rejected(repair_client):

    client, dataset = repair_client

    login(client)

    preview = create_preview(client).get_json()

    with dataset.open("a", encoding="utf-8") as file:

        file.write("\n")

    response = client.post(

        "/api/files/1/repair/download",

        json={

            "preview_token": preview["preview_token"]

        }

    )

    assert response.status_code == 409


# ============================================================
# CROSS-USER TOKEN TEST
# ============================================================

def test_cross_user_preview_token(repair_client):

    client, dataset = repair_client

    login(client)

    preview = create_preview(client).get_json()

    login(client, user_id=6)

    response = client.post(

        "/api/files/1/repair/download",

        json={

            "preview_token": preview["preview_token"]

        }

    )

    assert response.status_code == 403