import time
import math
import datetime as dt
import threading

from pynput import mouse

from shared.bus import write_module_state

# =========================
# Mouse worker settings
# =========================
TARGET_HZ = 10.0
PUBLISH_INTERVAL = 1.0 / TARGET_HZ

IDLE_THRESHOLD_S = 2.0
MICRO_MOVE_PX = 3.0
MOVE_EPS_PX = 0.5

# Optional smoothing for speed
SPEED_EWMA_ALPHA = 0.25


class MouseState:
    def __init__(self):
        self.lock = threading.Lock()

        # Latest raw position as captured by OS callbacks
        self.x = None
        self.y = None
        self.last_event_t = None

        # Counters
        self.move_events_total = 0
        self.clicks_total = 0
        self.scroll_events_total = 0
        self.micro_moves_total = 0

        # Last "event" position to detect micro-moves
        self._prev_event_x = None
        self._prev_event_y = None

    def on_move(self, x, y):
        now = time.time()
        with self.lock:
            self.x = float(x)
            self.y = float(y)
            self.last_event_t = now
            self.move_events_total += 1

            if self._prev_event_x is not None and self._prev_event_y is not None:
                dist = math.hypot(self.x - self._prev_event_x, self.y - self._prev_event_y)
                if dist < MICRO_MOVE_PX:
                    self.micro_moves_total += 1

            self._prev_event_x = self.x
            self._prev_event_y = self.y

    def on_click(self, x, y, button, pressed):
        # Count only press events to avoid double-counting press+release
        if pressed:
            with self.lock:
                self.clicks_total += 1

    def on_scroll(self, x, y, dx, dy):
        with self.lock:
            self.scroll_events_total += 1

    def snapshot(self):
        with self.lock:
            return {
                "x": self.x,
                "y": self.y,
                "last_event_t": self.last_event_t,
                "move_events_total": self.move_events_total,
                "clicks_total": self.clicks_total,
                "scroll_events_total": self.scroll_events_total,
                "micro_moves_total": self.micro_moves_total,
            }


def main():
    state = MouseState()

    # Start OS-level mouse listener (non-blocking)
    listener = mouse.Listener(
        on_move=state.on_move,
        on_click=state.on_click,
        on_scroll=state.on_scroll
    )
    listener.start()

    # Worker-level derived quantities (computed at publish rate)
    last_pub_t = time.time()

    last_pub_x = None
    last_pub_y = None

    # For jerkiness (direction change): keep previous velocity vector
    prev_vx = None
    prev_vy = None

    # Smoothed speed
    speed_ewma = 0.0

    while True:
        now = time.time()
        if (now - last_pub_t) < PUBLISH_INTERVAL:
            time.sleep(0.005)
            continue

        snap = state.snapshot()

        x = snap["x"]
        y = snap["y"]
        last_event_t = snap["last_event_t"]

        # If we've never seen mouse coordinates yet, publish "no_data" state
        if x is None or y is None or last_event_t is None:
            payload = {
                "ts": dt.datetime.utcnow().isoformat() + "Z",
                "module": "mouse",
                "state": "NO_DATA",
                "hz": TARGET_HZ
            }
            write_module_state("mouse", payload)
            last_pub_t = now
            continue

        dt_s = max(now - last_pub_t, 1e-6)

        dx = 0.0
        dy = 0.0
        dist_px = 0.0
        inst_speed = 0.0

        if last_pub_x is not None and last_pub_y is not None:
            dx = x - last_pub_x
            dy = y - last_pub_y
            dist_px = math.hypot(dx, dy)

            # Guard tiny noise
            if dist_px >= MOVE_EPS_PX:
                inst_speed = dist_px / dt_s
            else:
                inst_speed = 0.0

        # EWMA smooth speed
        speed_ewma = (SPEED_EWMA_ALPHA * inst_speed) + ((1.0 - SPEED_EWMA_ALPHA) * speed_ewma)

        # "Jerkiness" proxy: direction change angle (radians) between velocity vectors
        jerk_rad = 0.0
        vx = dx / dt_s
        vy = dy / dt_s
        if prev_vx is not None and prev_vy is not None:
            mag1 = math.hypot(prev_vx, prev_vy)
            mag2 = math.hypot(vx, vy)
            if mag1 > 0 and mag2 > 0:
                dot = (prev_vx * vx) + (prev_vy * vy)
                cos_theta = dot / (mag1 * mag2)
                cos_theta = max(min(cos_theta, 1.0), -1.0)
                jerk_rad = math.acos(cos_theta)

        if math.hypot(vx, vy) > 0:
            prev_vx, prev_vy = vx, vy

        idle_s = max(0.0, now - last_event_t)
        is_idle = idle_s > IDLE_THRESHOLD_S

        payload = {
            "ts": dt.datetime.utcnow().isoformat() + "Z",
            "module": "mouse",
            "hz": TARGET_HZ,

            # Raw position
            "x": x,
            "y": y,

            # Motion since last publish
            "dx": dx,
            "dy": dy,
            "dist_px": dist_px,
            "dt_s": dt_s,

            # Speed & smooth speed
            "speed_px_s": inst_speed,
            "speed_ewma_px_s": speed_ewma,

            # Jerkiness proxy (direction change)
            "jerk_rad": jerk_rad,

            # Idle signal
            "idle": bool(is_idle),
            "idle_s": idle_s,

            # Counters
            "move_events_total": int(snap["move_events_total"]),
            "clicks_total": int(snap["clicks_total"]),
            "scroll_events_total": int(snap["scroll_events_total"]),
            "micro_moves_total": int(snap["micro_moves_total"]),
        }

        write_module_state("mouse", payload)

        # Update publish baselines
        last_pub_t = now
        last_pub_x = x
        last_pub_y = y


if __name__ == "__main__":
    main()