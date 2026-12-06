"""Tests for G.711 mu-law DSP, fail-closed VAD bounds, WebSocket streaming, and Twilio HMAC."""
from __future__ import annotations

import base64
import math
import struct
from fastapi.testclient import TestClient

from voice_vad_gateway.dsp import VoiceSessionProcessor, analyze_audio_chunk, pcm16_to_ulaw
from voice_vad_gateway.server import app

client = TestClient(app)


def _tone_pcm16(freq_hz: float = 350.0, amp: int = 14000, n_samples: int = 160) -> bytes:
    samples = [int(amp * math.sin(2 * math.pi * freq_hz * i / 8000.0)) for i in range(n_samples)]
    return struct.pack(f"<{n_samples}h", *samples)


def test_speech_vs_silence_and_ulaw_roundtrip() -> None:
    pcm = _tone_pcm16(350.0, 14000)
    pcm_res = analyze_audio_chunk(pcm, encoding="pcm16")
    assert pcm_res.valid is True
    assert pcm_res.is_speech is True

    ulaw = pcm16_to_ulaw(pcm)
    ulaw_res = analyze_audio_chunk(ulaw, encoding="mulaw")
    assert ulaw_res.valid is True
    assert ulaw_res.is_speech is True
    assert ulaw_res.sample_count == 160

    silence = analyze_audio_chunk(b"\x00" * 320, encoding="pcm16")
    assert silence.valid is True
    assert silence.is_speech is False
    assert silence.dbfs == -96.0


def test_malformed_frames_and_noise_rejected_fail_closed() -> None:
    odd = analyze_audio_chunk(b"\x01\x02\x03", encoding="pcm16")
    assert odd.valid is False
    assert "even" in (odd.error or "").lower()

    empty = analyze_audio_chunk(b"", encoding="mulaw")
    assert empty.valid is False

    # Alternating max samples -> ZCR = 1.0 (above voice band <= 0.45)
    high_noise = struct.pack("<160h", *([12000 if i % 2 == 0 else -12000 for i in range(160)]))
    noise_res = analyze_audio_chunk(high_noise, encoding="pcm16")
    assert noise_res.valid is True
    assert noise_res.is_speech is False


def test_http_vad_endpoint_and_websocket_media_stream() -> None:
    ulaw = pcm16_to_ulaw(_tone_pcm16(400.0, 13000))
    b64 = base64.b64encode(ulaw).decode("ascii")

    resp = client.post("/vad/analyze", json={"payload_b64": b64, "encoding": "mulaw"})
    assert resp.status_code == 200
    assert resp.json()["is_speech"] is True

    with client.websocket_connect("/media") as ws:
        ws.send_json({"event": "start", "start": {"streamSid": "MZ_TEST_1"}})
        ws.send_json({"event": "media", "media": {"encoding": "mulaw", "payload": b64}})
        msg = ws.receive_json()
        assert msg["event"] == "vad_telemetry"
        assert msg["stream_sid"] == "MZ_TEST_1"
        assert msg["is_speech"] is True
        assert msg["speech_frames"] == 1
        ws.send_json({"event": "stop"})


def test_twilio_signature_fails_closed_when_token_configured(monkeypatch) -> None:
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "unit_test_secret_token")
    res = client.post("/twiml", data={"From": "+447700900123"})
    assert res.status_code == 403

    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    session = VoiceSessionProcessor()
    assert session.check_llm_config()["ok"] is False


def test_standalone_web_lab_routes_serve_cleanly() -> None:
    html = client.get("/")
    assert html.status_code == 200
    assert "Voice AI Telephony" in html.text
    assert client.get("/apps.css").status_code == 200
    assert client.get("/apps-common.js").status_code == 200
