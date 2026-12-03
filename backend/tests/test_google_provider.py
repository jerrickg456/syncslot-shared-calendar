"""GoogleCalendarProvider against a mocked Google API (httpx.MockTransport): token refresh,
401 retry, pagination, error mapping and refresh-token rotation."""

from datetime import datetime, timezone

import httpx
import pytest

from app.config import Settings
from app.db import MemoryRepository
from app.google_calendar import (
    CalendarPermissionDenied,
    EventNotFound,
    GoogleCalendarProvider,
    GoogleOAuth,
    ReauthRequired,
    TokenCipher,
)

T0 = datetime(2030, 3, 14, tzinfo=timezone.utc)
T1 = datetime(2030, 3, 15, tzinfo=timezone.utc)


class FakeGoogle:
    def __init__(self):
        self.token_calls = 0
        self.reject_next_api_call = False
        self.refresh_error: str | None = None
        self.rotate_refresh = False
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url.startswith("https://oauth2.googleapis.com/token"):
            self.token_calls += 1
            if self.refresh_error:
                return httpx.Response(400, json={"error": self.refresh_error})
            body = {"access_token": f"at-{self.token_calls}", "expires_in": 3600}
            if self.rotate_refresh:
                body["refresh_token"] = "rt-rotated"
            return httpx.Response(200, json=body)
        if self.reject_next_api_call:
            self.reject_next_api_call = False
            return httpx.Response(401, json={"error": {"message": "expired"}})
        if "/events/missing" in url:
            return httpx.Response(404, json={})
        if "/events/forbidden" in url:
            return httpx.Response(403, json={})
        if request.method == "GET" and url.split("?")[0].endswith("/events"):
            if "pageToken=p2" in url:
                return httpx.Response(200, json={"items": [{"id": "b", "status": "confirmed"}]})
            return httpx.Response(200, json={"items": [{"id": "a", "status": "confirmed"},
                                                       {"id": "x", "status": "cancelled"}],
                                             "nextPageToken": "p2"})
        if request.method == "POST":
            return httpx.Response(200, json={"id": "new", **__import__("json").loads(request.content)})
        return httpx.Response(200, json={})


@pytest.fixture
def env():
    settings = Settings(_env_file=None, environment="test", google_client_id="cid", google_client_secret="secret",
                        shared_calendar_id="team#shared@group.calendar.google.com", jwt_secret="j" * 40)
    fake = FakeGoogle()
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    repo = MemoryRepository()
    cipher = TokenCipher(settings.fernet_key)
    provider = GoogleCalendarProvider(settings, repo, http, cipher)
    return settings, fake, repo, cipher, provider


async def _user(repo, cipher, refresh="rt-1"):
    return await repo.upsert_google_user(google_sub="s1", email="a@x.com", name="A", picture=None,
                                         refresh_token_enc=cipher.encrypt(refresh) if refresh else None)


async def test_refreshes_once_and_caches_access_token(env):
    _, fake, repo, cipher, provider = env
    user = await _user(repo, cipher)
    await provider.list_events(user, T0, T1)
    await provider.list_events(user, T0, T1)
    assert fake.token_calls == 1
    auth = [r.headers.get("authorization") for r in fake.requests if "calendar/v3" in str(r.url)]
    assert set(auth) == {"Bearer at-1"}


async def test_paginates_and_drops_cancelled(env):
    _, _, repo, cipher, provider = env
    items = await provider.list_events(await _user(repo, cipher), T0, T1)
    assert [i["id"] for i in items] == ["a", "b"]


async def test_calendar_id_is_url_encoded(env):
    _, fake, repo, cipher, provider = env
    await provider.list_events(await _user(repo, cipher), T0, T1)
    api_call = next(r for r in fake.requests if "calendar/v3" in str(r.url))
    assert "team%23shared%40group.calendar.google.com" in str(api_call.url.raw_path, "ascii")


async def test_stale_access_token_is_refreshed_and_retried(env):
    _, fake, repo, cipher, provider = env
    user = await _user(repo, cipher)
    await provider.list_events(user, T0, T1)
    fake.reject_next_api_call = True
    await provider.list_events(user, T0, T1)
    assert fake.token_calls == 2


async def test_revoked_refresh_token_requires_reauth(env):
    _, fake, repo, cipher, provider = env
    fake.refresh_error = "invalid_grant"
    with pytest.raises(ReauthRequired):
        await provider.list_events(await _user(repo, cipher), T0, T1)


async def test_missing_refresh_token_requires_reauth(env):
    _, _, repo, cipher, provider = env
    with pytest.raises(ReauthRequired):
        await provider.list_events(await _user(repo, cipher, refresh=None), T0, T1)


async def test_rotated_refresh_token_is_persisted_encrypted(env):
    _, fake, repo, cipher, provider = env
    fake.rotate_refresh = True
    user = await _user(repo, cipher)
    await provider.list_events(user, T0, T1)
    stored = (await repo.get_user(user["_id"]))["refresh_token_enc"]
    assert "rt-rotated" not in stored and cipher.decrypt(stored) == "rt-rotated"


async def test_error_mapping(env):
    _, _, repo, cipher, provider = env
    user = await _user(repo, cipher)
    with pytest.raises(EventNotFound):
        await provider.get_event(user, "missing")
    with pytest.raises(CalendarPermissionDenied):
        await provider.delete_event(user, "forbidden")


async def test_insert_sends_no_invites(env):
    _, fake, repo, cipher, provider = env
    ev = await provider.insert_event(await _user(repo, cipher), {"summary": "x"})
    assert ev["id"] == "new"
    post = next(r for r in fake.requests if r.method == "POST" and "calendar/v3" in str(r.url))
    assert "sendUpdates=none" in str(post.url)


def test_oauth_url_requests_offline_access_and_calendar_scopes(env):
    settings, *_ = env
    url = GoogleOAuth(settings, httpx.AsyncClient()).authorization_url("st")
    assert "access_type=offline" in url and "prompt=consent" in url
    assert "calendar.events" in url and "calendar.readonly" in url and "state=st" in url
