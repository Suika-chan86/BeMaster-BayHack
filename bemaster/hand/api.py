"""Loopback-only R17 control. A socket owns exactly one operation."""

import asyncio
import logging
import threading
from contextlib import closing, suppress
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from serial.tools import list_ports

from bemaster.score.models import Data

from .actions import Calibration
from .bus import Bus
from .catalog import verify
from .session import Session
from .timeline import Cycle, Playback

router = APIRouter()
CONFIG = Path(__file__).resolve().parents[2] / "data/right-hand.json"
log = logging.getLogger(__name__)
device = threading.Lock()
fault = ""


class Pulse(Data):
    op: Literal["pulse"]
    elapsed: float | None


def load() -> Calibration:
    if not CONFIG.is_file():
        raise ValueError("尚未配置 data/right-hand.json，当前仅可模拟或读取设备")
    try:
        return Calibration.model_validate_json(CONFIG.read_bytes())
    except ValidationError as exc:
        first = exc.errors()[0]
        field = ".".join(map(str, first["loc"]))
        raise ValueError(f"请检查标定 {field} · {first['msg']}") from exc


def inspect() -> dict:
    """No implicit serial activity when loading the site or opening a panel."""
    try:
        hand = load()
        port, identity = hand.port, hand.serial_number
    except ValueError as exc:
        hand = None
        reason = str(exc)
        ports = [
            p
            for p in list_ports.comports()
            if (p.vid, p.pid) == (0x10C4, 0xEA60) and p.serial_number
        ]
        if len(ports) != 1:
            raise ValueError(f"{reason}。未找到唯一的 CP210x") from exc
        port, identity = ports[0].device, ports[0].serial_number
    with closing(Bus(port, identity)) as bus:
        positions = bus.inspect()
    if hand:
        for j in hand.joints:
            pos = positions[j.id]
            if not j.low <= pos <= j.high or abs(j.home - pos) > 4:
                reason = f"M{j.id} 未在标定起点，断电核对后再试"
                hand = None
                break
    return {
        "op": "inspected",
        "positions": [positions[i] for i in range(1, 7)],
        "calibration": hand.version if hand else None,
        "fingering": hand.fingering if hand else None,
        "detail": f"右手 · {hand.instrument} · {hand.version}" if hand else reason,
    }


def trusted(socket: WebSocket) -> bool:
    host = socket.headers.get("host", "")
    return (
        socket.client is not None
        and socket.client.host in ("127.0.0.1", "::1")
        and host.partition(":")[0] in ("localhost", "127.0.0.1")
        and socket.headers.get("origin") == "http://" + host
    )


async def stream(socket: WebSocket, session: Session):
    loop = asyncio.get_running_loop()
    messages = asyncio.Queue()

    async def receiver():
        while True:
            msg = await socket.receive_json()
            if msg == {"op": "stop"}:
                session.cancel.set()
                return
            session.pulse(Pulse.model_validate(msg).elapsed)

    async def sender():
        while True:
            await socket.send_json(await messages.get())

    def report(frame):
        loop.call_soon_threadsafe(messages.put_nowait, frame)

    worker = asyncio.create_task(asyncio.to_thread(session.run, report))
    network = [asyncio.create_task(receiver()), asyncio.create_task(sender())]
    try:
        done, _ = await asyncio.wait([worker, *network], return_when=asyncio.FIRST_COMPLETED)
        for task in network:
            if task in done:
                task.result()
    finally:
        session.cancel.set()
        for task in network:
            task.cancel()
        await asyncio.gather(*network, return_exceptions=True)
        # A stop is not acknowledged until all six releases have been checked.
        await asyncio.shield(worker)


@router.websocket("/ws/hand")
async def hand_control(socket: WebSocket):
    global fault
    if not trusted(socket):
        await socket.close(code=1008)
        return
    await socket.accept()
    running = False
    acquired = False
    try:
        msg = await asyncio.wait_for(socket.receive_json(), timeout=5)
        acquired = device.acquire(blocking=False)
        if not acquired:
            raise ValueError("已有台架会话，请先停止")
        if msg == {"op": "reset", "powerOff": True}:
            fault = ""
            result = {"op": "reset"}
        elif fault:
            raise ValueError(fault)
        elif msg == {"op": "inspect"}:
            result = await asyncio.to_thread(inspect)
        else:
            hand = load()
            if isinstance(msg, dict) and msg.get("op") == "cycle":
                session = Session(hand, Cycle.model_validate(msg))
            else:
                playback = Playback.model_validate(msg)
                verify(playback)
                session = Session(hand, playback)
            running = True
            await stream(socket, session)
            running = False
            result = {"op": "released"}
    except (Exception, asyncio.CancelledError) as exc:
        if isinstance(exc, ValidationError):
            detail = "联动参数或时钟无效"
        elif isinstance(exc, WebSocketDisconnect | asyncio.CancelledError):
            detail = "台架连接已断开，请核对动力"
        elif isinstance(exc, OSError):
            detail = f"串口不可用，请先断开其他调试台并核对转发状态 · {exc}"
        else:
            detail = str(exc) or "台架请求超时"
        if running:
            fault = detail
            log.warning("Right hand fault: %s", detail)
        if isinstance(exc, asyncio.CancelledError):
            raise
        result = {"op": "fault", "detail": detail}
    finally:
        if acquired:
            device.release()
    with suppress(WebSocketDisconnect, RuntimeError):
        await socket.send_json(result)
        await socket.close()
