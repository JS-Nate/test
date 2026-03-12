# gaze_worker.py
import time
import datetime as dt

import cv2
import dlib
import numpy as np
from scipy.spatial import distance as dist
from pathlib import Path

from shared.bus import read_frame_bytes, write_module_state


# ---------------------------
# Helper functions
# ---------------------------
def eye_aspect_ratio(eye):
    A = dist.euclidean(eye[1], eye[5])
    B = dist.euclidean(eye[2], eye[4])
    C = dist.euclidean(eye[0], eye[3])
    return (A + B) / (2.0 * C)


def get_gaze_direction(eye_roi):
    if eye_roi is None or eye_roi.size == 0:
        return "CENTER"

    gray_eye = cv2.cvtColor(eye_roi, cv2.COLOR_BGR2GRAY)
    _, thresh_eye = cv2.threshold(gray_eye, 70, 255, cv2.THRESH_BINARY)

    h, w = thresh_eye.shape
    if w < 2:
        return "CENTER"

    left_side = thresh_eye[:, 0:int(w / 2)]
    right_side = thresh_eye[:, int(w / 2):]

    left_white = cv2.countNonZero(left_side)
    right_white = cv2.countNonZero(right_side)

    gaze_ratio = 1.0 if left_white == 0 else (right_white / left_white)

    if gaze_ratio < 0.8:
        return "RIGHT"
    elif gaze_ratio > 1.2:
        return "LEFT"
    return "CENTER"


def decode_jpeg_bytes(frame_bytes: bytes):
    try:
        arr = np.frombuffer(frame_bytes, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        return frame
    except Exception:
        return None


# ---------------------------
# Config
# ---------------------------
EYE_AR_THRESH = 0.2
EYE_AR_CONSEC_FRAMES = 3
EYES_CLOSED_ALARM_S = 5.0

# Dlib setup
detector = dlib.get_frontal_face_detector()
# predictor = dlib.shape_predictor("shape_predictor_68_face_landmarks.dat")

MODEL_PATH = Path(__file__).parent / "shape_predictor_68_face_landmarks.dat"
predictor = dlib.shape_predictor(str(MODEL_PATH))

(lStart, lEnd) = (36, 42)
(rStart, rEnd) = (42, 48)


def main():
    blink_counter = 0
    total_blinks = 0
    blink_start_time = None
    alarm_triggered = False

    # FPS tracking
    last_t = time.time()
    frame_count = 0
    fps = 0.0

    # Track last frame to avoid reprocessing same file forever
    last_frame_bytes = None

    while True:
        frame_bytes = read_frame_bytes()

        if not frame_bytes:
            time.sleep(0.01)
            continue

        # Skip if same frame as last loop
        if frame_bytes == last_frame_bytes:
            time.sleep(0.01)
            continue
        last_frame_bytes = frame_bytes

        frame = decode_jpeg_bytes(frame_bytes)
        if frame is None:
            continue

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = detector(gray, 0)

        # default outputs if no face
        current_state = "NO_FACE"
        ear = None
        gaze_direction = "CENTER"
        eyes_closed_s = 0.0
        alarm = False

        for face in faces:
            shape = predictor(gray, face)
            shape_np = np.zeros((68, 2), dtype="int")
            for i in range(68):
                shape_np[i] = (shape.part(i).x, shape.part(i).y)

            leftEye = shape_np[lStart:lEnd]
            rightEye = shape_np[rStart:rEnd]

            leftEAR = eye_aspect_ratio(leftEye)
            rightEAR = eye_aspect_ratio(rightEye)
            ear = (leftEAR + rightEAR) / 2.0

            # Blink counting
            if ear < EYE_AR_THRESH:
                blink_counter += 1
            else:
                if blink_counter >= EYE_AR_CONSEC_FRAMES:
                    total_blinks += 1
                blink_counter = 0

            # Continuous closure alarm
            if ear < EYE_AR_THRESH:
                if blink_start_time is None:
                    blink_start_time = dt.datetime.now()
                else:
                    eyes_closed_s = (dt.datetime.now() - blink_start_time).total_seconds()
                    if eyes_closed_s >= EYES_CLOSED_ALARM_S and not alarm_triggered:
                        alarm_triggered = True
            else:
                blink_start_time = None
                alarm_triggered = False
                eyes_closed_s = 0.0

            alarm = bool(alarm_triggered)

            # Gaze direction
            (l_x, l_y, l_w, l_h) = cv2.boundingRect(leftEye)
            left_eye_roi = frame[l_y:l_y + l_h, l_x:l_x + l_w]

            (r_x, r_y, r_w, r_h) = cv2.boundingRect(rightEye)
            right_eye_roi = frame[r_y:r_y + r_h, r_x:r_x + r_w]

            left_gaze = get_gaze_direction(left_eye_roi)
            right_gaze = get_gaze_direction(right_eye_roi)
            gaze_direction = left_gaze if left_gaze == right_gaze else "CENTER"

            current_state = "Blinking" if ear < EYE_AR_THRESH else gaze_direction
            break  # only first face

        # FPS calc
        frame_count += 1
        now = time.time()
        if now - last_t >= 1.0:
            fps = frame_count / (now - last_t)
            frame_count = 0
            last_t = now

        payload = {
            "ts": dt.datetime.utcnow().isoformat() + "Z",
            "module": "gaze",
            "state": current_state,
            "gaze": gaze_direction,
            "ear": ear,
            "blinks_total": total_blinks,
            "eyes_closed_s": round(eyes_closed_s, 3),
            "alarm": alarm,
            "face_count": len(faces),
            "fps": round(float(fps), 2),
        }

        write_module_state("gaze", payload)


if __name__ == "__main__":
    main()