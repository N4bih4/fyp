"""Groq first; when its limit is used up or the internet is gone, the local Ollama model takes over (against a fake Ollama server)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.ai.base import AIConfigError, AIError, AIRateLimitError
from app.ai.ollama_provider import local_backup
from app.ai.planner import get_provider
from app.ai.resilient_provider import ResilientProvider, _COOLDOWNS, _OUTAGES
from app.config import Settings
from app.models import TaskStatus
from app.orchestration import executor, planner_mode
from app.tools.base import ToolContext
from app.tools.registry import ToolRegistry

MODEL = "qwen3:4b"


class FakeOllama:
    def __init__(self):
        self.replies, self.requests = [], []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def _send(self, data):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())

            def do_GET(self):
                self._send({"models": [{"name": MODEL}]})

            def do_POST(self):
                fake.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self._send({"message": fake.replies.pop(0), "done_reason": "stop"})

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture()
def ollama():
    _COOLDOWNS.clear()
    _OUTAGES.clear()
    fake = FakeOllama()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()
    _COOLDOWNS.clear()
    _OUTAGES.clear()


class Cloud:
    name, _model, _api_key = "groq", "test", "ollama-backup-test"

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), 0

    def complete(self, messages, tools=None):
        self.calls += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _settings(url, **extra):
    return Settings(ai_provider="groq", groq_api_key="k", ollama_backup=True, ollama_url=url, ollama_model=MODEL, **extra)


def _network_error():
    class APIConnectionError(Exception):
        pass
    error = AIError("Could not reach Groq")
    error.__cause__ = APIConnectionError()
    return error


def _call(name, **args):
    return {"content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


MESSAGES = [{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}]


def test_groq_answers_while_it_has_quota(ollama):
    router = ResilientProvider(Cloud({"content": "cloud", "tool_calls": []}), None, local_backup(_settings(ollama.url)))
    assert router.complete(MESSAGES)["content"] == "cloud"
    assert ollama.requests == [] and router.notice is None


@pytest.mark.parametrize("failure", [AIRateLimitError("limit", 3600), _network_error()])
def test_limit_or_no_internet_switches_to_ollama_and_groq_is_not_retried(ollama, failure):
    ollama.replies = [{"content": "local"}, {"content": "local again"}]
    cloud = Cloud(failure)
    router = ResilientProvider(cloud, None, local_backup(_settings(ollama.url)), 45)
    assert router.complete(MESSAGES)["content"] == "local"
    assert MODEL in router.notice
    assert router.complete(MESSAGES)["content"] == "local again"
    assert cloud.calls == 1


def test_groq_is_used_again_after_the_limit_resets(ollama):
    ollama.replies = [{"content": "local"}]
    cloud = Cloud(AIRateLimitError("limit", 3600), {"content": "cloud", "tool_calls": []})
    router = ResilientProvider(cloud, None, local_backup(_settings(ollama.url)))
    assert router.complete(MESSAGES)["content"] == "local"
    _COOLDOWNS.clear()
    assert router.complete(MESSAGES)["content"] == "cloud"
    assert router.notice is None


def test_a_short_limit_is_waited_out(ollama, monkeypatch):
    waited = []

    def sleep(seconds):
        waited.append(seconds)
        _COOLDOWNS.clear()
    monkeypatch.setattr("app.ai.resilient_provider.time.sleep", sleep)
    cloud = Cloud(AIRateLimitError("limit", 20), {"content": "cloud", "tool_calls": []})
    assert ResilientProvider(cloud, None, local_backup(_settings(ollama.url)), 45).complete(MESSAGES)["content"] == "cloud"
    assert waited == [20] and ollama.requests == []


@pytest.mark.parametrize("failure", [AIConfigError("bad key"), AIError("Groq rejected the request: 413")])
def test_a_wrong_key_or_rejected_request_is_not_hidden(ollama, failure):
    with pytest.raises(type(failure)):
        ResilientProvider(Cloud(failure), None, local_backup(_settings(ollama.url))).complete(MESSAGES)
    assert ollama.requests == []


def test_without_ollama_the_limit_pauses_the_task_as_before():
    _COOLDOWNS.clear()
    with pytest.raises(AIRateLimitError):
        ResilientProvider(Cloud(AIRateLimitError("limit", 3600)), None, local_backup(_settings("http://127.0.0.1:9"))).complete(MESSAGES)
    _COOLDOWNS.clear()


def test_task_switches_in_the_middle_and_approval_still_applies(ollama, db, tmp_path):
    """Groq plans step 1, hits its limit, Ollama proposes step 2: it waits for approval, runs once, and the task finishes."""
    (tmp_path / "a.txt").write_text("x")
    registry = ToolRegistry(ToolContext(allowed_directories=[tmp_path]))
    settings = _settings(ollama.url)
    target = tmp_path / "FYP"
    step1 = {"content": "", "tool_calls": [{"id": "c1", "name": "list_folder", "arguments": {"path": str(tmp_path)},
                                            "raw_arguments": json.dumps({"path": str(tmp_path)})}]}
    router = ResilientProvider(Cloud(step1, AIRateLimitError("limit", 3600)), None, local_backup(settings))
    ollama.replies = [_call("create_folder", path=str(target)), {"content": "Ho gaya."}]
    task = executor.start_agent_task(db, executor.create_task(db, "make a folder called FYP"), registry, router, settings)
    assert task.status == TaskStatus.AWAITING_APPROVAL and not target.exists()
    assert MODEL in executor.task_out(task).provider_note
    executor.approve_task(db, task.id)
    task = executor.continue_agent_task(db, task.id, registry, router, settings)
    assert task.status == TaskStatus.COMPLETED and target.is_dir()
    assert [a.tool_name for a in task.actions] == ["list_folder", "create_folder"]
    assert [m["role"] for m in ollama.requests[0]["messages"]] == ["system", "user", "assistant", "tool"]


@pytest.mark.parametrize("mode", ["automatic", "explicit"])
def test_a_whole_command_reaches_ollama_when_groq_is_out(ollama, db, tmp_path, monkeypatch, mode):
    from app.preferences import get_preferences
    prefs = get_preferences(db)
    prefs.cloud_answers = True
    monkeypatch.setattr("app.preferences.get_preferences", lambda *_: prefs)
    monkeypatch.setattr(planner_mode, "_routing_blocked_until", 0.0)
    monkeypatch.setattr(planner_mode, "_cloud_outage", False)

    class Planner:
        def plan(self, _ctx):
            raise AIRateLimitError("limit", 3600)
    monkeypatch.setattr("app.nlu.planner.planner_from_settings", lambda *_: Planner())
    monkeypatch.setattr("app.ai.groq_provider.GroqProvider.complete", lambda *_a, **_k: (_ for _ in ()).throw(AIRateLimitError("limit", 3600)))
    registry = ToolRegistry(ToolContext(allowed_directories=[tmp_path]))
    ollama.replies = [_call("list_folder", path=str(tmp_path)), {"content": "Ho gaya."}]
    task = executor.start_task(db, "zara tashreeh karke manzar nama tayyar farmaiye", None, registry, _settings(ollama.url, ai_cloud_mode=mode))
    assert (task.status, task.plan_note) == (TaskStatus.COMPLETED, "Ho gaya.")
    assert MODEL in executor.task_out(task).provider_note


def test_backup_can_be_switched_off():
    assert get_provider(Settings(ai_provider="groq", groq_api_key="k", ollama_backup=False)).local is None
