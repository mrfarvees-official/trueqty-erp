"""Typed local and HTTP clients used by the desktop UI."""
from typing import Protocol

import httpx
from sqlalchemy import text

from erp.db import get_session_factory
from erp.routes.auth.schemas import LoginResult, UserOut, user_out
from erp.models.tanancy.setting import ensure_default_settings


class ErpClient(Protocol):
    def health(self) -> dict: ...
    def login(self, email: str, password: str, remember: bool) -> LoginResult: ...
    def resume(self, token: str) -> UserOut: ...
    def logout(self, token: str) -> None: ...


class LocalClient:
    def health(self) -> dict:
        with get_session_factory()() as db:
            ensure_default_settings(db)
            db.commit()
            db.execute(text("SELECT 1"))
        return {"ok": True}

    def login(self, email: str, password: str, remember: bool) -> LoginResult:
        from erp.auth import login
        with get_session_factory()() as db:
            user, token = login(db, email, password, remember)
            return LoginResult(user=user_out(user), token=token)

    def resume(self, token: str) -> UserOut:
        from erp.auth import resume
        with get_session_factory()() as db:
            return user_out(resume(db, token))

    def logout(self, token: str) -> None:
        from erp.auth import logout
        with get_session_factory()() as db:
            logout(db, token)


class HttpClient:
    def __init__(self, base_url: str, transport: httpx.BaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.client = httpx.Client(base_url=self.base_url, transport=transport, timeout=10)

    def _request(self, method: str, path: str, token: str | None = None, **kwargs):
        headers = kwargs.pop("headers", {})
        cookies = kwargs.pop("cookies", {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
            cookies["sid"] = token
        if cookies:
            cookie_header = "; ".join(f"{name}={value}" for name, value in cookies.items())
            headers["Cookie"] = f"{headers['Cookie']}; {cookie_header}" if headers.get("Cookie") else cookie_header
        try:
            response = self.client.request(method, path, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Cannot reach the server: {exc}") from exc
        if response.is_error:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise RuntimeError(str(detail))
        return response

    def health(self) -> dict:
        return self._request("GET", "/health").json()

    def login(self, email: str, password: str, remember: bool) -> LoginResult:
        response = self._request("POST", "/auth/login", json={
            "email": email, "password": password, "remember": remember,
        })
        data = response.json()
        token = data.get("token") or response.cookies.get("sid")
        if not token:
            raise RuntimeError("The server did not return a session token")
        return LoginResult(token=token, user=UserOut(**data["user"]))

    def resume(self, token: str) -> UserOut:
        return UserOut(**self._request("GET", "/auth/me", token).json())

    def logout(self, token: str) -> None:
        self._request("POST", "/auth/logout", token)


def make_client(api_url: str | None = None) -> ErpClient:
    import os
    if os.environ.get("ERP_BACKEND", "local").lower() == "http":
        return HttpClient(api_url or os.environ["ERP_API_URL"])
    return LocalClient()
