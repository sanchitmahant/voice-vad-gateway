# Voice AI Telephony & VAD DSP Gateway

<p align="center"><a href="https://voice-vad-gateway.vercel.app/"><img src="https://img.shields.io/badge/RUN_LIVE_DEMO-voice--vad--gateway.vercel.app-65a30d?style=for-the-badge" alt="Live Demo"/></a></p>

> Secondary Unified Workbench Studio: [sanchitkaushal.com/apps/voice-vad-lab/](https://sanchitkaushal.com/apps/voice-vad-lab/)

<p align="center"><img src="./assets/demo.gif" alt="voice-vad-gateway interactive walkthrough" width="100%"/></p>


Real-time Python **FastAPI WebSocket & HTTP** telephony voice gateway: decodes **8 kHz ITU-T G.711 mu-law** frames into **signed 16-bit PCM**, classifies **Voice Activity Detection (VAD)** using RMS energy (`dBFS`) and Zero-Crossing Rate (`ZCR`), verifies **Twilio `X-Twilio-Signature` HMAC-SHA1** webhooks fail-closed, and serves a live browser DSP oscilloscope at `/`.

## System Architecture

```mermaid
flowchart LR
    IN[8 kHz mu-law / PCM16 Frame or Mic Capture] --> VAL[Even-Byte & Empty Payload Guard]
    VAL -->|Malformed| ERR[MALFORMED_REJECT]
    VAL -->|Valid| DEC[ITU-T G.711 mu-law to PCM16]
    DEC --> DSP[RMS Energy dBFS + Zero-Crossing Rate]
    DSP -->|dBFS >= -35 & 0.01 <= ZCR <= 0.45| SP[SPEECH_ACTIVE -> Forward Turn]
    DSP -->|Silence / Broadband Static| DRP[NOISE_OR_SILENCE -> Drop]
```

## How This System Handles Failures

| Failure Mode | Enforcement Mechanism | Observed Outcome |
| :--- | :--- | :--- |
| Truncated / odd-byte PCM16 frames | Explicit byte alignment check (`len(bytes) % 2 != 0`) | Returns `valid=false` (`Even-byte required`) cleanly before DSP allocation |
| Broadband static / white noise spikes | Dual gating (`dBFS >= -35.0` AND `0.01 <= ZCR <= 0.45`) | Rejects high-ZCR alternating noise before wasting ASR/LLM inference tokens |
| Unsigned or spoofed Twilio webhooks | `twilio.request_validator.RequestValidator` HMAC check | Fails closed with `HTTP 403` whenever `TWILIO_AUTH_TOKEN` is configured |

## Measured DSP Latency

Measured via `python scripts/benchmark_dsp.py` across `500 x 20ms` G.711 mu-law frames (`160` samples @ 8 kHz):

| Metric | Measured Result |
| :--- | :--- |
| Median Frame Processing (`p50`) | `0.0875 ms` |
| Tail Frame Processing (`p95`) | `0.0923 ms` |
| Sample 350 Hz Voice Band Output | `-10.38 dBFS`, `ZCR = 0.0818` |

## Quickstart & Interactive DSP Lab

```bash
pip install -e ".[dev]"
pytest -v
python scripts/benchmark_dsp.py
uvicorn voice_vad_gateway.server:app --host 127.0.0.1 --port 8000
# Open http://127.0.0.1:8000 for the interactive Waveform & Mic VAD Lab
```

## Endpoints

- `GET /` — Interactive Waveform Generator, Microphone Capture & DSP Telemetry Lab
- `GET /health` — Runtime & Twilio HMAC enforcement status
- `POST /vad/analyze` — Decode base64 `mulaw` or `pcm16` frame and classify speech activity
- `POST /twiml` — TwiML `<Stream>` webhook guarded by `X-Twilio-Signature`
- `WS /media` — Real-time WebSocket stream emitting `vad_telemetry` frames
