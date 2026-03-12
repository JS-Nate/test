# stress_worker.py
import time
import datetime as dt
from collections import Counter, deque

from shared.bus import read_all_states, write_module_state

# --- Tunables ---
WINDOW_SEC = 5.0
EMIT_EVERY_SEC = 1.0
MIN_SAMPLES = 3

# Smoothing / stability
EMA_ALPHA = 0.35
HIGH_ON = 0.60
HIGH_OFF = 0.40


def map_emotion_to_stress(e: str) -> str:
    e = (e or "").lower()
    if e in {"angry", "fear", "sad"}:
        return "high stress"
    elif e in {"disgust", "surprise"}:
        return "low stress"
    else:
        return "non stress"


def main():
    window = deque()   # [(ts_epoch, stress_label)]
    last_emit = 0.0

    # Track latest emotion sample so we don't re-add the same one forever
    last_emotion_ts = None

    # EMA state + hysteresis state
    ema_high_ratio = 0.0
    stable_state = "warming_up"

    while True:
        now = time.time()

        states = read_all_states()
        emotion_data = states.get("emotion")

        if emotion_data:
            emotion_ts = emotion_data.get("ts")
            emotion = emotion_data.get("emotion", "unknown")

            # Only add a new sample if emotion worker produced a new timestamp
            if emotion_ts and emotion_ts != last_emotion_ts:
                stress_label = map_emotion_to_stress(emotion)
                window.append((now, stress_label))
                last_emotion_ts = emotion_ts

        # Remove expired entries
        while window and (now - window[0][0]) > WINDOW_SEC:
            window.popleft()

        if now - last_emit >= EMIT_EVERY_SEC:
            last_emit = now

            if len(window) >= MIN_SAMPLES:
                labels = [s for (_, s) in window]
                c = Counter(labels)
                dominant = c.most_common(1)[0][0]
                high_ratio = c["high stress"] / len(labels)

                # EMA smoothing on high_ratio
                ema_high_ratio = (EMA_ALPHA * high_ratio) + ((1 - EMA_ALPHA) * ema_high_ratio)

                # Hysteresis for stable_state
                if stable_state != "high stress" and ema_high_ratio >= HIGH_ON:
                    stable_state = "high stress"
                elif stable_state == "high stress" and ema_high_ratio <= HIGH_OFF:
                    stable_state = dominant

            elif len(window) > 0:
                labels = [s for (_, s) in window]
                c = Counter(labels)
                dominant = c.most_common(1)[0][0]
                high_ratio = c["high stress"] / len(labels)
                stable_state = "warming_up"
            else:
                dominant = "no data"
                high_ratio = 0.0
                stable_state = "no data"

            payload = {
                "ts": dt.datetime.utcnow().isoformat() + "Z",
                "module": "stress",
                "dominant_stress": stable_state,
                "dominant_raw": dominant,
                "high_stress_ratio": round(high_ratio, 3),
                "high_ratio_ema": round(ema_high_ratio, 3),
                "window_sec": WINDOW_SEC,
                "emit_every_sec": EMIT_EVERY_SEC,
                "samples": len(window),
            }

            write_module_state("stress", payload)

        time.sleep(0.05)


if __name__ == "__main__":
    main()