"""'close calculator' with two Calculator windows open closes both; windows with different titles are still a question."""
import sys
import types

from app.tools.desktop import DesktopControlArgs, DesktopControlTool


def _fake(monkeypatch, titles):
    windows = [types.SimpleNamespace(title=t, _hWnd=100 + i) for i, t in enumerate(titles)]
    mod = types.ModuleType("pyautogui")
    mod.FAILSAFE = True
    mod.getAllWindows = lambda: list(windows)
    mod.getActiveWindow = lambda: windows[-1]
    mod.hotkey = lambda *a, **k: None
    monkeypatch.setitem(sys.modules, "pyautogui", mod)
    closed = []
    monkeypatch.setattr(DesktopControlTool, "_request_window_close", staticmethod(lambda w: closed.append(w._hWnd) or True))
    monkeypatch.setattr(DesktopControlTool, "_wait_until_closed", classmethod(lambda cls, w, t, p, s, step=0.25: False))
    monkeypatch.setattr(DesktopControlTool, "_window_metadata", staticmethod(lambda w: {"pid": 1, "process": "calc.exe"}))
    return closed


def _close(title):
    return DesktopControlArgs(target_window=title, steps=[{"action": "close_window"}])


def test_two_calculator_windows_are_both_closed(monkeypatch, ctx):
    closed = _fake(monkeypatch, ["Calculator", "AgentDesk AI - Google Chrome", "Calculator"])
    result = DesktopControlTool(ctx).execute(_close("Calculator"))
    assert result.success, result.error
    assert closed == [100, 102]
    assert [s["hwnd"] for s in result.output["completed_steps"]] == [100, 102]


def test_one_window_still_closes_just_that_one(monkeypatch, ctx):
    closed = _fake(monkeypatch, ["Calculator", "Untitled - Notepad"])
    assert DesktopControlTool(ctx).execute(_close("Calculator")).success
    assert closed == [100]


def test_different_titles_are_still_a_question(monkeypatch, ctx):
    closed = _fake(monkeypatch, ["a.txt - Notepad", "b.txt - Notepad", "Claude"])
    result = DesktopControlTool(ctx).execute(_close("Notepad"))
    assert result.success is False and closed == []
