# Remote: control this PC from the phone

The Remote page (`frontend/src/pages/RemotePage.tsx`, `backend/app/remote/`) links AgentDesk AI to the phone app.

1. Switch Remote on and sign in with the phone app's account. Remote is off until you do this.
2. Scan the QR code, or type the 8-character code. A code works once and for 5 minutes.
3. Commands from the phone go through the same path as commands typed on the page (`POST /tasks`): same agents, same risk rules, same history.

Approval: a medium- or high-risk step waits for Allow on the phone or on this PC's screen. No answer, or no connection, is never a yes.

Security: this PC only makes outgoing connections; nothing listens on the network. The account password is not stored. The PC's own
credential and the sign-in token are in the Windows Credential Manager. Disconnect removes it, and removing the PC in the phone app does too. Emergency Stop
on the phone cancels running work and refuses new commands until Resume is pressed on the Remote page.

Server: `REMOTE_SERVER_URL` (default `http://127.0.0.1:8001`, the phone server running on this PC). It can be changed on the sign-in form;
any other address must use https.

Tool screens (Files, Apps, Terminal, quick actions) are done by the `phone_tools` helper on 127.0.0.1:8002, started on first use. Their steps
pass the phone server's own permission rules first, which ask on the phone. They are accepted only from a phone server on this PC
(`REMOTE_TOOLS=local`; `on` = any server, `off` = never).

Not available yet: the live screen, touch control, and page-level browser automation (clicking and typing inside a web page).
