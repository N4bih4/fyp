"""The Remote page's API. Protected by the local API token like every other page (main._PROTECTED_PREFIXES)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .link import get_link
from .server import RemoteError

router = APIRouter(prefix="/remote", tags=["Remote"])


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=200)
    password: SecretStr = Field(min_length=1, max_length=200)
    server_url: str | None = Field(default=None, max_length=300)


class EnabledIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool


def _do(work) -> dict[str, Any]:
    try:
        work()
    except RemoteError as exc:
        # never 401: for the page that means "this tab has no local token"
        raise HTTPException(400 if exc.status in (0, 401) else 409 if exc.status < 500 else 502, exc.message) from exc
    return get_link().status()


@router.get("/status")
def status() -> dict[str, Any]:
    return get_link().status()


@router.post("/login")
def login(body: LoginIn) -> dict[str, Any]:
    return _do(lambda: get_link().login(body.email, body.password.get_secret_value(), body.server_url))


@router.post("/code")
def new_code() -> dict[str, Any]:
    return _do(get_link().new_code)


@router.post("/enabled")
def enabled(body: EnabledIn) -> dict[str, Any]:
    return _do(lambda: get_link().set_enabled(body.on))


@router.post("/disconnect")
def disconnect() -> dict[str, Any]:
    return _do(get_link().disconnect)


@router.post("/resume")
def resume() -> dict[str, Any]:
    return _do(get_link().resume)
