# Phone server (runs on this PC)

Runs the NeuroDesk backend on the laptop, so the phone app works without Render. The phone reaches it through the USB cable.

1. Get the NeuroDesk repository (`neurodesk-backend`, `neurodesk_mobile`).
2. Copy everything in this folder next to `neurodesk-backend`.
3. Copy `_local_server/settings.example.txt` to `_local_server/settings.txt` and fill it in (optional: Gmail and AI summary).
4. `INSTALL_APP.cmd` builds the app and installs it on the phone (once).
5. `START_SERVER.cmd` starts the server. Keep its window open.

- `start_server.py`: settings, database, USB link to the phone. Accounts on this local server are verified without an e-mail.
- `agentdesk_bridge.py`: sends the phone's commands to AgentDesk AI on the PC.
- `gmail_fast.py`: faster Gmail lists and clear error messages.

Never commit `settings.txt`, `secret_key.txt` or `neurodesk.db`: they hold keys and account data.
