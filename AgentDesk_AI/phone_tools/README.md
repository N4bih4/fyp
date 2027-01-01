# Phone tools

The helper behind the phone app's Files, Apps, Terminal and Browser screens. It is the `neurodesk_agent` of our group's NeuroDesk project
(https://github.com/chzaintatla/NeuroDesk-AI-, commit 465c80b), copied without changes.

AgentDesk AI starts it by itself when a phone screen needs it (`backend/app/remote/tools.py`). It listens on 127.0.0.1:8002 only and every
request needs the key in `%LOCALAPPDATA%\NeuroDesk\agent.key`.
