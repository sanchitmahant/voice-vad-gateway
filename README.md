# Voice AI Telephony & Energy-Threshold VAD Gateway

**Real-Time 8 kHz ITU-T G.711 mu-Law -> 16-Bit PCM Decoder, RMS Energy (dBFS) & Zero-Crossing Rate (ZCR) Voice Activity Detector, and Twilio HMAC-SHA1 Authenticated WebSocket Server.**

> Live Workbench: [https://voice-vad-gateway.vercel.app](https://voice-vad-gateway.vercel.app)

![Voice VAD DSP Preview](assets/demo.gif)

---

## Architecture Overview

```
Twilio Media Stream / Webhook
   │
   ├── X-Twilio-Signature invalid ──▶ HTTP 403 Reject (HMAC-SHA1 Constant-Time Check)
   ▼
8 kHz ITU-T G.711 mu-Law Frames
   │
   ▼
[ Linear 16-Bit PCM Decoder ] ──▶ [ RMS Energy (dBFS) + Zero-Crossing Rate (ZCR) DSP ]
                                          │
                                          ├── dBFS >= threshold ──▶ SPEECH (Active Utterance Turn)
                                          └── dBFS < threshold  ──▶ SILENCE (Endpoint Turn / Skip STT)
```

---

## Verification & Benchmarks

- **Automated Test Suite (`pytest`)**: **5 / 5 passing** (`1.26s`), covering mu-law decode accuracy, silence vs active speech energy/ZCR separation, constant-time Twilio HMAC-SHA1 verification, and FastAPI `/media` WebSocket & `/vad/analyze` endpoints.
- **Measured DSP Frame Latency**: **`0.0875 ms` p50** per frame analysis in offline benchmark tests (`src/voice_vad_gateway/server.py` + `tests/test_voice_vad.py`).

---

## Failure Mode Handling

| Failure Condition | Safeguard | Deterministic System Behavior |
| --- | --- | --- |
| Spoofed / forged webhook signature | `hmac.compare_digest` SHA1 verifier | Rejects unsigned or tampered telephony requests fail-closed |
| Silent frames / background line hum | dBFS floor + ZCR dual threshold | Suppresses idle frames locally without burning downstream STT/LLM streaming credits |
| Empty or malformed base64 media chunk | Pydantic & struct decoder guard | Returns structured 422 / skip frame safely without crashing the WebSocket loop |

---

## Quickstart

```bash
pip install -r requirements.txt
PYTHONPATH=src pytest -q
PYTHONPATH=src uvicorn voice_vad_gateway.server:app --host 127.0.0.1 --port 8000
```

---

## What I Would Do With Two More Weeks

1. Pair the zero-dependency RMS/ZCR pre-filter with WebRTC/Silero ONNX neural endpointing for noisy mobile handset environments.
2. Connect the `/media` WebSocket stream directly to Deepgram Nova-2 streaming STT + Groq low-latency turn generation with barge-in cancellation on mid-sentence speech detection.
3. Add Prometheus histogram tracking end-to-end audio-frame ingest to first-token latency (`p50`/`p95`/`p99`).
