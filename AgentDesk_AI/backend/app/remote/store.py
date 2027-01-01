"""What the Remote link remembers between restarts.

remote.json (next to the local API token, per Windows user) holds only names and switches. The PC's credential goes to the
Windows Credential Manager, like the account's sign-in token. The account password is never stored.
"""
from __future__ import annotations

import json
import os
from typing import Any

from ..security.token import token_path

SERVICE = "AgentDesk-remote"
FIELDS = ("server_url", "email", "device_id", "device_name", "enabled")


class RemoteStore:
    def __init__(self, keyring_backend: Any = None) -> None:
        self._backend = keyring_backend

    def _kr(self):
        if self._backend is not None:
            return self._backend
        import keyring
        return keyring

    @property
    def path(self):
        return token_path().parent / "remote.json"

    def load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {k: data[k] for k in FIELDS if k in data} if isinstance(data, dict) else {}

    def save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({k: data.get(k) for k in FIELDS}), encoding="utf-8")
        os.replace(tmp, self.path)

    def credential(self, name: str = "device") -> str | None:
        """"device": this PC's own credential; "account": the sign-in token (needed for new codes and for sending files)."""
        try:
            return self._kr().get_password(SERVICE, name) or None
        except Exception:  # noqa: BLE001 - no credential manager means "not paired", never a crash
            return None

    def set_credential(self, token: str | None, name: str = "device") -> None:
        if token:
            self._kr().set_password(SERVICE, name, token)
            return
        try:
            self._kr().delete_password(SERVICE, name)
        except Exception:  # noqa: BLE001 - nothing was stored
            pass
