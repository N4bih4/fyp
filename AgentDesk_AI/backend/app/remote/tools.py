"""The phone app's tool screens (Files, Apps, Terminal, Browser) and its quick actions.

A tool screen does not send words: the phone server sends a finished step ("list this folder"). It has already been through the
server's permission rules, which ask on the phone where needed. The step is done by the phone_tools helper, a separate local program
started here on first use. Only steps from a phone server on this same PC are accepted, unless REMOTE_TOOLS=on.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from ..runtime import resource_root
from .server import RemoteError

log = logging.getLogger(__name__)
URL = "http://127.0.0.1:8002"
# kind of step -> (address in the helper, longest time it may take)
STEPS = {"file_op": ("/files/op", 1200), "app_op": ("/apps/op", 120), "terminal_op": ("/terminal/op", 3900),
         "browser_op": ("/browser/op", 180), "browser_mail": ("/mail/request", 150), "dev_app": ("/dev/run", 2100)}
QUICK = {"powershell", "open_app", "close_app", "browser_open", "media_action", "file_send"}
_MEDIA = {"play_pause": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2, "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}
_start_lock = threading.Lock()
_process: subprocess.Popen | None = None


def handles(plan: dict[str, Any]) -> bool:
    kind = plan.get("agent_type")
    return kind in STEPS or kind in QUICK or bool(plan.get("powershell_command"))


def _folder() -> Path:
    return Path(os.environ.get("AGENTDESK_PHONE_TOOLS") or resource_root() / "phone_tools")


def _key() -> str:
    base = os.environ.get("LOCALAPPDATA")
    try:
        return ((Path(base) if base else Path.home()) / "NeuroDesk" / "agent.key").read_text(encoding="ascii").strip()
    except OSError:
        return ""


def _alive() -> bool:
    try:
        return httpx.get(URL + "/", timeout=4, trust_env=False).status_code == 200
    except httpx.HTTPError:
        return False


def ensure_running(wait: float = 40.0) -> None:
    """Start the helper unless it already answers."""
    global _process
    with _start_lock:
        if _alive():
            return
        script = _folder() / "run_agent.py"
        if not script.is_file():
            raise RemoteError("The phone_tools folder is missing, so this screen cannot work.")
        if _process is None or _process.poll() is not None:
            _process = subprocess.Popen([sys.executable, str(script)], cwd=str(script.parent), stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if _alive():
                return
            if _process.poll() is not None:
                break
            time.sleep(0.4)
        log.warning("phone_tools did not start (exit %s)", _process.poll())
        raise RemoteError("The helper for this screen did not start. Restart AgentDesk AI and try again.")


def stop_helper() -> None:
    global _process
    process, _process = _process, None
    if process is not None and process.poll() is None:
        process.terminate()


def _post(path: str, body: dict[str, Any], timeout: float) -> httpx.Response:
    ensure_running()
    return httpx.post(URL + path, json=body, headers={"X-NeuroDesk-Key": _key()}, timeout=timeout, trust_env=False)


def emergency(stop: bool) -> None:
    """Emergency Stop / Resume also reaches the helper, if it is running."""
    if not _alive():
        return
    try:
        _post("/agent/stop" if stop else "/agent/resume", {}, 5)
    except (httpx.HTTPError, RemoteError):
        log.warning("phone_tools did not take the %s", "stop" if stop else "resume")


def _failed(message: str, code: str = "error") -> tuple[str, str]:
    return "failed", json.dumps({"ok": False, "code": code, "error": message})


def run(command_id: int, plan: dict[str, Any], server_url: str, user: str | None) -> tuple[str, str, dict[str, Any]]:
    """(status, output, extra result fields). Tool screens read the output as JSON, quick actions as plain text."""
    kind = str(plan.get("agent_type") or "powershell")
    if kind in STEPS:
        if kind == "file_op" and plan.get("op") == "send" and not user:
            return (*_failed("Sign in again on the Remote page of AgentDesk AI to send files to the phone."), {})
        path, limit = STEPS[kind]
        body = {k: plan.get(k) for k in ("op", "install_id", "app", "folder", "name", "prompt", "since", "resume") if plan.get(k) is not None}
        body |= {"args": plan.get("args") or {}, "command_id": command_id, "backend_url": server_url, "token": user or ""}
        try:
            res = _post(path, body, limit)
        except RemoteError as exc:
            return (*_failed(exc.message, "agent_unavailable"), {})
        except httpx.HTTPError:
            return (*_failed("The helper on the PC did not answer in time."), {})
        try:
            ok = res.status_code == 200 and res.json().get("ok") is True
        except ValueError:
            ok = False
        if res.status_code != 200:
            return (*_failed(f"The helper refused this step ({res.status_code})."), {})
        return ("completed" if ok else "failed"), res.text, {}
    steps = [x for x in plan.get("step_details") or [] if isinstance(x, dict)]
    if len(steps) > 1:
        return (*_several(command_id, steps), {})
    if kind == "file_send":
        return _send_file(str(plan.get("target") or ""), command_id, server_url, user)
    return (*_quick(kind, plan), {})


def _several(command_id: int, steps: list[dict[str, Any]]) -> tuple[str, str]:
    """A quick action made of several steps, done in order; it stops at the first one that fails."""
    keep = ("tool", "action", "target", "powershell_command", "requires_confirmation", "category", "risk_level")
    try:
        res = _post("/plan/execute", {"steps": [{k: s[k] for k in keep if s.get(k) is not None} for s in steps], "command_id": command_id, "stop_on_error": True}, 180)
        done = res.json() if res.status_code == 200 else {}
    except RemoteError as exc:
        return "failed", exc.message
    except (httpx.HTTPError, ValueError):
        return "failed", "The helper on the PC did not answer in time."
    lines = [str(s.get("output") or "").strip() or f"{s.get('action')} {s.get('target')}: {s.get('status')}" for s in done.get("steps") or []]
    return ("completed" if done.get("status") == "completed" else "failed"), "\n".join(lines) or "Nothing was done."


# ---------------------------------------------------------------- quick actions
def _quick(kind: str, plan: dict[str, Any]) -> tuple[str, str]:
    script, target = str(plan.get("powershell_command") or ""), str(plan.get("target") or "")
    env = {**os.environ, "AD_TARGET": target}      # the target is data: it never becomes part of the script text
    if not script:
        if kind == "media_action" and target in _MEDIA:
            script = ("$k = Add-Type -PassThru -Name K -Namespace M -MemberDefinition '[DllImport(\"user32.dll\")] public static extern void "
                      f"keybd_event(byte v, byte s, uint f, int e);'; $k::keybd_event({_MEDIA[target]},0,0,0); $k::keybd_event({_MEDIA[target]},0,2,0)")
        elif kind in ("open_app", "browser_open") and target:
            script = "Start-Process $env:AD_TARGET"
        elif kind == "close_app" and target:
            script = "Stop-Process -Name $env:AD_TARGET -Force -ErrorAction SilentlyContinue"
        else:
            return "failed", "This action is not available on this PC."
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, errors="replace", timeout=180,
                              stdin=subprocess.DEVNULL, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return "failed", "This took longer than 3 minutes and was stopped."
    except OSError:
        return "failed", "Windows PowerShell could not be started."
    return ("completed" if done.returncode == 0 else "failed"), (done.stdout + done.stderr).strip()


def _send_file(path: str, command_id: int, server_url: str, user: str | None) -> tuple[str, str, dict[str, Any]]:
    file = Path(path)
    if not user:
        return "failed", "Sign in again on the Remote page of AgentDesk AI to send files to the phone.", {}
    if not path or not file.is_file():
        return "failed", "That file is no longer there.", {}
    if file.stat().st_size > 100 * 1024 * 1024:
        return "failed", "Files over 100 MB cannot be sent to the phone.", {}
    try:
        with file.open("rb") as f:
            res = httpx.post(server_url + "/files/upload", headers={"Authorization": f"Bearer {user}"}, data={"command_id": str(command_id)},
                             files={"file": (file.name, f)}, timeout=600, trust_env=False)
        sent = res.json() if res.status_code == 200 else {}
    except (httpx.HTTPError, OSError, ValueError):
        sent = {}
    if not sent.get("file_id"):
        return "failed", "The file could not be sent.", {}
    return "completed", f"File ready to download: {file.name}", {"file_id": sent["file_id"], "file_name": file.name}
