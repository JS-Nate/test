# emotion_worker.py
# this is the original emotion worker using DeepFace
import os
import time
import datetime as dt

import cv2
import numpy as np
from deepface import DeepFace

from shared.bus import read_frame_bytes, write_module_state

# Quiet TensorFlow
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "2"

# =========================
# Emotion settings
# =========================
TARGET_HZ = 1.0              # run DeepFace once per second
FRAME_INTERVAL = 1.0 / TARGET_HZ
FACE_SIZE_MIN = (40, 40)     # skip tiny faces

# Haar is fine here (cheap)
face_cascade = cv2.CascadeClassifier(
    cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
)


def decode_jpeg_bytes(frame_bytes):
    try:
        arr = np.frombuffer(frame_bytes, dtype=np.uint8)
        return cv2.imdecode(arr, cv2.IMREAD_COLOR)
    except Exception:
        return None


def analyze_emotion(face_roi):
    try:
        result = DeepFace.analyze(
            face_roi,
            actions=["emotion"],
            enforce_detection=False
        )
        return result[0]["dominant_emotion"]
    except Exception:
        return "error"


def main():
    last_run = 0.0
    last_frame_bytes = None

    while True:
        now = time.time()
        if (now - last_run) < FRAME_INTERVAL:
            time.sleep(0.01)
            continue

        frame_bytes = read_frame_bytes()
        if not frame_bytes:
            time.sleep(0.01)
            continue

        # optional: skip if camera frame hasn't changed
        if frame_bytes == last_frame_bytes:
            time.sleep(0.01)
            continue
        last_frame_bytes = frame_bytes

        frame = decode_jpeg_bytes(frame_bytes)
        last_run = now

        if frame is None:
            continue

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        rgb = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)

        faces = face_cascade.detectMultiScale(
            gray,
            scaleFactor=1.1,
            minNeighbors=5,
            minSize=FACE_SIZE_MIN
        )

        emotion = "no_face"

        if len(faces) > 0:
            # Use first face only
            x, y, w, h = faces[0]
            face_roi = rgb[y:y+h, x:x+w]
            emotion = analyze_emotion(face_roi)

        payload = {
            "ts": dt.datetime.utcnow().isoformat() + "Z",
            "module": "emotion",
            "emotion": emotion,
            "face_count": int(len(faces)),
            "hz": TARGET_HZ
        }

        write_module_state("emotion", payload)


if __name__ == "__main__":
    main()