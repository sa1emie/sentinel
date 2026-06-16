"""FastAPI app — health check + Twilio SMS inbound webhook.

Phase 2 lands the SMS-ack handler. Reply formats accepted:
  - "ACK <code>"          — generic ack
  - "<code>"              — bare 3-char code
  - "PRAY <code>" / "Y <code>" / "DONE <code>" — synonyms

Frontend JSON endpoints will be added once the Claude-design frontend exists
and we know the shape it expects.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from sentinel.agent.respond import is_rate_limited, respond_to_sms
from sentinel.canvas import sync as canvas_sync
from sentinel.db.session import session_scope
from sentinel.reminders import engine as reminder_engine
from sentinel.reminders.channels.telegram import Telegram, get_chat_id, set_chat_id
from sentinel.web.api import router as api_router

logger = logging.getLogger(__name__)

app = FastAPI(title="Sentinel", version="0.2.0")
app.include_router(api_router)

_STATIC_DIR = Path(__file__).parent / "static"
if _STATIC_DIR.exists():

    # Serve .jsx with the correct MIME so Babel-in-browser will execute them.
    # Must be declared BEFORE the StaticFiles mount, otherwise StaticFiles
    # serves them as text/plain and Babel silently rejects.
    @app.get("/static/{filename}.jsx")
    def serve_jsx(filename: str) -> FileResponse:
        from fastapi import HTTPException

        path = _STATIC_DIR / f"{filename}.jsx"
        if not path.exists():
            raise HTTPException(404)
        return FileResponse(
            path,
            media_type="text/babel",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/")
    def dashboard_index_no_cache() -> FileResponse:
        return FileResponse(_STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})

    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


@app.get("/health")
def health() -> dict:
    with session_scope() as s:
        last = canvas_sync.last_success(s)
    last_finished = last.finished_at.isoformat() if last and last.finished_at else None
    return {
        "status": "ok",
        "now": datetime.now(UTC).isoformat(),
        "last_canvas_sync": last_finished,
    }


_ACK_RE = re.compile(r"\b([A-Z0-9]{3,8})\b")


def _extract_code(body: str) -> str | None:
    body = (body or "").strip().upper()
    if not body:
        return None
    body = re.sub(r"^(ACK|PRAY|Y|YES|DONE)\s+", "", body)
    m = _ACK_RE.search(body)
    return m.group(1) if m else None


def _looks_like_ack(body: str) -> bool:
    """True if the message is *clearly* an ack attempt — verb keyword OR
    a short alphanumeric token only. Mixed prose falls through to the agent."""
    s = (body or "").strip().upper()
    if not s:
        return False
    if re.match(r"^(ACK|PRAY|Y|YES|DONE)\s+[A-Z0-9]{2,8}\s*$", s):
        return True
    if re.fullmatch(r"[A-Z0-9]{3,8}", s):
        return True
    return False


def _handle_inbound(*, body: str, sender_key: str, ack_method: str) -> str:
    """Shared logic for inbound text from any channel.

    Returns the plain reply string. Caller handles transport (TwiML wrap,
    Telegram sendMessage, etc.).
    """
    body = (body or "").strip()
    if _looks_like_ack(body):
        code = _extract_code(body)
        with session_scope() as s:
            found = reminder_engine.find_unacked_by_code(s, code) if code else None
            if found is None:
                return f"Code {code} not found or already acked."
            reminder_engine.acknowledge(s, found.id, method=ack_method)
        return f"Acked {code}."

    with session_scope() as s:
        if is_rate_limited(s, sender_key):
            return "Rate limited. Try again in an hour."
        try:
            return respond_to_sms(s, phone=sender_key, body=body)
        except Exception as e:
            logger.exception("agent error (%s)", ack_method)
            return f"Agent error: {e}"


@app.post("/webhook/twilio/sms", response_class=PlainTextResponse)
def twilio_sms_webhook(Body: str = Form(default=""), From: str = Form(default="")) -> str:
    logger.info("inbound sms from %s: %r", From, (Body or "")[:120])
    reply = _handle_inbound(body=Body, sender_key=From, ack_method="sms_reply")
    return f"<Response><Message>{reply}</Message></Response>"


@app.post("/webhook/telegram")
async def telegram_webhook(request: Request) -> dict:
    """Receives Telegram bot updates. Auto-captures chat_id on first message."""
    payload = await request.json()
    msg = payload.get("message") or payload.get("edited_message") or {}
    text = (msg.get("text") or "").strip()
    chat_id = (msg.get("chat") or {}).get("id")
    if not chat_id:
        return {"ok": True, "ignored": "no chat id"}

    if get_chat_id() != str(chat_id):
        set_chat_id(chat_id)
        logger.info("registered telegram chat_id=%s", chat_id)

    if not text:
        return {"ok": True, "ignored": "no text"}

    reply = _handle_inbound(
        body=text,
        sender_key=f"telegram:{chat_id}",
        ack_method="telegram_reply",
    )
    Telegram(dry_run=False).send(message=reply)
    return {"ok": True}
