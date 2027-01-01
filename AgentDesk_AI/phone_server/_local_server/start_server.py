"""Runs the NeuroDesk backend on this laptop (no Render needed). The backend's own code is not changed.

- Data: neurodesk.db in this folder.
- Listens on 127.0.0.1 only. The phone reaches it through the USB cable (adb reverse), so nothing is open on the WiFi.
- No email is set up here, so new accounts are verified automatically. Only a password reset shows a code in this window.
"""
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent / "neurodesk-backend"
ADB = Path(os.environ.get("ANDROID_HOME") or r"D:\Android\Sdk") / "platform-tools" / "adb.exe"
PORT = 8001


def load_settings() -> None:
    """settings.txt: NAME=value lines (e.g. GROQ_API_KEY). Empty ones are ignored."""
    path = HERE / "settings.txt"
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.partition("=")
            if sep and value.strip() and not name.strip().startswith("#"):
                os.environ[name.strip()] = value.strip()
    key_file = HERE / "secret_key.txt"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32), encoding="ascii")
    os.environ["SECRET_KEY"] = key_file.read_text(encoding="ascii").strip()
    os.environ["DATABASE_URL"] = "sqlite:///" + (HERE / "neurodesk.db").as_posix()
    os.environ["ALGORITHM"] = "HS256"
    # Google sends the phone's browser back here; the USB cable carries it to this laptop.
    os.environ["GOOGLE_REDIRECT_URI"] = f"http://127.0.0.1:{PORT}/gmail/oauth/callback"


def verify_accounts() -> None:
    """This server is only for this laptop, so no email check: every account here counts as verified."""
    from app.database.db import SessionLocal
    from app.database.models import User

    db = SessionLocal()
    try:
        done = db.query(User).filter(User.is_verified == 0).update(
            {"is_verified": 1, "otp_code": None, "otp_expires_at": None, "otp_attempts": 0})
        db.commit()
        if done:
            print(f"\n[ACCOUNT] {done} account verify ho gaya. Ab app mein login karein.\n", flush=True)
    finally:
        db.close()


def handle_code(email: str, code: str, purpose: str = "verify") -> bool:
    if purpose == "reset":
        print(f"\n{'=' * 50}\n   PASSWORD RESET CODE\n   Email: {email}\n   CODE:  {code}\n{'=' * 50}\n", flush=True)
    else:
        verify_accounts()
    return True


def link_phones() -> None:
    """Keeps 127.0.0.1:8001 on each connected phone pointing at this laptop, also after the cable is replugged."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    linked = set()
    while True:
        try:
            out = subprocess.run([str(ADB), "devices"], capture_output=True, text=True, timeout=20, creationflags=flags).stdout
            phones = {ln.split("\t")[0] for ln in out.splitlines()[1:] if ln.endswith("\tdevice")}
            for phone in phones:
                done = subprocess.run([str(ADB), "-s", phone, "reverse", f"tcp:{PORT}", f"tcp:{PORT}"],
                                      capture_output=True, timeout=20, creationflags=flags)
                if done.returncode == 0 and phone not in linked:
                    print(f"[PHONE] juda hua hai: {phone}", flush=True)
                    linked.add(phone)
            for phone in linked - phones:
                print("[PHONE] cable nikal gayi, dobara lagayein", flush=True)
            linked &= phones
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"[PHONE] adb nahi chala: {exc}", flush=True)
            return
        time.sleep(5)


def main() -> None:
    load_settings()
    sys.path.insert(0, str(BACKEND))
    os.chdir(BACKEND)
    import uvicorn

    from app.api import auth
    from app.main import app

    if not (os.environ.get("BREVO_API_KEY") or os.environ.get("EMAIL_USERNAME")):
        auth.send_verification_email = handle_code
        verify_accounts()  # accounts made before this was added
    import agentdesk_bridge
    import gmail_fast

    agentdesk_bridge.install()
    gmail_fast.install()
    threading.Thread(target=link_phones, daemon=True).start()
    print(f"\nSERVER CHAL RAHA HAI: http://127.0.0.1:{PORT}   (ye window band na karein)\n", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="info")


if __name__ == "__main__":
    main()
