"""Run one command from the phone with Agent X and turn the outcome into a message for the phone.

The command goes through the same door as one typed on the page (POST /tasks): same agents, same risk rules, same history. A risky
step is not run until the user says yes, either on the phone (ask_phone) or on this PC's screen, whichever comes first.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any, Callable

from fastapi import HTTPException, Response

from ..database import SessionLocal
from ..models import ActionStatus, TaskStatus

log = logging.getLogger(__name__)
_THIS_PROFILE = re.compile(r"\s+(?:on|in) this (?:browser |chrome )?profile\s*$", re.I)   # the app's own suggestion buttons end like this
BUSY = {TaskStatus.CREATED, TaskStatus.PLANNED, TaskStatus.APPROVED, TaskStatus.EXECUTING}
MAX_SECONDS = 30 * 60
QUESTION_SECONDS = 600
_SHOWN_ARGS = ("action", "path", "source", "destination", "folder_path", "app_name", "target_window", "url", "query", "to", "subject",
               "new_name", "package_id", "contact", "text", "command", "value")

# ask_phone(summary, detail, still_waiting) -> "yes" | "no" | "elsewhere" (answered on the PC's own screen meanwhile)
AskPhone = Callable[[str, str, Callable[[], bool]], str]


class Question:
    """The task whose question ("which folder?") the phone is looking at; the next message answers it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._task_id: str | None = None
        self._at = 0.0

    def set(self, task_id: str | None) -> None:
        with self._lock:
            self._task_id, self._at = task_id, time.monotonic()

    def take(self) -> str | None:
        with self._lock:
            task_id, self._task_id = self._task_id, None
            return task_id if task_id and time.monotonic() - self._at < QUESTION_SECONDS else None


question = Question()


def _task(task_id: str) -> dict[str, Any]:
    from ..orchestration import executor
    with SessionLocal() as db:
        return executor.task_out(executor._get_task(db, task_id)).model_dump(mode="json")


def _start(text: str) -> list[str]:
    """Create the task(s) for this message; a message after a question is the answer to it."""
    from ..main import create_task, reply_task
    from ..schemas import TaskCreate, TaskReply
    text = _THIS_PROFILE.sub("", text).strip() or text
    with SessionLocal() as db:
        asked = question.take()
        if asked:
            try:
                return [reply_task(asked, TaskReply(message=text), db).id]
            except HTTPException:
                pass    # the question was answered or closed on the PC: this is a new command
        response = Response()
        first = create_task(TaskCreate(command=text), response, background=True, db=db)
        return [i for i in response.headers.get("X-Subtasks", "").split(",") if i] or [first.id]


def describe(action: dict[str, Any]) -> str:
    """"device control: shutdown": what exactly the user says yes to."""
    args = action.get("args") or {}
    shown = ", ".join(str(args[k])[:120] if k == "action" else f"{k.replace('_', ' ')} {str(args[k])[:120]}" for k in _SHOWN_ARGS if args.get(k) not in (None, ""))
    name = str(action.get("tool_name") or "action").replace("_", " ")
    return f"{name}: {shown}" if shown else name


def reply_text(task: dict[str, Any]) -> str:
    from ..voice import responses
    from ..voice.langdetect import reply_language
    status, note = task.get("status"), str(task.get("plan_note") or "").strip()
    if status == TaskStatus.AWAITING_INPUT and note:
        return note                      # the whole question, with its numbered choices
    if status == TaskStatus.COMPLETED and not task.get("actions") and note:
        return note                      # an answer: all of it, a phone screen can be scrolled
    line = responses.line_for_task(task, reply_language(str(task.get("command") or ""), "auto"))
    if status == TaskStatus.FAILED and task.get("error") and str(task["error"]) not in line:
        line = f"{line}\n{task['error']}"
    return line


def _approve(task_id: str, action_ids: list[str]) -> None:
    from ..main import run_task
    from ..orchestration import executor
    with SessionLocal() as db:
        if executor.approve_task(db, task_id, action_ids).status == TaskStatus.APPROVED:
            run_task(task_id, db)


def cancel(task_id: str) -> None:
    from ..main import _registry
    from ..orchestration import executor
    with SessionLocal() as db:
        try:
            executor.cancel_task(db, task_id, _registry())
        except KeyError:
            pass


def _finish(task_id: str, ask_phone: AskPhone, stop: threading.Event) -> dict[str, Any]:
    """Follow one task to its end, asking for approval when it needs one."""
    deadline = time.monotonic() + MAX_SECONDS
    while True:
        task = _task(task_id)
        if stop.is_set() and task["status"] in BUSY | {TaskStatus.AWAITING_APPROVAL}:
            cancel(task_id)
            return _task(task_id)
        if task["status"] == TaskStatus.AWAITING_APPROVAL:
            pending = [a for a in task["actions"] if a["status"] == ActionStatus.PENDING]

            def still_waiting() -> bool:
                return not stop.is_set() and _task(task_id)["status"] == TaskStatus.AWAITING_APPROVAL

            answer = ask_phone("; ".join(describe(a) for a in pending), task["command"], still_waiting)
            if answer == "yes" and still_waiting():
                try:
                    _approve(task_id, [a["id"] for a in pending])
                except (HTTPException, ValueError):
                    pass        # answered on the PC in the same moment; the loop reads what came of it
            elif answer == "no" and still_waiting():
                cancel(task_id)
            continue
        if task["status"] not in BUSY:
            return task
        if time.monotonic() > deadline:
            cancel(task_id)
            return _task(task_id)
        time.sleep(0.3)


def run(text: str, ask_phone: AskPhone, stop: threading.Event, started: Callable[[list[str]], None] = lambda ids: None) -> tuple[str, str]:
    """(status for the server, text for the phone)."""
    try:
        ids = _start(text[:2000])
    except HTTPException as exc:
        return "failed", str(exc.detail)
    started(ids)
    done = [_finish(i, ask_phone, stop) for i in ids]
    asking = next((t for t in done if t["status"] == TaskStatus.AWAITING_INPUT), None)
    if asking:
        question.set(asking["id"])
    statuses = {t["status"] for t in done}
    output = "\n".join(reply_text(t) for t in done)
    if statuses <= {TaskStatus.COMPLETED, TaskStatus.AWAITING_INPUT}:
        return "completed", output
    return ("cancelled" if statuses <= {TaskStatus.CANCELLED, TaskStatus.REJECTED} else "failed"), output
