from __future__ import annotations

import asyncio
import csv
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional


CSV_COLUMNS = [
    "timestamp",
    "room_temperature",
    "room_pressure",
    "room_humidity",
    "room_light_intensity",
    "skin_temperature",
    "light_temperature",
    "heart_rate",
    "eye_tracking",
    "room_noise",
    "mouse_movement",
    "body_posture",
    "body_movement",
    "voice",
    "face_emotion",
    "task_timestamp",
    "eeg_theta",
    "eeg_alpha",
    "eeg_beta",
    "task",
]


def safe_filename(name: str) -> str:
    name = (name or "").strip()
    if not name:
        raise ValueError("CSV name cannot be empty.")
    name = re.sub(r"[<>:\"/\\\\|?*]+", "_", name)
    name = re.sub(r"\s+", "_", name)
    if not name.lower().endswith(".csv"):
        name += ".csv"
    return name


def now_str() -> str:
    return datetime.now().strftime("%m/%d/%Y %H:%M:%S")


@dataclass
class SessionRecorder:
    output_dir: Path
    state_getter: Any

    active: bool = False
    session_name: Optional[str] = None
    rows: List[Dict[str, Any]] = field(default_factory=list)
    task: Optional[asyncio.Task] = None
    started_at: Optional[str] = None

    def __post_init__(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)

    async def start(self, session_name: str) -> Dict[str, Any]:
        if self.active:
            raise RuntimeError("A recording session is already active.")

        clean_name = safe_filename(session_name)

        self.active = True
        self.session_name = clean_name
        self.rows = []
        self.started_at = datetime.now().isoformat()

        self.task = asyncio.create_task(self._record_loop())
        return {
            "ok": True,
            "active": True,
            "session_name": self.session_name,
            "started_at": self.started_at,
        }

    async def stop(self) -> Dict[str, Any]:
        if not self.active:
            raise RuntimeError("No recording session is active.")

        self.active = False

        if self.task:
            await self.task
            self.task = None

        file_path = self.output_dir / self.session_name
        self._write_csv(file_path, self.rows)

        result = {
            "ok": True,
            "active": False,
            "session_name": self.session_name,
            "row_count": len(self.rows),
            "file_path": str(file_path),
        }

        self.session_name = None
        self.rows = []
        self.started_at = None
        return result

    def status(self) -> Dict[str, Any]:
        return {
            "active": self.active,
            "session_name": self.session_name,
            "started_at": self.started_at,
            "rows_buffered": len(self.rows),
        }

    async def _record_loop(self) -> None:
        while self.active:
            try:
                state = self.state_getter()
                row = self._state_to_row(state)
                self.rows.append(row)
            except Exception as exc:
                print(f"[session_recorder] row capture failed: {exc}")
            await asyncio.sleep(1.0)

    def _write_csv(self, file_path: Path, rows: List[Dict[str, Any]]) -> None:
        with open(file_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
            writer.writeheader()
            for row in rows:
                writer.writerow(row)

    def _state_to_row(self, state: Dict[str, Any]) -> Dict[str, Any]:
        modules = state.get("modules", {}) if isinstance(state, dict) else {}

        env = modules.get("environment", {}) or {}
        hr = modules.get("hr", {}) or {}
        gaze = modules.get("gaze", {}) or {}
        posture = modules.get("posture", {}) or {}
        emotion = modules.get("emotion", {}) or {}
        eeg = modules.get("eeg", {}) or {}
        mouse = modules.get("mouse", {}) or {}
        voice = modules.get("voice", {}) or {}
        task_mod = modules.get("task", {}) or {}

        row = {col: "" for col in CSV_COLUMNS}
        row["timestamp"] = now_str()

        row["room_temperature"] = env.get("room_temperature", "")
        row["room_pressure"] = env.get("room_pressure", "")
        row["room_humidity"] = env.get("room_humidity", "")
        row["room_light_intensity"] = env.get("room_light_intensity", "")
        row["skin_temperature"] = env.get("skin_temperature", "")
        row["light_temperature"] = env.get("light_temperature", "")
        row["room_noise"] = env.get("room_noise", "")

        row["heart_rate"] = hr.get("hr_bpm", "")
        row["eye_tracking"] = gaze.get("gaze", gaze.get("state", ""))

        mouse_speed = mouse.get("speed_ewma_px_s", "")
        if mouse_speed == "":
            row["mouse_movement"] = ""
        else:
            try:
                row["mouse_movement"] = "active" if float(mouse_speed) > 0 else "idle"
            except Exception:
                row["mouse_movement"] = mouse_speed

        row["body_posture"] = posture.get("posture", "")
        row["body_movement"] = posture.get("movement_status", "")
        row["voice"] = voice.get("voice", voice.get("state", ""))
        row["face_emotion"] = emotion.get("emotion", "")

        # Match your current EEG payload naming
        row["eeg_theta"] = eeg.get("eeg_theta", eeg.get("theta", ""))
        row["eeg_alpha"] = eeg.get("eeg_alpha", eeg.get("alpha", ""))
        row["eeg_beta"] = eeg.get("eeg_beta", eeg.get("beta", ""))

        row["task_timestamp"] = task_mod.get("task_timestamp", "")
        row["task"] = task_mod.get("task", "")

        return row