"""Hands the phone's words to AgentDesk AI as they are.

NeuroDesk's server normally plans a request itself (with its own AI key) and sends the PC a ready-made script. AgentDesk AI has its
own brain, so for a PC that says it runs AgentDesk AI the words go straight to it. Other PCs are handled exactly as before.
The server's files are not changed: start_server.py calls install() after loading it.
"""
from fastapi import HTTPException

MARK = "AgentDesk AI"
PLAN = {"tool": "application", "action": "assistant", "agent_type": "agent_x", "summary": "AgentDesk AI", "screenshot_target": None}


def _is_agentdesk(db, device_id) -> bool:
    from app.database.models import Device

    device = db.query(Device).filter(Device.id == device_id).first() if device_id is not None else None
    return device is not None and MARK in (device.os or "")


def install() -> None:
    from app.api import commands, flows
    from app.database.db import SessionLocal
    from app.database.models import Device
    from app.services import conversation_service, selection_service, step_service
    from app.services.dispatch_service import create_and_dispatch

    original = commands._route_request

    async def route(db, user, device_id, text, source="", conversation_id=None, record=True, client_message_id=None, tz_offset_minutes=None):
        target = device_id
        if target is None:
            target, _question = selection_service.pick_device(db, user.id, commands._connected_pcs())
        owned = target is not None and db.query(Device.id).filter(Device.id == target, Device.user_id == user.id).first()
        if not owned or not _is_agentdesk(db, target):
            return await original(db, user, device_id, text, source, conversation_id, record, client_message_id, tz_offset_minutes)
        conv = None
        if conversation_id:
            conv = conversation_service.get_owned(db, user.id, conversation_id)
            if not conv:
                raise HTTPException(status_code=404, detail="Conversation not found")
            if client_message_id and record:  # the app sent the same message again: do not run it twice
                earlier = conversation_service.find_by_client_id(db, conv.id, client_message_id)
                if earlier is not None:
                    done = conversation_service.command_after(db, conv.id, earlier)
                    if done is None:
                        raise HTTPException(status_code=409, detail="This message is already being handled")
                    return done
            if record:
                message = conversation_service.add_message(db, conv, "user", text[:2000], meta={"source": source or "mobile"}, client_message_id=client_message_id)
                if conversation_service.set_provisional_title(conv, text):
                    db.commit()
                await conversation_service.push_message(db, user.id, message)
        command = await create_and_dispatch(db, user, target, text, {**PLAN, "target": text[:80]}, source=source or "mobile",
                                            conversation_id=conv.id if conv else None)
        step_service.record(db, command)
        return command

    commands._route_request = route

    # "open chrome" would start the server's own guided questions; an account whose PC runs AgentDesk AI does not need them
    interpret_route = next(r for r in flows.router.routes if r.path.endswith("/interpret"))
    plain = interpret_route.dependant.call

    def interpret_request(body, user):
        db = SessionLocal()
        try:
            pcs = db.query(Device).filter(Device.user_id == user.id, Device.revoked_at.is_(None)).all()
            if pcs and all(MARK in (d.os or "") for d in pcs):
                return {"flow": None}
        finally:
            db.close()
        return plain(body, user)

    from app.main import app

    for r in app.routes:
        if getattr(r, "path", "") == "/flows/interpret":
            r.dependant.call = interpret_request
