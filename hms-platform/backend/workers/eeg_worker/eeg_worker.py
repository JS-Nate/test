import time
import json
import numpy as np
import datetime as dt
from shared.bus import read_all_states, read_frame_bytes
import redis
from pylsl import StreamInlet, resolve_byprop

REDIS_URL = "redis://localhost:6379/0"
OUT_CHANNEL = "hms.eeg"

# Publish cadence (features every BIN_SECONDS, but status can update more frequently)
BIN_SECONDS = 5.0
STATUS_PUBLISH_EVERY_S = 1.5  # how often to publish NO_SAMPLES / STREAM_OK while waiting
SAMPLE_TIMEOUT_S = 1.1

# If no samples arrive for this long, treat as dropout and reconnect
DROPOUT_RECONNECT_S = 10.0

BANDS = {
    "eeg_theta": (4.0, 8.0),
    "eeg_alpha": (8.0, 13.0),
    "eeg_beta":  (13.0, 30.0),
}

PREFERRED_CHANNELS = ["TP9", "AF7", "AF8", "TP10"]  # Muse typical


def publish(r, payload: dict):
    r.publish(OUT_CHANNEL, json.dumps(payload).encode("utf-8"))


def get_channel_labels(info):
    ch_count = info.channel_count()
    ch_names = []
    ch_info = info.desc().child("channels").child("channel")
    for _ in range(ch_count):
        ch_names.append(ch_info.child_value("label"))
        ch_info = ch_info.next_sibling()
    return ch_names


def welch_psd_numpy(x, fs, nperseg, noverlap):
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if len(x) < nperseg:
        return None, None

    step = nperseg - noverlap
    if step <= 0:
        return None, None

    w = np.hanning(nperseg)
    w_norm = np.sum(w**2)
    freqs = np.fft.rfftfreq(nperseg, d=1.0 / fs)

    psd_acc = np.zeros_like(freqs)
    k = 0

    for start in range(0, len(x) - nperseg + 1, step):
        seg = x[start:start + nperseg]
        seg = seg - np.mean(seg)
        seg = seg * w
        X = np.fft.rfft(seg)
        psd = (np.abs(X) ** 2) / (fs * w_norm)
        psd_acc += psd
        k += 1

    if k == 0:
        return None, None
    return freqs, psd_acc / k


def bandpower(x, fs, band):
    # Use ~2s segments. Keep minimum 64 samples.
    nperseg = int(max(64, round(fs * 2)))
    nperseg = int(min(nperseg, len(x)))
    if nperseg < 64:
        return float("nan")
    noverlap = nperseg // 2

    freqs, psd = welch_psd_numpy(x, fs, nperseg=nperseg, noverlap=noverlap)
    if freqs is None:
        return float("nan")

    fmin, fmax = band
    mask = (freqs >= fmin) & (freqs < fmax)
    if not np.any(mask):
        return float("nan")
    return float(np.trapz(psd[mask], freqs[mask]))


def pick_best_eeg_stream(streams):
    """
    BlueMuse can expose multiple EEG-type streams; don't assume streams[0] is correct.
    Prefer:
      - name contains muse/bluemuse
      - >=4 channels
      - nominal_srate >= 50 Hz
      - typical Muse rates (~256 Hz)
    """
    best = None
    best_score = -10_000

    for s in streams:
        try:
            name = (s.name() or "").lower()
            ch = int(s.channel_count())
            fs = float(s.nominal_srate() or 0.0)

            score = 0
            if "muse" in name or "bluemuse" in name:
                score += 100
            if ch >= 4:
                score += 25
            if fs >= 50:
                score += 25
            if 200 <= fs <= 300:
                score += 10

            if ch <= 1:
                score -= 100
            if fs <= 1:
                score -= 100

            if score > best_score:
                best = s
                best_score = score
        except Exception:
            continue

    return best


