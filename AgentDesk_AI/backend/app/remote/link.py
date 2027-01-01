"""The connection between this PC and the phone app.

  page     POST /remote/login        sign in to the phone server; this PC is registered and a one-time QR code is made
  phone    scans the QR (or types the 8-character code) and approves the PC
  here     collects the PC's own credential once, keeps it in the Windows Credential Manager, and opens a WebSocket
  phone    sends a command -> task.execute -> jobs.run -> the answer goes back

Nothing listens on the network: this PC only makes outgoing connections, and only while the switch on the Remote page is on.
"""
from __future__ import annotations

import json
import logging
import platform
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

from ..logging_setup import log_event
from . import jobs, tools
from .server import LOCAL, PhoneServer, RemoteError, clean_url
from .store import RemoteStore

log = logging.getLogger(__name__)
OS_LABEL = "AgentDesk AI"      # part of the PC's "os" text: the server hands such a PC the user's own words
HEARTBEAT = 25.0
MAX_JOBS = 4
NOT_HERE = "This screen of the app is switched off for this phone server. Write what you want in the chat instead."
STOP = re.compile(r"^\s*(?:please\s+)?(?:stop|cancel|abort|ruko|ruk\s*jao|rok\s*do|band\s*karo)(?:\s+(?:it|that|this|everything|all|sab))?\s*[.!]*\s*$", re.I)
APPROVED = {"allowed_once", "allowed_session", "always_allowed"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RemoteLink:
    def __init__(self, store: RemoteStore | None = None, default_url: str = "") -> None:
        self.store = store or RemoteStore()
        self._lock = threading.RLock()
        self._state = self.store.load()
        self._default_url = default_url
        self._user: str | None = self.store.credential("account")
        self._pairing: dict[str, Any] | None = None
        self._thread: threading.Thread | None = None
        self._quit = threading.Event()
        self._socket: Any = None
        self._connected = False
        self._phone_at: str | None = None
        self._error: str | None = None
        self._stopped = False                  # the phone pressed Emergency Stop
        self._handled: deque[int] = deque(maxlen=500)
        self._running: dict[int, threading.Event] = {}
        self._recent: deque[dict[str, Any]] = deque(maxlen=8)
        self._slots = threading.BoundedSemaphore(MAX_JOBS)

    # ---------------------------------------------------------------- what the page shows
    def status(self) -> dict[str, Any]:
        with self._lock:
            paired = self._paired()
            pairing = None
            if self._pairing:
                pairing = {k: self._pairing[k] for k in ("qr", "short_code", "expires_at", "status")}
            return {
                "enabled": bool(self._state.get("enabled")), "server_url": self._url(), "email": self._state.get("email"),
                "device_name": self._state.get("device_name"), "signed_in": self._user is not None, "paired": paired,
                "connected": self._connected, "phone_seen_at": self._phone_at, "stopped": self._stopped, "error": self._error,
                "pairing": pairing, "running": len(self._running), "recent": list(self._recent),
            }

    def _url(self) -> str:
        return self._state.get("server_url") or self._default_url

    def _paired(self) -> bool:
        return bool(self._state.get("device_id") and self.store.credential())

    def _save(self, **changes: Any) -> None:
        self._state.update(changes)
        self.store.save(self._state)

    def _server(self) -> PhoneServer:
        return PhoneServer(self._url())

    def _device(self) -> tuple[int, str]:
        token, device_id = self.store.credential(), self._state.get("device_id")
        if not token or not device_id:
            raise RemoteError("This PC is not paired with a phone.")
        return int(device_id), token

    # ---------------------------------------------------------------- the page's buttons
    def login(self, email: str, password: str, server_url: str | None = None) -> None:
        """Sign in, register this PC (once per account) and show a code. The password is used here and forgotten."""
        url = clean_url(server_url or self._url())
        email = email.strip().lower()
        server = PhoneServer(url)
        user = server.call("POST", "/auth/login", data={"username": email, "password": password}, timeout=75).get("access_token")
        if not user:
            raise RemoteError("The phone server did not accept the sign-in.")
        with self._lock:
            same = email == self._state.get("email") and url == self._url()
            device_id = self._state.get("device_id") if same else None
            if not same:
                self._close()
                self.store.set_credential(None)
            self._user = user
            self._keep_user(user)
            if device_id:
                try:
                    server.call("GET", f"/devices/{device_id}", user=user)
                except RemoteError as exc:
                    if exc.status != 404:
                        raise
                    device_id = None
            name = platform.node() or "My PC"
            if not device_id:
                made = server.call("POST", "/devices/register", user=user,
                                   json={"device_name": name, "os": f"{platform.system()} {platform.release()} · {OS_LABEL}"})
                device_id = made["id"]
            self._save(server_url=url, email=email, device_id=device_id, device_name=name, enabled=True)
            self._error = None
        log_event("remote_signed_in")
        self.new_code()

    def new_code(self) -> None:
        with self._lock:
            if not self._user:
                raise RemoteError("Sign in again to show a new code.")
            try:
                made = self._server().call("POST", "/pairing/requests", user=self._user, json={"device_id": self._state["device_id"]})
            except RemoteError as exc:
                if exc.status == 401:
                    self._user = None
                    self._keep_user(None)
                raise
            qr = json.dumps({"v": 2, "server_url": self._url(), "pairing_id": made["pairing_id"], "code": made["code"]}, separators=(",", ":"))
            self._pairing = {"id": made["pairing_id"], "qr": qr, "short_code": made.get("short_code"), "expires_at": made["expires_at"], "status": "pending"}
            self._save(enabled=True)
            threading.Thread(target=self._wait_for_phone, args=(made["pairing_id"],), name="remote-pairing", daemon=True).start()

    def set_enabled(self, on: bool) -> None:
        with self._lock:
            self._save(enabled=on)
            self._error = None
            if not on:
                self._pairing = None
                self._cancel_all()
                self._close()
            elif self._paired():
                self._open()
        log_event("remote_switched", detail="on" if on else "off")

    def disconnect(self) -> None:
        """Unpair: this PC forgets its credential, and the server is told when we are signed in."""
        with self._lock:
            user, device_id, server = self._user, self._state.get("device_id"), self._server() if self._url() else None
            self._cancel_all()
            self._close()
            self.store.set_credential(None)
            self._keep_user(None)
            self._user = None
            self._pairing = self._phone_at = self._error = None
            self._stopped = False
            self._save(enabled=False)
        if user and device_id and server:
            try:
                server.call("POST", f"/devices/{device_id}/revoke", user=user)
            except RemoteError as exc:
                log.warning("remote revoke failed: %s", exc.message)
        log_event("remote_disconnected")

    def _keep_user(self, token: str | None) -> None:
        try:
            self.store.set_credential(token, "account")
        except Exception as exc:  # noqa: BLE001 - it still works until the next restart
            log.warning("sign-in not saved: %s", type(exc).__name__)

    def _tools_allowed(self) -> bool:
        from urllib.parse import urlsplit

        from ..config import get_settings
        mode = get_settings().remote_tools.strip().lower()
        return mode == "on" or (mode == "local" and (urlsplit(self._url()).hostname or "").lower() in LOCAL)

    def resume(self) -> None:
        self._stopped = False
        self._in_background(lambda: tools.emergency(False))

    def start(self) -> None:
        """At server start: reconnect if the user left Remote on and the PC is paired."""
        with self._lock:
            if self._state.get("enabled") and self._paired():
                self._open()

    def shutdown(self) -> None:
        with self._lock:
            self._cancel_all()
            self._close()
        tools.stop_helper()

    # ---------------------------------------------------------------- pairing
    def _wait_for_phone(self, pairing_id: str) -> None:
        while True:
            time.sleep(1.5)
            with self._lock:
                if not self._pairing or self._pairing["id"] != pairing_id or not self._user:
                    return
                user, server = self._user, self._server()
            try:
                got = server.call("GET", f"/pairing/requests/{pairing_id}", user=user)
            except RemoteError as exc:
                if exc.status in (401, 403, 404):
                    with self._lock:
                        if self._pairing and self._pairing["id"] == pairing_id:
                            self._pairing["status"] = "expired"
                    return
                continue     # the server is away for a moment
            with self._lock:
                if not self._pairing or self._pairing["id"] != pairing_id:
                    return
                token = got.get("device_token")
                if token:
                    try:
                        self.store.set_credential(token)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("credential not saved: %s", type(exc).__name__)
                        self._pairing["status"] = "expired"
                        self._error = "Windows did not let AgentDesk AI save the pairing. Show a new code and try again."
                        return
                    self._pairing = None
                    self._stopped = False
                    self._phone_at = _now()
                    self._close()
                    self._open()
                    log_event("remote_paired")
                    return
                self._pairing["status"] = got.get("status", "pending")
                if self._pairing["status"] in ("expired", "rejected"):
                    return

    # ---------------------------------------------------------------- the socket
    def _open(self) -> None:
        if self._thread and self._thread.is_alive() and not self._quit.is_set():
            return
        self._quit = threading.Event()
        self._thread = threading.Thread(target=self._loop, args=(self._quit,), name="remote-link", daemon=True)
        self._thread.start()

    def _close(self) -> None:
        self._quit.set()
        self._connected = False
        socket, self._socket = self._socket, None
        if socket is not None:
            threading.Thread(target=self._quiet_close, args=(socket,), daemon=True).start()

    @staticmethod
    def _quiet_close(socket: Any) -> None:
        try:
            socket.close()
        except Exception:  # noqa: BLE001
            pass

    def _loop(self, quit_: threading.Event) -> None:
        from websockets.exceptions import InvalidStatus
        from websockets.sync.client import connect
        wait = 1.0
        while not quit_.is_set():
            try:
                device_id, token = self._device()
                url = f"{self._server().ws_url}/ws/{device_id}?client=desktop&device_token={token}"
                with connect(url, open_timeout=30, close_timeout=2, max_size=4 * 1024 * 1024) as socket:
                    with self._lock:
                        if quit_.is_set():
                            return
                        self._socket, self._connected, self._error = socket, True, None
                    wait = 1.0
                    self._listen(socket, quit_)
            except RemoteError:
                return                                   # unpaired meanwhile
            except InvalidStatus as exc:
                if exc.response.status_code in (401, 403):
                    self._removed(quit_)
                    return
                self._lost(quit_, "The phone server is starting up or is down. Trying again…")
            except Exception as exc:  # noqa: BLE001 - any network problem: wait and try again
                log.info("remote link dropped: %s", type(exc).__name__)   # never the text: it can hold the address with the credential
                self._lost(quit_, "No connection to the phone server. Trying again…")
            quit_.wait(wait)
            wait = min(wait * 2, 30.0)

    def _lost(self, quit_: threading.Event, message: str) -> None:
        with self._lock:
            if not quit_.is_set():
                self._socket, self._connected, self._error = None, False, message

    def _removed(self, quit_: threading.Event) -> None:
        with self._lock:
            if quit_.is_set():
                return
            self._cancel_all()
            self.store.set_credential(None)
            self._socket, self._connected = None, False
            self._error = "This PC was removed from the phone. Sign in and scan a new code to connect again."
            quit_.set()

    def _listen(self, socket: Any, quit_: threading.Event) -> None:
        beat = 0.0
        while not quit_.is_set():
            if time.monotonic() - beat >= HEARTBEAT:
                socket.send(json.dumps({"type": "heartbeat", "payload": {}}))
                beat = time.monotonic()
            try:
                raw = socket.recv(timeout=5)
            except TimeoutError:
                continue
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if isinstance(message, dict):
                self._on_message(message)

    def _on_message(self, message: dict[str, Any]) -> None:
        kind, payload = message.get("type"), message.get("payload") or {}
        if kind == "peer.connected" and payload.get("client") == "mobile":
            self._phone_at = _now()
        elif kind == "agent.stop":
            self._stopped = True
            self._cancel_all()
            self._in_background(lambda: tools.emergency(True))
            log_event("remote_emergency_stop")
        elif kind == "agent.resume":
            self.resume()
        elif kind == "remote_desktop.start" and payload.get("session_id"):
            self._in_background(lambda: self._server().call("POST", "/remote/disconnect", device=self._device(), json={
                "session_id": payload["session_id"], "reason": "The live screen is not available with AgentDesk AI yet."}))
        elif kind == "task.execute" and isinstance(payload.get("command_id"), int):
            command_id = payload["command_id"]
            if command_id in self._handled:
                return                                   # the server sends waiting tasks again after a reconnect
            self._handled.append(command_id)
            self._phone_at = _now()
            threading.Thread(target=self._execute, args=(command_id, payload), name="remote-job", daemon=True).start()

    def _in_background(self, work) -> None:
        def go() -> None:
            try:
                work()
            except RemoteError as exc:
                log.info("remote call failed: %s", exc.message)
        threading.Thread(target=go, daemon=True).start()

    # ---------------------------------------------------------------- commands
    def _cancel_all(self) -> int:
        for stop in list(self._running.values()):
            stop.set()
        return len(self._running)

    def _report(self, command_id: int, status: str, output: str = "") -> dict[str, Any]:
        """Tell the server; a dropped connection is retried, because a result must not get lost."""
        for pause in (0, 1, 3, 8, 20, None):
            try:
                return self._server().call("PUT", f"/commands/{command_id}/status", device=self._device(), json={"status": status, "output": output})
            except RemoteError as exc:
                if exc.status not in (0, 502, 503, 504) or pause is None:
                    log.warning("remote result not delivered (%s)", exc.status)
                    return {}
                time.sleep(pause)
        return {}

    def _execute(self, command_id: int, payload: dict[str, Any]) -> None:
        text = str(payload.get("command_text") or "").strip()
        plan = payload.get("execution_plan") if isinstance(payload.get("execution_plan"), dict) else {}
        if plan.get("auto_screenshot"):
            self._report(command_id, "cancelled")            # the server's own follow-up picture, not something the user asked for
            return
        step = plan.get("agent_type") != "agent_x" and tools.handles(plan)
        if (step and not self._tools_allowed()) or not text:
            self._report(command_id, "failed", NOT_HERE)
            return
        if not step and STOP.match(text):
            count = self._cancel_all()
            self._report(command_id, "completed", "Rok diya." if count else "Abhi kuch nahi chal raha tha.")
            return
        if self._stopped:
            self._report(command_id, "cancelled", "Emergency Stop is on. Press Resume on the Remote page of AgentDesk AI to run commands again.")
            return
        stop = threading.Event()
        with self._lock:
            self._running[command_id] = stop
        entry, extra = {"command": text[:200], "status": "running", "at": _now()}, {}
        self._recent.appendleft(entry)
        try:
            with self._slots:
                if stop.is_set():
                    status, output = "cancelled", "Rok diya."
                elif "already" in str(self._report(command_id, "running").get("message", "")):
                    entry["status"] = "cancelled"       # cancelled on the phone before it got here
                    return
                else:
                    log_event("remote_command", detail=str(command_id))    # the words themselves stay in the task history only
                    if step:
                        status, output, extra = tools.run(command_id, plan, self._url(), self._user)
                    else:
                        status, output = jobs.run(text, lambda s, d, w: self._ask_phone(command_id, s, d, w), stop)
        except Exception:  # noqa: BLE001 - the phone must get an answer whatever happens
            log.exception("remote command failed")
            status, output = "failed", "Something went wrong on the PC. Please try again."
        finally:
            with self._lock:
                self._running.pop(command_id, None)
        if stop.is_set() and step:
            status = "cancelled"
        entry["status"] = status
        self._report(command_id, status, output)
        if extra.get("file_id"):
            self._tell({"type": "task.result", "task_id": str(command_id), "payload": {"command_id": command_id, "status": status, "output": output, **extra}})

    def _tell(self, message: dict[str, Any]) -> None:
        """One message over the open socket (a sent file's id travels this way)."""
        socket = self._socket
        try:
            if socket is not None:
                socket.send(json.dumps(message))
        except Exception as exc:  # noqa: BLE001
            log.warning("remote message not sent: %s", type(exc).__name__)

    def _ask_phone(self, command_id: int, summary: str, command: str, still_waiting) -> str:
        """Show the approval question on the phone and wait. Silence or a lost connection is never a yes."""
        try:
            asked = self._server().call("POST", f"/commands/{command_id}/external-permission", device=self._device(),
                                        json={"app": "AgentDesk AI", "action": summary[:80], "detail": f"“{command[:200]}”" + (f" ({summary})" if len(summary) > 80 else "")})
        except RemoteError as exc:
            log.warning("approval question not sent (%s)", exc.status)
            return "no" if not self._wait_on_screen(still_waiting) else "elsewhere"
        while still_waiting():
            time.sleep(1.2)
            try:
                status = self._server().call("GET", f"/permissions/requests/{asked['request_id']}", device=self._device()).get("status")
            except RemoteError:
                continue
            if status in APPROVED:
                return "yes"
            if status != "pending":
                return "no"
        return "elsewhere"

    @staticmethod
    def _wait_on_screen(still_waiting, seconds: float = 120) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if not still_waiting():
                return True
            time.sleep(1)
        return False


_link: RemoteLink | None = None
_link_lock = threading.Lock()


def get_link() -> RemoteLink:
    global _link
    with _link_lock:
        if _link is None:
            from ..config import get_settings
            _link = RemoteLink(default_url=get_settings().remote_server_url)
        return _link
