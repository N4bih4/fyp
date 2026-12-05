"""'open quiz 1' in any spelling opens the file called quiz 1; without one, the file whose name contains quiz 1."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.tools.filesystem import _contains_name, _fuzzy_find_path, find_path_candidates
from app.orchestration import local_agent


def _make(tmp_path: Path, *names: str) -> dict[str, Path]:
    made = {}
    for rel in names:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x")
        made[rel] = p
    return made


PC = ("AI-Driven/labs/quiz1.pdf", "AI-Driven/quiz/quiz1.jpeg", "IS/lec/IS F26 Quiz 1.docx", "IS/lec/Quiz 10.docx")


@pytest.mark.parametrize("spoken", ["quiz one", "quiz 1", "quiz1", "Quiz1", "QUIZ 1", "quiz_1", "quiz-1", "quiz 01"])
def test_every_spelling_opens_the_file_called_quiz_1(tmp_path, spoken):
    made = _make(tmp_path, *PC)
    found = find_path_candidates(spoken, [tmp_path], is_dir_only=False)
    assert found["named"][0] == str(made["AI-Driven/labs/quiz1.pdf"])          # the paper before its photo
    assert str(made["IS/lec/Quiz 10.docx"]) not in found["named"]
    assert _fuzzy_find_path(spoken, [tmp_path], is_dir_only=False) == made["AI-Driven/labs/quiz1.pdf"]


def test_without_a_file_called_quiz_1_the_related_one_is_opened(tmp_path):
    made = _make(tmp_path, "IS/lec/IS F26 Quiz 1.docx", "IS/lec/Quiz 10.docx", "IS/lec/Quiz 2.docx")
    found = find_path_candidates("quiz one", [tmp_path], is_dir_only=False)
    assert found["named"] == [str(made["IS/lec/IS F26 Quiz 1.docx"])]
    assert _fuzzy_find_path("quiz one", [tmp_path], is_dir_only=False) == made["IS/lec/IS F26 Quiz 1.docx"]


def test_quiz_one_never_matches_quiz_ten():
    assert _contains_name("quiz1", "isf26quiz1docx")
    assert not _contains_name("quiz1", "quiz10docx")
    assert _contains_name("quiz1", "quiz10quiz1")


def test_files_and_folders_together(tmp_path):
    made = _make(tmp_path, "Quiz 1/notes.txt", "other/quiz1.pdf")
    found = find_path_candidates("quiz one", [tmp_path], is_dir_only=None)
    assert set(found["named"]) == {str(tmp_path / "Quiz 1"), str(made["other/quiz1.pdf"])}


class _Tool:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = 0

    def validate_args(self, args):
        return args

    def execute(self, args):
        self.calls += 1
        return SimpleNamespace(success=True, output=self.outputs.pop(0))


def _registry(tool):
    return SimpleNamespace(get=lambda name: tool, ctx=SimpleNamespace(allowed_directories=[], discovery_directories=[]))


def _task():
    return SimpleNamespace(agent_state_json=None, status=None, plan_note=None)


PDF, JPEG, DOCX = r"E:\7th sem\AI-Driven\labs\quiz1.pdf", r"E:\7th sem\AI-Driven\quiz\quiz1.jpeg", r"E:\7th sem\IS\lec\IS F26 Quiz 1.docx"


def test_open_quiz_one_file_opens_without_a_question():
    tool = _Tool([{"candidates": [PDF, JPEG], "named": [PDF, JPEG], "confident": False, "exact": True, "truncated": False}])
    plan = local_agent._resolve(_task(), {"op": "open", "kind": "file", "source": "quiz one"}, _registry(tool))
    assert plan.actions[0].tool == "open_file"
    assert plan.actions[0].args == {"path": PDF}
    assert JPEG in plan.note


def test_only_a_related_file_is_opened_too():
    tool = _Tool([{"candidates": [DOCX], "named": [DOCX], "confident": False, "exact": False, "truncated": False}])
    plan = local_agent._resolve(_task(), {"op": "open", "kind": "file", "source": "quiz one"}, _registry(tool))
    assert plan.actions[0].args == {"path": DOCX}


def test_look_alike_names_only_still_ask(monkeypatch):
    tool = _Tool([{"candidates": [r"E:\a\Quiz 2.docx", r"E:\b\Quiz 3.docx"], "named": [], "confident": False, "exact": False, "truncated": False}])
    monkeypatch.setattr(local_agent, "_ask", lambda task, intent, note: ("ask", note))
    kind, note = local_agent._resolve(_task(), {"op": "open", "kind": "file", "source": "quiz one"}, _registry(tool))
    assert kind == "ask" and "Kaunsa path" in note


def test_an_unfinished_empty_search_is_tried_again_before_not_found():
    tool = _Tool([{"candidates": [], "truncated": True},
                  {"candidates": [PDF], "named": [PDF], "confident": True, "exact": True, "truncated": False}])
    plan = local_agent._resolve(_task(), {"op": "open", "kind": "file", "source": "quiz one"}, _registry(tool))
    assert tool.calls == 2
    assert plan.actions[0].args == {"path": PDF}


def test_open_quiz_1_without_the_word_file_opens_the_file(tmp_path, monkeypatch):
    from app.tools import apps
    from app.tools.base import ToolContext

    made = _make(tmp_path, "labs/quiz1.pdf", "labs/quiz1.exe")
    tool = apps.OpenApplicationTool(ToolContext(allowed_directories=[tmp_path], discovery_directories=[tmp_path]))
    opened = []
    monkeypatch.setattr(tool, "_find_executable", lambda app: None)
    monkeypatch.setattr(tool, "_activate_running_app", lambda app: None)
    monkeypatch.setattr(apps._platform, "open_path_with_os", opened.append)
    result = tool.execute(tool.args_schema(app_name="quiz 1"))
    assert result.success and opened == [str(made["labs/quiz1.pdf"])]      # never the .exe
