"""Remote (phone app): sign-in, pairing, what may run, approvals on the phone. The phone server is a fake; no network is used."""
import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.remote import jobs, link as link_mod
from app.remote.link import RemoteLink
from app.remote.server import PhoneServer, RemoteError, clean_url
from app.remote.store import RemoteStore


class Keyring:
    def __init__(self):
        self.data = {}

    def get_password(self, service, name):
        return self.data.get((service, name))

    def set_password(self, service, name, value):
        self.data[(service, name)] = value

    def delete_password(self, service, name):
        del self.data[(service, name)]


class FakeServer:
    """Answers like the NeuroDesk backend and remembers what it was told."""

    def __init__(self):
        self.calls, self.reports, self.answer, self.approve = [], [], "pending", False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, body = request.url.path, request.content.decode()
        self.calls.append((request.method, path, dict(request.headers)))
        if path == "/auth/login":
            ok = "password=right" in body
            return httpx.Response(200 if ok else 401, json={"access_token": "jwt"} if ok else {"detail": "Incorrect email or password"})
        if path == "/devices/register":
            return httpx.Response(200, json={"id": 7})
        if path == "/pairing/requests":
            return httpx.Response(201, json={"pairing_id": "p1", "code": "c1", "short_code": "AB12-CD34", "expires_at": "2099-01-01T00:00:00Z"})
        if path == "/pairing/requests/p1":
            return httpx.Response(200, json={"status": "delivered", "device_token": "ndt_secret"} if self.approve else {"status": "pending"})
        if path.endswith("/external-permission"):
            return httpx.Response(200, json={"request_id": 5})
        if path == "/permissions/requests/5":
            return httpx.Response(200, json={"status": self.answer})
        if path.endswith("/status"):
            self.reports.append(json.loads(body))
            return httpx.Response(200, json={"message": "Status updated"})
        return httpx.Response(200, json={})


