import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def settings():
    return Settings(
        _env_file=None,
        environment="test",
        calendar_backend="memory",
        allow_dev_login=True,
        jwt_secret="t" * 48,
        mongodb_uri=None,
        firebase_project_id=None,
        firebase_service_account_json=None,
        shared_calendar_id="shared-test@group.calendar.google.com",
        default_timezone="Asia/Kolkata",
    )


@pytest.fixture
def client(settings):
    app = create_app(settings)
    with TestClient(app) as c:
        yield c


def login(client, email, name):
    token = client.post("/auth/dev-login", json={"email": email, "name": name}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def user_a(client):
    return login(client, "alice@example.com", "Alice (User A)")


@pytest.fixture
def user_b(client):
    return login(client, "bob@example.com", "Bob (User B)")
