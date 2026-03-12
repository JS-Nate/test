from __future__ import annotations

import queue
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Tuple

import librosa
import numpy as np
import sounddevice as sd

# Add backend root to path so shared imports work when run directly
BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from shared.bus import publish_state  # type: ignore


MODULE = "voice"

SR = 16000
WINDOW_S = 5.0
WINDOW_SAMPLES = int(SR * WINDOW_S)
BLOCK_S = 0.1
BLOCKSIZE = int(SR * BLOCK_S)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def safe_float(x) -> float | None:
    try:
        v = float(x)
        if np.isfinite(v):
            return v
    except Exception:
        pass
    return None


def rms_db(sig: np.ndarray) -> float | None:
    if sig.size == 0:
        return None
    r = float(np.sqrt(np.mean(sig * sig)) + 1e-12)
    return safe_float(20.0 * np.log10(r))


def compute_activity(sig: np.ndarray, sr: int) -> Tuple[float | None, float | None]:
    frame_len = int(0.025 * sr)
    hop_len = int(0.010 * sr)

    if len(sig) < frame_len:
        return None, None

    rms_vals = []
    for i in range(0, len(sig) - frame_len + 1, hop_len):
        frame = sig[i:i + frame_len]
        rms_vals.append(np.sqrt(np.mean(frame * frame) + 1e-12))

    if not rms_vals:
        return None, None

    rms_vals = np.array(rms_vals, dtype=np.float32)
    rms_db_vals = 20 * np.log10(np.maximum(rms_vals, 1e-10))

    med = np.median(rms_db_vals)
    mad = np.median(np.abs(rms_db_vals - med)) + 1e-6
    thr = med + 1.5 * mad

    active = rms_db_vals > thr
    var = float(np.mean(active))
    pause = 1.0 - var
    return safe_float(var), safe_float(pause)


def compute_pitch(sig: np.ndarray, sr: int) -> Tuple[float | None, float | None]:
    if len(sig) < sr * 0.3:
        return None, None

    try:
        f0, _, _ = librosa.pyin(
            sig,
            fmin=librosa.note_to_hz("C2"),
            fmax=librosa.note_to_hz("C7"),
            sr=sr,
            frame_length=2048,
            hop_length=512,
        )
        if f0 is None:
            return None, None

        f0 = f0[~np.isnan(f0)]
        if len(f0) == 0:
            return None, None

        return safe_float(np.mean(f0)), safe_float(np.std(f0))
    except Exception:
        return None, None


def build_payload(
    *,
    state: str,
    mean_pitch_hz: float | None = None,
    pitch_std_hz: float | None = None,
    mean_intensity_db: float | None = None,
    voice_pause_ratio: float | None = None,
    voice_activity_ratio: float | None = None,
    speech_rate_wpm: float | None = None,
    jitter_local: float | None = None,
    shimmer_local: float | None = None,
    hz: float | None = None,
    error: str | None = None,
) -> dict:
    payload = {
        "ts": utc_now_iso(),
        "module": MODULE,
        "state": state,
        "speech_rate_wpm": speech_rate_wpm,
        "mean_pitch_hz": mean_pitch_hz,
        "pitch_std_hz": pitch_std_hz,
        "mean_intensity_db": mean_intensity_db,
        "voice_pause_ratio": voice_pause_ratio,
        "jitter_local": jitter_local,
        "shimmer_local": shimmer_local,
        "voice_activity_ratio": voice_activity_ratio,
        "hz": hz,
    }
    if error:
        payload["error"] = error
    return payload


def main() -> None:
    print("[voice_worker] starting microphone voice worker...")

    audio_q: queue.Queue[np.ndarray] = queue.Queue()
    buffer = np.zeros(0, dtype=np.float32)
    last_pub_t = 0.0

    def callback(indata, frames, time_info, status):
        if status:
            print(f"[voice_worker] audio status: {status}")
        try:
            audio_q.put_nowait(indata[:, 0].copy())
        except Exception:
            pass

    # Initial state so frontend has something immediately
    publish_state(
        MODULE,
        build_payload(
            state="INIT",
            hz=round(1.0 / WINDOW_S, 3),
        ),
    )

    try:
        with sd.InputStream(
            samplerate=SR,
            channels=1,
            dtype="float32",
            blocksize=BLOCKSIZE,
            callback=callback,
        ):
            print("[voice_worker] microphone stream opened")

            publish_state(
                MODULE,
                build_payload(
                    state="STREAM_OK",
                    hz=round(1.0 / WINDOW_S, 3),
                ),
            )

            while True:
                try:
                    chunk = audio_q.get(timeout=2.0)
                    buffer = np.concatenate([buffer, chunk])

                    while len(buffer) >= WINDOW_SAMPLES:
                        win = buffer[:WINDOW_SAMPLES]
                        buffer = buffer[WINDOW_SAMPLES:]

                        mean_intensity_db = rms_db(win)
                        voice_activity_ratio, voice_pause_ratio = compute_activity(win, SR)
                        mean_pitch_hz, pitch_std_hz = compute_pitch(win, SR)

                        # Simple state logic
                        if voice_activity_ratio is None:
                            state = "NO_SAMPLES"
                        elif voice_activity_ratio < 0.05:
                            state = "QUIET"
                        else:
                            state = "VOICE_OK"

                        payload = build_payload(
                            state=state,
                            mean_pitch_hz=round(mean_pitch_hz, 2) if mean_pitch_hz is not None else None,
                            pitch_std_hz=round(pitch_std_hz, 2) if pitch_std_hz is not None else None,
                            mean_intensity_db=round(mean_intensity_db, 2) if mean_intensity_db is not None else None,
                            voice_pause_ratio=round(voice_pause_ratio, 3) if voice_pause_ratio is not None else None,
                            voice_activity_ratio=round(voice_activity_ratio, 3) if voice_activity_ratio is not None else None,
                            speech_rate_wpm=None,
                            jitter_local=None,
                            shimmer_local=None,
                            hz=round(1.0 / WINDOW_S, 3),
                        )

                        publish_state(MODULE, payload)
                        last_pub_t = time.time()

                        print(
                            "[voice_worker]",
                            payload["state"],
                            "| intensity_db=", payload["mean_intensity_db"],
                            "| pitch_hz=", payload["mean_pitch_hz"],
                            "| activity=", payload["voice_activity_ratio"],
                        )

                except queue.Empty:
                    # If stream is alive but no window published recently, emit idle-ish status
                    if time.time() - last_pub_t > max(3.0, WINDOW_S + 1.0):
                        publish_state(
                            MODULE,
                            build_payload(
                                state="NO_SAMPLES",
                                hz=round(1.0 / WINDOW_S, 3),
                            ),
                        )

    except KeyboardInterrupt:
        print("\n[voice_worker] stopped by user")

    except Exception as e:
        print(f"[voice_worker] fatal error: {e}")
        publish_state(
            MODULE,
            build_payload(
                state="ERROR",
                hz=round(1.0 / WINDOW_S, 3),
                error=str(e),
            ),
        )
        raise


if __name__ == "__main__":
    main()