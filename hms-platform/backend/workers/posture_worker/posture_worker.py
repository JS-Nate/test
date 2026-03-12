import time
import datetime as dt
import cv2
import numpy as np

from shared.bus import read_frame_bytes, write_module_state

# =========================
# Config
# =========================
TARGET_FPS = 8.0
FRAME_INTERVAL = 1.0 / TARGET_FPS

MOVEMENT_CENTER_THRESHOLD = 0.03     # normalized center movement
MOVEMENT_SIZE_THRESHOLD = 0.04       # normalized face-size movement
POSTURE_STREAK_THRESHOLD = 30

BASELINE_ALPHA = 0.08                # slow baseline update
FACE_SIZE_MIN = (60, 60)

# =========================
# OpenCV detectors
# =========================
face_cascade = cv2.CascadeClassifier(
    cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
)

# Optional: upper body cascade can help in some cases if installed
upperbody_cascade = cv2.CascadeClassifier(
    cv2.data.haarcascades + "haarcascade_upperbody.xml"
)

# =========================
# State
# =========================
baseline_face_area = None
baseline_face_center_y = None
prev_face_area = None
prev_face_center = None
bad_posture_streak = 0

last_fps_time = time.time()
frame_counter = 0
fps = 0.0

# =========================
# Helpers
# =========================
def decode_jpeg_bytes(frame_bytes: bytes):
    try:
        arr = np.frombuffer(frame_bytes, dtype=np.uint8)
        return cv2.imdecode(arr, cv2.IMREAD_COLOR)
    except Exception:
        return None


def largest_box(boxes):
    if len(boxes) == 0:
        return None
    return max(boxes, key=lambda b: b[2] * b[3])


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def evaluate_posture(frame, face_box):
    """
    Heuristic posture estimate using face location/size.
    This is not true skeletal posture tracking, but it gives
    stable HMS-style outputs without MediaPipe.
    """
    global baseline_face_area, baseline_face_center_y

    h, w = frame.shape[:2]
    x, y, fw, fh = face_box

    cx = (x + fw / 2.0) / w
    cy = (y + fh / 2.0) / h
    face_area_norm = (fw * fh) / float(w * h)

    # Initialize baselines
    if baseline_face_area is None:
        baseline_face_area = face_area_norm
    else:
        baseline_face_area = (
            (1.0 - BASELINE_ALPHA) * baseline_face_area
            + BASELINE_ALPHA * face_area_norm
        )

    if baseline_face_center_y is None:
        baseline_face_center_y = cy
    else:
        baseline_face_center_y = (
            (1.0 - BASELINE_ALPHA) * baseline_face_center_y
            + BASELINE_ALPHA * cy
        )

    # Heuristics
    posture = "Good"

    # Head appears lower than usual -> possible slouching
    if cy > baseline_face_center_y + 0.08:
        posture = "Bad - Slouching"

    # Face appears significantly larger than usual -> leaning forward
    elif face_area_norm > baseline_face_area * 1.22:
        posture = "Bad - Forward Head"

    return posture, cx, cy, face_area_norm


def compute_movement_status(cx, cy, face_area_norm):
    global prev_face_center, prev_face_area, bad_posture_streak

    if prev_face_center is None:
        prev_face_center = (cx, cy)
    if prev_face_area is None:
        prev_face_area = face_area_norm

    center_dx = abs(cx - prev_face_center[0])
    center_dy = abs(cy - prev_face_center[1])
    center_shift = float(np.sqrt(center_dx ** 2 + center_dy ** 2))
    size_change = abs(face_area_norm - prev_face_area)

    prev_face_center = (cx, cy)
    prev_face_area = face_area_norm

    depth_change = size_change

    if center_shift > MOVEMENT_CENTER_THRESHOLD or size_change > MOVEMENT_SIZE_THRESHOLD:
        movement_status = "Moving Around"
    elif bad_posture_streak >= POSTURE_STREAK_THRESHOLD:
        movement_status = "Prolonged Bad Posture"
    else:
        movement_status = "Sitting Still"

    return movement_status, depth_change


def main():
    global fps, frame_counter, last_fps_time, bad_posture_streak

    last_frame_bytes = None

    while True:
        t0 = time.time()

        try:
            frame_bytes = read_frame_bytes()
            if not frame_bytes:
                time.sleep(0.01)
                continue

            if frame_bytes == last_frame_bytes:
                time.sleep(0.005)
                continue
            last_frame_bytes = frame_bytes

            frame = decode_jpeg_bytes(frame_bytes)
            if frame is None:
                continue

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

            faces = face_cascade.detectMultiScale(
                gray,
                scaleFactor=1.1,
                minNeighbors=5,
                minSize=FACE_SIZE_MIN
            )

            posture = "Unknown"
            movement_status = "Unknown"
            depth_change = 0.0
            has_pose = False

            face_box = largest_box(faces)

            if face_box is not None:
                has_pose = True

                posture, cx, cy, face_area_norm = evaluate_posture(frame, face_box)

                if "Bad" in posture:
                    bad_posture_streak += 1
                else:
                    bad_posture_streak = 0

                movement_status, depth_change = compute_movement_status(
                    cx, cy, face_area_norm
                )
            else:
                bad_posture_streak = 0
                posture = "Unknown"
                movement_status = "No Face"
                has_pose = False
                depth_change = 0.0

            frame_counter += 1
            now = time.time()
            if now - last_fps_time >= 1.0:
                fps = frame_counter / (now - last_fps_time)
                frame_counter = 0
                last_fps_time = now

            payload = {
                "ts": dt.datetime.utcnow().isoformat() + "Z",
                "module": "posture",
                "posture": posture,
                "movement_status": movement_status,
                "bad_posture_streak": bad_posture_streak,
                "depth_change": round(float(depth_change), 3),
                "has_pose": has_pose,
                "fps": round(float(fps), 2),
            }

            write_module_state("posture", payload)

            elapsed = time.time() - t0
            if elapsed < FRAME_INTERVAL:
                time.sleep(FRAME_INTERVAL - elapsed)

        except Exception as e:
            payload = {
                "ts": dt.datetime.utcnow().isoformat() + "Z",
                "module": "posture",
                "posture": "error",
                "movement_status": "error",
                "bad_posture_streak": 0,
                "depth_change": 0.0,
                "has_pose": False,
                "fps": round(float(fps), 2),
                "error": str(e),
            }
            try:
                write_module_state("posture", payload)
            except Exception:
                pass
            time.sleep(0.2)


if __name__ == "__main__":
    main()