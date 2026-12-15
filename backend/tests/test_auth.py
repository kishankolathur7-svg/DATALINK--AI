import pytest

from app import create_app


@pytest.fixture
def client(tmp_path):

    application = create_app({
        "TESTING": True,
        "DATABASE_PATH": str(tmp_path / "test.db"),
        "SESSION_COOKIE_SECURE": False
    })

    return application.test_client()


def register_user(client):

    return client.post(
        "/api/auth/register",
        json={
            "name": "Test Student",
            "email": "test@example.com",
            "password": "TestPassword123"
        }
    )


def login_user(client):

    return client.post(
        "/api/auth/login",
        json={
            "email": "test@example.com",
            "password": "TestPassword123"
        }
    )


def test_registration(client):

    response = register_user(client)

    assert response.status_code == 201


def test_duplicate_registration(client):

    register_user(client)

    response = register_user(client)

    assert response.status_code == 409


def test_login(client):

    register_user(client)

    response = login_user(client)

    assert response.status_code == 200


def test_invalid_login(client):

    response = client.post(
        "/api/auth/login",
        json={
            "email": "test@example.com",
            "password": "wrongpassword"
        }
    )

    assert response.status_code == 401


def test_current_user(client):

    register_user(client)
    login_user(client)

    response = client.get("/api/auth/me")

    assert response.status_code == 200

    assert response.json["user"]["email"] == (
        "test@example.com"
    )


def test_unauthenticated_file_access(client):

    response = client.get(
        "/api/files/list?user_id=1"
    )

    assert response.status_code == 401


def test_own_file_access(client):

    register_user(client)

    response = login_user(client)

    user_id = response.json["user"]["id"]

    response = client.get(
        f"/api/files/list?user_id={user_id}"
    )

    assert response.status_code == 200


def test_other_user_file_access(client):

    register_user(client)
    login_user(client)

    response = client.get(
        "/api/files/list?user_id=99999"
    )

    assert response.status_code == 403


def test_cross_origin_request(client):

    response = client.post(
        "/api/auth/logout",
        headers={
            "Origin": "http://example.com"
        }
    )

    assert response.status_code == 403


def test_logout(client):

    register_user(client)
    login_user(client)

    response = client.post("/api/auth/logout")

    assert response.status_code == 200

    response = client.get("/api/auth/me")

    assert response.status_code == 401