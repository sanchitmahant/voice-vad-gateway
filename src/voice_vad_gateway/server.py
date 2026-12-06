"""FastAPI WebSocket media gateway and HMAC-SHA1 verified telephony webhooks."""
from __future__ import annotations

import base64
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Literal

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from twilio.request_validator import RequestValidator
from twilio.twiml.voice_response import VoiceResponse

from .dsp import VoiceSessionProcessor, analyze_audio_chunk

logger = logging.getLogger(__name__)
SERVICE_TITLE = os.getenv("VOICE_GATEWAY_TITLE", "Voice VAD Telephony Gateway")
WEB_DIR = Path(__file__).resolve().parents[2] / "web"

app = FastAPI(title=SERVICE_TITLE, version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def web_index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/apps.css")
def web_css() -> FileResponse:
    return FileResponse(WEB_DIR / "apps.css", media_type="text/css")


@app.get("/apps-common.js")
def web_common_js() -> FileResponse:
    return FileResponse(WEB_DIR / "apps-common.js", media_type="application/javascript")


class FrameAnalyzeRequest(BaseModel):
    payload_b64: str = Field(..., min_length=1, max_length=65536)
    encoding: Literal["pcm16", "mulaw"] = "mulaw"
    speech_threshold_dbfs: float = Field(default=-35.0, ge=-96.0, le=0.0)


def _verify_twilio_if_configured(request: Request, form_dict: Dict[str, str]) -> None:
    """Fail closed when TWILIO_AUTH_TOKEN is set and X-Twilio-Signature is invalid."""
    auth_token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    if not auth_token:
        return
    signature = request.headers.get("X-Twilio-Signature", "")
    validator = RequestValidator(auth_token)
    if not signature or not validator.validate(str(request.url), form_dict, signature):
        raise HTTPException(status_code=403, detail="Invalid or missing X-Twilio-Signature")


@app.get("/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "service": SERVICE_TITLE,
        "twilio_signature_enforced": bool(os.getenv("TWILIO_AUTH_TOKEN", "").strip()),
    }


@app.post("/vad/analyze")
def vad_analyze(req: FrameAnalyzeRequest) -> Dict[str, Any]:
    try:
        raw = base64.b64decode(req.payload_b64, validate=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid base64 audio payload") from exc
    return analyze_audio_chunk(raw, encoding=req.encoding, speech_threshold_dbfs=req.speech_threshold_dbfs).model_dump()


@app.post("/twiml")
async def twiml_webhook(request: Request) -> Response:
    form_data = await request.form()
    form_dict = {k: str(v) for k, v in form_data.items()}
    _verify_twilio_if_configured(request, form_dict)

    host = request.headers.get("host", "localhost:8000")
    resp = VoiceResponse()
    resp.say("Connecting to the automated voice assistant.", voice="Polly.Emma")
    resp.connect().stream(url=f"wss://{host}/media")
    return Response(content=str(resp), media_type="text/xml")


@app.websocket("/media")
async def media_stream(websocket: WebSocket) -> None:
    """Stream incoming G.711 mu-law / PCM16 frames and emit real-time VAD telemetry."""
    await websocket.accept()
    stream_sid = None
    session = VoiceSessionProcessor()

    try:
        while True:
            raw_msg = await websocket.receive_text()
            data = json.loads(raw_msg)
            event = data.get("event")

            if event == "connected":
                await websocket.send_json({"event": "connected_ack"})
            elif event == "start":
                stream_sid = data.get("start", {}).get("streamSid")
            elif event == "media":
                payload = data.get("media", {}).get("payload", "")
                encoding = data.get("media", {}).get("encoding", "mulaw")
                try:
                    audio_bytes = base64.b64decode(payload, validate=True)
                except Exception:
                    await websocket.send_json({"event": "vad_error", "error": "Invalid base64 payload"})
                    continue

                vad = session.process_chunk(audio_bytes, encoding=encoding)
                await websocket.send_json(
                    {
                        "event": "vad_telemetry",
                        "stream_sid": stream_sid,
                        "valid": vad.valid,
                        "is_speech": vad.is_speech,
                        "dbfs": vad.dbfs,
                        "zcr": vad.zero_crossing_rate,
                        "frames_processed": session.frames_processed,
                        "speech_frames": session.speech_frames,
                        "error": vad.error,
                    }
                )
            elif event == "stop":
                break
    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected")
