"""Benchmark 20ms telephony frame processing latency for G.711 mu-law and PCM16 VAD."""
from __future__ import annotations

import math
import statistics
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from voice_vad_gateway.dsp import analyze_audio_chunk, pcm16_to_ulaw


def main() -> int:
    # 20ms @ 8kHz = 160 samples
    pcm_samples = [int(14000 * math.sin(2 * math.pi * 350 * i / 8000)) for i in range(160)]
    pcm_bytes = struct.pack("<160h", *pcm_samples)
    ulaw_bytes = pcm16_to_ulaw(pcm_bytes)

    latencies_ms = []
    for _ in range(500):
        t0 = time.perf_counter()
        res = analyze_audio_chunk(ulaw_bytes, encoding="mulaw")
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        assert res.valid and res.is_speech

    p50 = round(statistics.median(latencies_ms), 4)
    p95 = round(sorted(latencies_ms)[int(0.95 * len(latencies_ms))], 4)
    print(f"samples=500 frame=20ms_mulaw p50_ms={p50} p95_ms={p95} dbfs={res.dbfs} zcr={res.zero_crossing_rate}")
    print("VOICE_BENCHMARK_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
