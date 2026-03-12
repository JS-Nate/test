import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STATE_DIR = BASE_DIR / "runtime_state"
FRAME_DIR = BASE_DIR / "runtime_frames"

STATE_DIR.mkdir(parents=True, exist_ok=True)
FRAME_DIR.mkdir(parents=True, exist_ok=True)


def write_module_state(module: str, payload: dict):
    path = STATE_DIR / f"{module}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f)


def read_all_states():
    states = {}
    for f in STATE_DIR.glob("*.json"):
        try:
            with open(f, "r", encoding="utf-8") as fh:
                data = json.load(fh)
                states[f.stem] = data
        except Exception:
            pass
    return states


def write_frame_bytes(jpg_bytes: bytes):
    with open(FRAME_DIR / "latest.jpg", "wb") as f:
        f.write(jpg_bytes)


def read_frame_bytes():
    p = FRAME_DIR / "latest.jpg"
    if not p.exists():
        return None
    return p.read_bytes()


def publish_state(module: str, payload: dict):
    write_module_state(module, payload)