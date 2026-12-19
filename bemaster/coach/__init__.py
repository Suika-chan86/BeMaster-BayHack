"""Offline, one-utterance coach. The service can never operate a device or start playback."""

import json
import os
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from threading import BoundedSemaphore

from fastapi import APIRouter, HTTPException, Request, Response, WebSocket
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import map_api

HERE = Path(__file__).parent
COMMANDS = json.loads((HERE / "commands.json").read_text(encoding="utf-8"))
PHRASES = {text: name for name, aliases in COMMANDS.items() for text in aliases}
THRESHOLD = 0.80
MAX_BYTES = 16000 * 2 * 6
SLOT = BoundedSemaphore(1)
router = APIRouter(prefix="/api/coach")


class Recognition(BaseModel):
    text: str = Field(max_length=64)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)


def recognize(audio: bytes | None) -> Recognition | None:
    if sys.platform != "win32":
        raise OSError("Chinese Windows speech engine unavailable")
    executable = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = [
        str(executable),
        "-NoProfile",
        "-NonInteractive",
        "-File",
        str(HERE / "recognize.ps1"),
    ]
    if audio is None:
        command.append("-Probe")
    result = subprocess.run(
        command,
        input=audio or b"",
        capture_output=True,
        check=True,
        timeout=8,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return Recognition.model_validate_json(result.stdout.decode("utf-8-sig")) if audio else None


@lru_cache(maxsize=1)
def available() -> bool:
    try:
        recognize(None)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


@router.get("/status")
def status(response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return {
        "available": available(),
        "mapReady": bool(map_api.api_key()),
        "sampleRate": 16000,
        "maxSeconds": 6,
    }


@router.websocket("/realtime")
async def realtime(socket: WebSocket) -> None:
    await map_api.serve(socket, COMMANDS)


@router.post("/recognize")
async def listen(request: Request, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    if request.headers.get("content-type") != "audio/pcm":
        raise HTTPException(415, "需要 16 kHz 单声道 PCM16")
    if request.headers.get("sec-fetch-site") not in (None, "same-origin"):
        raise HTTPException(403, "只接受同源语音")
    pcm = bytearray()
    async for block in request.stream():
        if len(pcm) + len(block) > MAX_BYTES:
            raise HTTPException(413, "每次最长 6 秒")
        pcm.extend(block)
    if len(pcm) < 3200 or len(pcm) % 2:
        raise HTTPException(400, "录音过短或格式不正确")
    if not SLOT.acquire(blocking=False):
        raise HTTPException(429, "识别中，请稍后重试")
    try:
        match = await run_in_threadpool(recognize, bytes(pcm))
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise HTTPException(503, "本机语音识别暂不可用") from exc
    finally:
        SLOT.release()
    if not match or match.confidence < THRESHOLD or match.text not in PHRASES:
        return {"intent": "clarify", "text": ""}
    return {"intent": PHRASES[match.text], "text": match.text}
