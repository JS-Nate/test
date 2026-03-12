import asyncio
import base64
import json
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, Optional, Set
from shared.bus import read_all_states, read_frame_bytes
from fastapi import FastAPI, HTTPException, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import redis.asyncio as redis

from services.session_recorder.session_recorder import SessionRecorder

REDIS_URL = "redis://localhost:6379/0"

CHANNELS = [
    "hms.gaze",
    "hms.posture",
    "hms.emotion",
    "hms.stress",
    "hms.mouse",
    "hms.camera",
    "hms.hr",
    "hms.eeg",
    "hms.voice",
    # "hms.pi",
]

STALE_AFTER_S = 3.0

latest_by_module: Dict[str, Dict[str, Any]] = {}
last_seen: Dict[str, float] = {}

clients: Set[WebSocket] = set()
broadcast_q: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=1000)

LATEST_JPEG: Optional[bytes] = None


def get_current_state_snapshot() -> Dict[str, Any]:
    # return {
    #     "ts": time.time(),
    #     "modules": latest_by_module,
    # }

    return {
        "ts": time.time(),
        "modules": read_all_states(),
    }





recorder = SessionRecorder(
    output_dir=Path("../session_outputs"),
    state_getter=get_current_state_snapshot,
)


class SessionStartRequest(BaseModel):
    session_name: str


def _safe_json_loads(raw: bytes) -> Dict[str, Any] | None:
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None


async def redis_subscriber_task():
    while True:
        r = None
        pubsub = None
        try:
            print("[gateway] Connecting to Redis (modules).")
            r = redis.Redis.from_url(REDIS_URL)
            pubsub = r.pubsub()
            await pubsub.subscribe(*CHANNELS)
            print("[gateway] Subscribed to channels:", CHANNELS)

            async for msg in pubsub.listen():
                if msg is None:
                    continue
                if msg.get("type") != "message":
                    continue

                data_raw = msg.get("data")
                if not isinstance(data_raw, (bytes, bytearray)):
                    continue

                payload = _safe_json_loads(data_raw)
                if not payload:
                    continue

                module = payload.get("module")
                if not module:
                    channel = msg.get("channel", b"").decode("utf-8")
                    module = channel.split(".")[-1] if channel else "unknown"
                    payload["module"] = module

                now = time.time()
                last_seen[module] = now
                latest_by_module[module] = payload

                try:
                    broadcast_q.put_nowait(payload)
                except asyncio.QueueFull:
                    pass

        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"[gateway] Redis modules error: {e}")
            await asyncio.sleep(1)
        finally:
            try:
                if pubsub is not None:
                    await pubsub.close()
            except Exception:
                pass
            try:
                if r is not None:
                    await r.aclose()
            except Exception:
                pass


async def redis_frame_subscriber_task():
    global LATEST_JPEG

    while True:
        r = None
        pubsub = None
        try:
            print("[gateway] Connecting to Redis (frames).")
            r = redis.Redis.from_url(REDIS_URL)
            pubsub = r.pubsub()
            await pubsub.subscribe("hms.frames")
            print("[gateway] Subscribed to channel: hms.frames")

            async for msg in pubsub.listen():
                if msg is None:
                    continue
                if msg.get("type") != "message":
                    continue

                data_raw = msg.get("data")
                if not isinstance(data_raw, (bytes, bytearray)):
                    continue

                try:
                    LATEST_JPEG = base64.b64decode(data_raw)
                except Exception:
                    pass

        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"[gateway] Redis frames error: {e}")
            await asyncio.sleep(1)
        finally:
            try:
                if pubsub is not None:
                    await pubsub.close()
            except Exception:
                pass
            try:
                if r is not None:
                    await r.aclose()
            except Exception:
                pass


async def broadcaster_task():
    while True:
        payload = await broadcast_q.get()

        dead: Set[WebSocket] = set()
        for ws in list(clients):
            try:
                await ws.send_json({"type": "update", "payload": payload})
            except Exception:
                dead.add(ws)

        for ws in dead:
            clients.discard(ws)


subscriber_task = None
frames_task = None
bcast_task = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global subscriber_task, frames_task, bcast_task

    print("[gateway] Starting background tasks.")
    # subscriber_task = asyncio.create_task(redis_subscriber_task())
    # frames_task = asyncio.create_task(redis_frame_subscriber_task())
    bcast_task = asyncio.create_task(broadcaster_task())

    yield

    print("[gateway] Shutting down background tasks.")
    for t in (subscriber_task, frames_task, bcast_task):
        if t is None:
            continue
        t.cancel()
    for t in (subscriber_task, frames_task, bcast_task):
        if t is None:
            continue
        try:
            await t
        except asyncio.CancelledError:
            pass


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# @app.get("/state")
# async def get_state():
#     return {
#         "ts": time.time(),
#         "modules": latest_by_module,
#     }

@app.get("/state")
async def get_state():
    return {
        "ts": time.time(),
        "modules": read_all_states(),
    }




@app.get("/health")
async def get_health():
    now = time.time()
    health = {}

    expected_modules = {c.split(".")[-1] for c in CHANNELS}
    for m in sorted(expected_modules | set(last_seen.keys())):
        age = (now - last_seen[m]) if m in last_seen else None
        health[m] = {
            "seen": m in last_seen,
            "age_s": round(age, 3) if age is not None else None,
            "stale": (age is None) or (age > STALE_AFTER_S),
        }

    return {
        "ts": now,
        "stale_after_s": STALE_AFTER_S,
        "health": health,
    }


@app.get("/session/status")
async def session_status():
    return recorder.status()


@app.post("/session/start")
async def start_session(req: SessionStartRequest):
    try:
        return await recorder.start(req.session_name)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/session/stop")
async def stop_session():
    try:
        return await recorder.stop()
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/camera/latest.jpg")
async def camera_latest_jpg():
    # if not LATEST_JPEG:
    img = read_frame_bytes()
    if not img:
        return Response(content=b"", media_type="image/jpeg", status_code=204)
    # return Response(content=LATEST_JPEG, media_type="image/jpeg")
    return Response(content=img, media_type="image/jpeg")


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    clients.add(ws)

    await ws.send_json({"type": "snapshot", "payload": latest_by_module})

    try:
        while True:
            await asyncio.sleep(60)
    except WebSocketDisconnect:
        pass
    finally:
        clients.discard(ws)