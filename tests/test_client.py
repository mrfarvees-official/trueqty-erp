import json

import httpx
import pytest

from erp.client import HttpClient


def client_for(handler):
    return HttpClient("https://erp.example", httpx.MockTransport(handler))


def test_http_login_and_auth_headers():
    def handler(request):
        assert request.url.path == "/auth/login"
        assert json.loads(request.read()) == {"email": "a@example.com", "password": "pw", "remember": True}
        return httpx.Response(200, json={"token": "abc", "user": {"id": 7, "email": "a@example.com", "role": None}})
    result = client_for(handler).login("a@example.com", "pw", True)
    assert result.token == "abc" and result.user.id == 7

    def me_handler(request):
        assert request.headers["Authorization"] == "Bearer abc"
        assert request.headers["Cookie"] == "sid=abc"
        return httpx.Response(200, json={"id": 7, "email": "a@example.com", "role": None})
    assert client_for(me_handler).resume("abc").email == "a@example.com"


def test_http_login_error_maps_detail():
    client = client_for(lambda _request: httpx.Response(401, json={"detail": "Invalid email or password"}))
    with pytest.raises(RuntimeError, match="Invalid email or password"):
        client.login("a@example.com", "bad", False)


def test_http_resume_error_maps_detail():
    client = client_for(lambda _request: httpx.Response(401, json={"detail": "Session expired"}))
    with pytest.raises(RuntimeError, match="Session expired"):
        client.resume("expired")


def test_http_logout_sends_token():
    def handler(request):
        assert request.method == "POST"
        assert request.headers["Authorization"] == "Bearer abc"
        return httpx.Response(200, json={"ok": True})
    assert client_for(handler).logout("abc") is None


def test_http_unreachable_is_user_readable():
    def handler(_request):
        raise httpx.ConnectError("offline")
    with pytest.raises(RuntimeError, match="Cannot reach the server: offline"):
        client_for(handler).health()


def test_login_falls_back_to_sid_cookie():
    def handler(_request):
        return httpx.Response(
            200,
            json={"user": {"id": 1, "email": "a@example.com", "role": None}},
            headers={"Set-Cookie": "sid=cookie-token; HttpOnly; Path=/"},
        )
    assert client_for(handler).login("a@example.com", "pw", False).token == "cookie-token"
