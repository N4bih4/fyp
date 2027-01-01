"""Makes the phone app's Gmail screens quick enough on a slow connection (the backend's own code is not changed).

- One kept-open connection is reused instead of a new one for every request.
- The 20 rows of an inbox page are fetched side by side, not one after another.
- A dropped or slow connection becomes a clear message, and is written to errors.log in this folder. No address, token or email text is logged.
"""
import logging
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import uvicorn

log = logging.getLogger("neurodesk.gmail_fast")
ROWS = ("From", "To", "Cc", "Reply-To", "Subject", "Date", "Message-ID", "References")


def install() -> None:
    from app.services import gmail_service as g

    path = str(Path(__file__).resolve().parent / "errors.log")
    file = logging.FileHandler(path, encoding="utf-8", delay=True)
    file.setFormatter(logging.Formatter("%(asctime)s %(name)s %(message)s"))
    log.addHandler(file)
    # A crash in any screen of the app is kept too. uvicorn sets up its own loggers when it starts, so this goes in its settings.
    conf = uvicorn.config.LOGGING_CONFIG
    conf["formatters"]["errors_file"] = {"format": "%(asctime)s %(name)s %(message)s"}
    conf["handlers"]["errors_file"] = {"class": "logging.FileHandler", "filename": path, "encoding": "utf-8", "delay": True,
                                       "level": "WARNING", "formatter": "errors_file"}
    conf["loggers"]["uvicorn.error"]["handlers"] = ["errors_file"]

    client = httpx.Client(timeout=httpx.Timeout(20, connect=10), limits=httpx.Limits(max_connections=10, max_keepalive_connections=10, keepalive_expiry=60),
                          follow_redirects=False)
    pool = ThreadPoolExecutor(8, thread_name_prefix="gmail")

    def http(method, url, headers=None, body=None):
        if not url.startswith("https://"):
            raise g.GmailError("Only https URLs may be requested.", "error")
        for last in (False, True):
            try:
                res = client.request(method, url, headers=headers or {}, content=body)
                break
            except httpx.TransportError as exc:
                log.warning("%s %s: %s", method, urllib.parse.urlsplit(url).path.split("/me/")[-1].split("/")[0], type(exc).__name__)
                if last or method != "GET":  # only reading is tried again: a mail must never go out twice
                    raise g.GmailError("The PC could not reach Gmail. Check its internet and try again.") from None
        try:
            data = res.json() if res.content else {}
        except ValueError:
            data = {"error": res.text[:300]}
        return res.status_code, data

    def list_page(db, account, query="", label_ids=None, limit=20, page_token=None):
        token = g.access_token(db, account)  # read once, here: the database session is not for other threads
        params = [("maxResults", str(max(1, min(limit, 50)))), ("includeSpamTrash", "false")]
        params += [("q", query)] if query else []
        params += [("labelIds", x) for x in label_ids or []]
        params += [("pageToken", page_token)] if page_token else []
        data = g._call("GET", f"{g._API}/messages?" + urllib.parse.urlencode(params), token=token)
        want = urllib.parse.urlencode([("format", "metadata")] + [("metadataHeaders", h) for h in ROWS])

        def row(item):
            try:
                return g.parse_message(g._call("GET", f"{g._API}/messages/{urllib.parse.quote(item['id'])}?{want}", token=token))
            except g.GmailError as exc:
                if exc.code == "not_found":  # deleted while listing
                    return None
                raise

        return [m for m in pool.map(row, data.get("messages", [])) if m], data.get("nextPageToken")

    g._http = http
    g.list_page = list_page
