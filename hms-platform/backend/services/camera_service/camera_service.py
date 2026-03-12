import base64, time, cv2, redis
import json, datetime as dt
from shared.bus import write_frame_bytes, write_module_state

REDIS_URL = "redis://localhost:6379/0"
OUT_CHANNEL = "hms.frames"
META_CHANNEL = "hms.camera"

CAM_INDEX = 0
FPS = 15
WIDTH, HEIGHT = 640, 360
JPEG_QUALITY = 70

def main():
    r = redis.Redis.from_url(REDIS_URL, decode_responses=False)
    cap = cv2.VideoCapture(CAM_INDEX)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, WIDTH)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, HEIGHT)

    frame_interval = 1.0 / FPS
    last_meta_t = 0.0

    while True:
        t0 = time.time()
        ok, frame = cap.read()
        if not ok:
            time.sleep(0.1)
            continue

        ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY])
        if not ok:
            continue

        # b64 = base64.b64encode(buf.tobytes())
        # r.publish(OUT_CHANNEL, b64)
        write_frame_bytes(buf.tobytes())

        # publish lightweight camera status ~1 Hz
        now = time.time()
        if (now - last_meta_t) >= 1.0:
            meta = {
                "ts": dt.datetime.utcnow().isoformat() + "Z",
                "module": "camera",
                "fps_target": FPS,
                "w": WIDTH,
                "h": HEIGHT,
                "jpeg_quality": JPEG_QUALITY,
                "cam_index": CAM_INDEX,
            }
            # r.publish(META_CHANNEL, json.dumps(meta).encode("utf-8"))
            write_module_state("camera", meta)
            last_meta_t = now

        dt_s = time.time() - t0
        sleep = frame_interval - dt_s
        if sleep > 0:
            time.sleep(sleep)

if __name__ == "__main__":
    main()