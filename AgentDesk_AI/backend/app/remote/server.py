"""HTTP calls to the phone server (the NeuroDesk backend). Errors become short messages that are safe to show."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import httpx

LOCAL = {"127.0.0.1", "localhost", "::1"}


class RemoteError(Exception):
    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.message, self.status = message, status


def clean_url(raw: str) -> str:
    """https anywhere, plain http only to this PC: the account password travels over this address."""
    url = (raw or "").strip().rstrip("/")
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.username or parts.password or parts.query or parts.fragment or not host:
        raise RemoteError("The server address is not valid.")
    if parts.scheme != "https" and not (parts.scheme == "http" and host in LOCAL):
        raise RemoteError("The server address must start with https:// (http:// only works for a server on this PC).")
    return url


class PhoneServer:
    def __init__(self, url: str, transport: httpx.BaseTransport | None = None) -> None:
        self.url = clean_url(url)
        self._transport = transport

    @property
    def ws_url(self) -> str:
        return "ws" + self.url[4:]   # http -> ws, https -> wss

    def call(self, method: str, path: str, *, user: str | None = None, device: tuple[int, str] | None = None,
             timeout: float = 20.0, **kw: Any) -> dict[str, Any]:
        headers = {}
        if user:
            headers["Authorization"] = f"Bearer {user}"
        if device:
            headers["X-Device-Id"], headers["X-Device-Token"] = str(device[0]), device[1]
        try:
            with httpx.Client(timeout=timeout, transport=self._transport, trust_env=False if self._is_local() else True) as client:
                res = client.request(method, self.url + path, headers=headers, **kw)
        except httpx.HTTPError as exc:
            raise RemoteError("The phone server is not answering. If it runs on this PC, start START_SERVER first.") from exc
        if res.status_code >= 400:
            try:
                detail = res.json().get("detail")
            except Exception:  # noqa: BLE001
                detail = None
            if res.status_code in (502, 503, 504):
                detail = "The phone server is starting up or is down. Try again in a minute."
            raise RemoteError(detail if isinstance(detail, str) else f"The phone server refused the request ({res.status_code}).", res.status_code)
        try:
            body = res.json()
        except ValueError as exc:
            raise RemoteError("This address is not a phone server.") from exc
        return body if isinstance(body, dict) else {"items": body}

    def _is_local(self) -> bool:
        return (urlsplit(self.url).hostname or "").lower() in LOCAL