def main():
    r = redis.Redis.from_url(REDIS_URL, decode_responses=False)

    inlet = None
    stream_name = None
    fs_nominal = None
    ch_count = None
    ch_names = None
    use_cols = None

    buf_samples = []
    buf_timestamps = []
    t0_lsl = None
    bins_published = 0

    last_status_pub = 0.0
    last_sample_wall = 0.0

    def reset_connection_state():
        nonlocal inlet, stream_name, fs_nominal, ch_count, ch_names, use_cols
        nonlocal buf_samples, buf_timestamps, t0_lsl, bins_published
        inlet = None
        stream_name = None
        fs_nominal = None
        ch_count = None
        ch_names = None
        use_cols = None
        buf_samples = []
        buf_timestamps = []
        t0_lsl = None
        bins_published = 0

    reset_connection_state()

    while True:
        try:
            # Connect if needed
            if inlet is None:
                publish(r, {
                    "ts": dt.datetime.utcnow().isoformat() + "Z",
                    "module": "eeg",
                    "state": "CONNECTING",
                })

                streams = resolve_byprop("type", "EEG", timeout=10)
                if not streams:
                    publish(r, {
                        "ts": dt.datetime.utcnow().isoformat() + "Z",
                        "module": "eeg",
                        "state": "NO_STREAM",
                    })
                    time.sleep(1.0)
                    continue

                best = pick_best_eeg_stream(streams) or streams[0]
                inlet = StreamInlet(best, max_chunklen=512)

                info = inlet.info()
                stream_name = info.name()
                ch_count = int(info.channel_count())
                fs_nominal = float(info.nominal_srate() or 0.0)
                ch_names = get_channel_labels(info)

                # Muse channel selection (same intent as your eeg2.py)
                use_cols = [ch_names.index(c) for c in PREFERRED_CHANNELS if c in ch_names]
                if not use_cols:
                    use_cols = list(range(ch_count))

                buf_samples = []
                buf_timestamps = []
                t0_lsl = None
                bins_published = 0
                last_sample_wall = time.time()
                last_status_pub = 0.0

                publish(r, {
                    "ts": dt.datetime.utcnow().isoformat() + "Z",
                    "module": "eeg",
                    "state": "STREAM_OK",
                    "stream_name": stream_name,
                    "fs_nominal_hz": fs_nominal,
                    "channel_count": ch_count,
                    "channels_used": [ch_names[i] for i in use_cols],
                })

            # Pull samples
            chunk, timestamps = inlet.pull_chunk(timeout=SAMPLE_TIMEOUT_S)

            if not timestamps:
                # Stream exists but isn't delivering samples yet (common if worker starts before "Start Streaming")
                now = time.time()

                # If totally stalled for too long, force reconnect
                if (now - last_sample_wall) > DROPOUT_RECONNECT_S:
                    publish(r, {
                        "ts": dt.datetime.utcnow().isoformat() + "Z",
                        "module": "eeg",
                        "state": "DROPOUT_RECONNECT",
                        "stream_name": stream_name,
                    })
                    reset_connection_state()
                    time.sleep(0.5)
                    continue

                # Otherwise publish NO_SAMPLES occasionally so UI shows what's going on
                if (now - last_status_pub) > STATUS_PUBLISH_EVERY_S:
                    publish(r, {
                        "ts": dt.datetime.utcnow().isoformat() + "Z",
                        "module": "eeg",
                        "state": "NO_SAMPLES",
                        "stream_name": stream_name,
                        "fs_nominal_hz": fs_nominal,
                        "channel_count": ch_count,
                        "channels_used": [ch_names[i] for i in use_cols] if ch_names and use_cols else None,
                    })
                    last_status_pub = now

                continue

            # We received samples
            last_sample_wall = time.time()

            if t0_lsl is None:
                t0_lsl = timestamps[0]

            buf_samples.extend(chunk)
            buf_timestamps.extend(timestamps)

            # Process 5-second bins
            while len(buf_timestamps) > 1 and (buf_timestamps[-1] - buf_timestamps[0]) >= BIN_SECONDS:
                t_start = buf_timestamps[0]
                t_end = t_start + BIN_SECONDS

                idx_end = 0
                for ts in buf_timestamps:
                    if ts < t_end:
                        idx_end += 1
                    else:
                        break

                window_samples = np.array(buf_samples[:idx_end], dtype=float)  # (N, ch_count)
                window_ts = np.array(buf_timestamps[:idx_end], dtype=float)

                # consume buffer
                buf_samples = buf_samples[idx_end:]
                buf_timestamps = buf_timestamps[idx_end:]

                # Compute effective fs from timestamps (robust)
                dt_window = float(window_ts[-1] - window_ts[0]) if len(window_ts) > 1 else 0.0
                fs_eff = float((len(window_ts) - 1) / dt_window) if dt_window > 1e-6 else float("nan")

                # choose fs used
                fs_used = fs_eff if np.isfinite(fs_eff) and fs_eff > 1 else fs_nominal

                # quick sanity stats
                used_block = window_samples[:, use_cols] if use_cols else window_samples
                sig_mean = float(np.nanmean(used_block)) if used_block.size else float("nan")
                sig_std = float(np.nanstd(used_block)) if used_block.size else float("nan")

                feats = {}
                for feat_name, band in BANDS.items():
                    per_ch = []
                    for ci in use_cols:
                        per_ch.append(bandpower(window_samples[:, ci], fs_used, band))
                    feats[feat_name] = float(np.nanmean(per_ch)) if np.any(np.isfinite(per_ch)) else float("nan")

                alpha = feats["eeg_alpha"]
                beta = feats["eeg_beta"]
                theta = feats["eeg_theta"]

                beta_alpha = (beta / alpha) if np.isfinite(beta) and np.isfinite(alpha) and alpha != 0 else float("nan")
                theta_beta = (theta / beta) if np.isfinite(theta) and np.isfinite(beta) and beta != 0 else float("nan")

                t_start_s = float(t_start - t0_lsl)
                t_mid_s = t_start_s + (BIN_SECONDS / 2.0)

                payload = {
                    "ts": dt.datetime.utcnow().isoformat() + "Z",
                    "module": "eeg",
                    "state": "OK",

                    "stream_name": stream_name,

                    "bin_seconds": BIN_SECONDS,
                    "t_start_s": t_start_s,
                    "t_mid_s": t_mid_s,

                    "fs_nominal_hz": fs_nominal,
                    "fs_eff_hz": fs_eff,
                    "fs_used_hz": fs_used,

                    "channel_count": ch_count,
                    "channels_used": [ch_names[i] for i in use_cols],

                    "n_samples": int(window_samples.shape[0]),
                    "sig_mean": sig_mean,
                    "sig_std": sig_std,

                    "eeg_theta": feats["eeg_theta"],
                    "eeg_alpha": feats["eeg_alpha"],
                    "eeg_beta": feats["eeg_beta"],
                    "eeg_beta_alpha_ratio": beta_alpha,
                    "eeg_theta_beta_ratio": theta_beta,

                    "bins_published": bins_published + 1,
                }
                publish(r, payload)
                bins_published += 1

        except KeyboardInterrupt:
            print("[eeg_worker] stopped.")
            break
        except Exception as e:
            publish(r, {
                "ts": dt.datetime.utcnow().isoformat() + "Z",
                "module": "eeg",
                "state": "ERROR",
                "error": str(e),
                "stream_name": stream_name,
            })
            reset_connection_state()
            time.sleep(1.0)


if __name__ == "__main__":
    main()