@pytest.fixture
def remote(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENTDESK_TOKEN_FILE", str(tmp_path / "api_token"))
    fake = FakeServer()
    monkeypatch.setattr(link_mod, "PhoneServer", lambda url: PhoneServer(url, transport=httpx.MockTransport(fake)))
    made = RemoteLink(RemoteStore(Keyring()), default_url="http://127.0.0.1:8001")
    monkeypatch.setattr(made, "_open", lambda: None)
    monkeypatch.setattr(link_mod, "_link", made)
    monkeypatch.setattr(link_mod.tools, "emergency", lambda stop: None)
    made.fake = fake
    yield made
    made.shutdown()


@pytest.mark.parametrize("url", ["http://example.com", "ftp://127.0.0.1", "https://user:pw@example.com", "", "https://"])
def test_server_address_must_be_safe(url):
    with pytest.raises(RemoteError):
        clean_url(url)


def test_server_address_allows_https_and_this_pc():
    assert clean_url(" https://phone.example.com/ ") == "https://phone.example.com"
    assert PhoneServer("http://127.0.0.1:8001").ws_url == "ws://127.0.0.1:8001"


def test_off_until_the_user_turns_it_on(remote):
    state = remote.status()
    assert state["enabled"] is False and state["paired"] is False and state["pairing"] is None


def test_login_shows_a_code_and_keeps_no_secret_on_disk(remote):
    with TestClient(app) as client:
        res = client.post("/remote/login", json={"email": "Me@Example.com", "password": "right"})
    assert res.status_code == 200
    pairing = res.json()["pairing"]
    assert pairing["short_code"] == "AB12-CD34"
    assert json.loads(pairing["qr"]) == {"v": 2, "server_url": "http://127.0.0.1:8001", "pairing_id": "p1", "code": "c1"}
    saved = remote.store.path.read_text()
    assert "right" not in saved and "jwt" not in saved and "me@example.com" in saved
    assert remote.store.credential("account") == "jwt"


def test_wrong_password_is_not_reported_as_a_missing_local_token(remote):
    with TestClient(app) as client:
        res = client.post("/remote/login", json={"email": "me@example.com", "password": "wrong"})
    assert res.status_code == 400 and "Incorrect" in res.json()["detail"]


def test_credential_goes_to_the_credential_manager_after_approval(remote):
    remote.login("me@example.com", "right")
    remote.fake.approve = True
    end = time.time() + 6
    while not remote.status()["paired"] and time.time() < end:
        time.sleep(0.1)
    assert remote.status()["paired"] and remote.store.credential() == "ndt_secret"
    assert "ndt_" not in remote.store.path.read_text()
    remote.disconnect()
    assert remote.store.credential() is None and remote.store.credential("account") is None and remote.status()["enabled"] is False
    assert any(path == "/devices/7/revoke" for _, path, _ in remote.fake.calls)


def _paired(remote):
    remote.store.set_credential("ndt_secret")
    remote._state.update(device_id=7, enabled=True)


def test_command_runs_through_agent_x_and_the_answer_goes_back(remote, monkeypatch):
    _paired(remote)
    monkeypatch.setattr(jobs, "run", lambda text, ask, stop, started=None: ("completed", f"did {text}"))
    remote._execute(3, {"command_text": "open notepad", "execution_plan": {"agent_type": "agent_x"}})
    assert remote.fake.reports == [{"status": "running", "output": ""}, {"status": "completed", "output": "did open notepad"}]
    assert remote.status()["recent"][0]["status"] == "completed"


@pytest.mark.parametrize("plan", [{"agent_type": "terminal_op"}, {"agent_type": "file_op"}, {"powershell_command": "Get-Date"}])
def test_ready_made_steps_are_refused_from_a_server_elsewhere(remote, monkeypatch, plan):
    _paired(remote)
    remote._state["server_url"] = "https://phone.example.com"
    monkeypatch.setattr(link_mod.tools, "run", lambda *a, **k: pytest.fail("must not run"))
    monkeypatch.setattr(jobs, "run", lambda *a, **k: pytest.fail("must not run"))
    remote._execute(4, {"command_text": "anything", "execution_plan": plan})
    assert remote.fake.reports[-1]["status"] == "failed"


def test_the_servers_follow_up_screenshot_is_ignored(remote, monkeypatch):
    _paired(remote)
    monkeypatch.setattr(jobs, "run", lambda *a, **k: pytest.fail("must not run"))
    remote._execute(4, {"command_text": "Screenshot of the result", "execution_plan": {"auto_screenshot": True, "agent_type": "powershell"}})
    assert remote.fake.reports == [{"status": "cancelled", "output": ""}]


def test_tool_screen_steps_go_to_the_helper_and_keep_their_whole_answer(remote, monkeypatch):
    _paired(remote)
    sent = {}
    answer = json.dumps({"ok": True, "items": ["x" * 50_000]})
    monkeypatch.setattr(link_mod.tools, "_post", lambda path, body, timeout: sent.update(path=path, body=body) or httpx.Response(200, text=answer))
    remote._execute(8, {"command_text": "Open Downloads", "execution_plan": {"agent_type": "file_op", "op": "list_directory", "args": {"path": "D:\\"}}})
    assert sent["path"] == "/files/op" and sent["body"]["op"] == "list_directory"
    assert remote.fake.reports[-1] == {"status": "completed", "output": answer}


def test_quick_action_target_is_never_part_of_the_script(monkeypatch):
    seen = {}

    class Done:
        returncode, stdout, stderr = 0, "ok", ""

    monkeypatch.setattr(link_mod.tools.subprocess, "run", lambda args, **kw: seen.update(args=args, env=kw["env"]) or Done())
    evil = 'notepad"; Remove-Item C:/'
    assert link_mod.tools._quick("open_app", {"target": evil}) == ("completed", "ok")
    assert "Remove-Item" not in " ".join(seen["args"]) and seen["env"]["AD_TARGET"] == evil


def test_emergency_stop_refuses_new_commands_until_resume(remote, monkeypatch):
    _paired(remote)
    monkeypatch.setattr(jobs, "run", lambda *a, **k: ("completed", "ok"))
    running = remote._running[1] = threading.Event()
    remote._on_message({"type": "agent.stop"})
    assert running.is_set()
    remote._execute(5, {"command_text": "open notepad"})
    assert remote.fake.reports[-1]["status"] == "cancelled"
    remote.resume()
    remote._execute(6, {"command_text": "open notepad"})
    assert remote.fake.reports[-1]["status"] == "completed"


def test_same_command_is_not_run_twice(remote, monkeypatch):
    ran = []
    monkeypatch.setattr(remote, "_execute", lambda i, p: ran.append(i))
    for _ in range(2):
        remote._on_message({"type": "task.execute", "payload": {"command_id": 9, "command_text": "x"}})
    time.sleep(0.2)
    assert ran == [9]


@pytest.mark.parametrize("answer,expected", [("allowed_once", "yes"), ("denied", "no"), ("expired", "no")])
def test_only_a_clear_yes_from_the_phone_approves(remote, answer, expected):
    _paired(remote)
    remote.fake.answer = answer
    assert remote._ask_phone(1, "device control: shutdown", "shutdown pc", lambda: True) == expected


def test_risky_command_waits_and_a_no_changes_nothing(monkeypatch):
    asked = []
    monkeypatch.setattr(jobs, "_start", lambda text: ["t1"])
    state = {"status": "awaiting_approval"}
    monkeypatch.setattr(jobs, "_task", lambda i: {"id": i, "command": "shutdown pc", "plan_note": None, "error": None, **state,
                                                 "actions": [{"id": "a1", "status": "pending", "tool_name": "device_control", "args": {"action": "shutdown"}}]})
    monkeypatch.setattr(jobs, "_approve", lambda *a: pytest.fail("must not approve"))
    monkeypatch.setattr(jobs, "cancel", lambda i: state.update(status="cancelled"))
    status, _ = jobs.run("shutdown pc", lambda s, d, w: asked.append(s) or "no", threading.Event())
    assert status == "cancelled" and asked == ["device control: shutdown"]


def test_status_needs_the_local_token(remote, monkeypatch):
    import app.main as main
    monkeypatch.setattr(main, "get_api_token", lambda: "x" * 40)
    with TestClient(app) as client:
        assert client.get("/remote/status").status_code == 401
