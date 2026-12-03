"""Google Sign-In redirect flow: state/nonce CSRF protection, scope check, token hand-off via URL fragment."""

from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def oauth_client(settings):
    settings.google_client_id = "cid"
    settings.google_client_secret = "secret"
    app = create_app(settings)
    c = app.state.container
    granted = {"scope": "openid email https://www.googleapis.com/auth/calendar.events "
                        "https://www.googleapis.com/auth/calendar.readonly"}

    async def exchange_code(code):
        return {"access_token": "at", "refresh_token": "rt", "expires_in": 3600, **granted}

    async def userinfo(token):
        return {"sub": "g-1", "email": "alice@gmail.com", "name": "Alice"}

    c.oauth.exchange_code = exchange_code
    c.oauth.userinfo = userinfo
    with TestClient(app, base_url="http://testserver") as client:
        yield client, granted


def _start(client):
    r = client.get("/auth/google/login", params={"next": "/calendar"}, follow_redirects=False)
    assert r.status_code == 302
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["access_type"] == ["offline"] and "calendar.events" in q["scope"][0]
    return q["state"][0]


def test_successful_sign_in_returns_token_in_fragment(oauth_client):
    client, _ = oauth_client
    state = _start(client)
    r = client.get("/auth/google/callback", params={"code": "c", "state": state}, follow_redirects=False)
    loc = r.headers["location"]
    assert loc.startswith("http://localhost:3000/auth/callback#token=")
    token = parse_qs(urlparse(loc).fragment)["token"][0]
    me = client.get("/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["email"] == "alice@gmail.com" and me["google_connected"] is True
    stored = client.app.state.container.repo.users[me["id"]]["refresh_token_enc"]
    assert stored and "rt" != stored  # encrypted at rest


def test_forged_state_is_rejected(oauth_client):
    client, _ = oauth_client
    _start(client)
    r = client.get("/auth/google/callback", params={"code": "c", "state": "forged"}, follow_redirects=False)
    assert r.headers["location"].endswith("#error=invalid_state")


def test_state_without_matching_browser_cookie_is_rejected(oauth_client, settings):
    client, _ = oauth_client
    state = _start(client)
    client.cookies.clear()
    r = client.get("/auth/google/callback", params={"code": "c", "state": state}, follow_redirects=False)
    assert r.headers["location"].endswith("#error=invalid_state")


def test_calendar_scope_must_be_granted(oauth_client):
    client, granted = oauth_client
    granted["scope"] = "openid email"
    state = _start(client)
    r = client.get("/auth/google/callback", params={"code": "c", "state": state}, follow_redirects=False)
    assert "Calendar%20permission" in r.headers["location"]


def test_user_denied_consent(oauth_client):
    client, _ = oauth_client
    r = client.get("/auth/google/callback", params={"error": "access_denied"}, follow_redirects=False)
    assert r.headers["location"].endswith("#error=access_denied")


def test_dev_login_disabled_by_default(settings):
    settings.allow_dev_login = False
    with TestClient(create_app(settings)) as c:
        assert c.post("/auth/dev-login", json={"email": "a@x.com", "name": "A"}).status_code == 404
