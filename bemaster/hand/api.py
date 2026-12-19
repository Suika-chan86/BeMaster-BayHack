"""Loopback-only R17 control. A socket owns exactly one operation."""

import asyncio
import json
import logging
import threading
import time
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
from .draft import Capture, Draft
from .homing import TICKET_SECONDS, HomeRequest, Homing, Inspection
from .session import Session
from .timeline import Cycle, Playback

router = APIRouter()
CONFIG = Path(__file__).resolve().parents[2] / "data/right-hand.json"
log = logging.getLogger(__name__)
device = threading.Lock()
fault = ""
last_check: Inspection | None = None


class Pulse(Data):
    op: Literal["pulse"]
    elapsed: float | None


def profile() -> Calibration | Draft:
    if not CONFIG.is_file():
        raise ValueError("尚未配置 data/right-hand.json，当前仅可模拟或读取设备")
    raw = CONFIG.read_bytes()
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and data.get("bench_verified") is False:
            return Draft.read(raw)
        return Calibration.model_validate_json(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        field = ".".join(map(str, first["loc"]))
        raise ValueError(f"请检查标定 {field} · {first['msg']}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError("请检查 data/right-hand.json 的 JSON 格式") from exc


def load() -> Calibration:
    hand = profile()
    if isinstance(hand, Draft):
        raise TypeError("当前为位置采集模式，实测标定未确认，禁止驱动")
    return hand


def inspect(capture: Capture | None = None) -> tuple[dict, Inspection | None]:
    """Sample only on request. Recording never prepares, powers or moves a joint."""
    hand = profile() if CONFIG.exists() else None
    if capture and (not isinstance(hand, Draft) or hand.revision != capture.revision):
        raise ValueError("调试配置已变，请重新读取设备")
    if hand is None:
        ports = [
            p
            for p in list_ports.comports()
            if (p.vid, p.pid) == (0x10C4, 0xEA60) and p.serial_number
        ]
        if len(ports) != 1:
            raise ValueError("未找到唯一的 CP210x，请核对设备")
        port, identity = ports[0].device, ports[0].serial_number
    else:
        port, identity = hand.port, hand.serial_number
    with closing(Bus(port, identity)) as bus:
        positions = bus.inspect()
        if capture:
            time.sleep(0.08)
            again = bus.inspect()
            for i in range(1, 7):
                if abs(again[i] - positions[i]) > 2:
                    raise ValueError(f"M{i} 位置尚未稳定，本次未保存")
            positions = again
    reply = {
        "op": "inspected",
        "positions": [positions[i] for i in range(1, 7)],
        "calibration": None,
        "fingering": None,
        "detail": "尚未配置 data/right-hand.json，当前仅可模拟或读取设备",
    }
    if isinstance(hand, Draft):
        if capture:
            hand = hand.save(CONFIG, capture, positions)
        saved = "位置已保存" if capture else "已载入右手调试配置"
        reply.update(draft=hand.view(), detail=f"{saved} · 六轴静止已卸力，未开启驱动")
    elif hand:
        for j in hand.joints:
            pos = positions[j.id]
            if not j.low <= pos <= j.high or abs(j.home - pos) > 4:
                reply["detail"] = f"M{j.id} 未在标定起点，断电核对后再试"
                break
        else:
            reply.update(
                calibration=hand.version,
                fingering=hand.fingering,
                detail=f"右手 · {hand.instrument} · {hand.version}",
            )
    # Capture only saves measurements. A new, explicit inspection arms one request.
    check = Inspection(hand, positions) if hand and not capture else None
    if check:
        reply.update(homeTicket=check.ticket, homeSeconds=TICKET_SECONDS)
    return reply, check


def trusted(socket: WebSocket) -> bool:
    host = socket.headers.get("host", "")
    return (
        socket.client is not None
        and socket.client.host in ("127.0.0.1", "::1")
        and host.partition(":")[0] in ("localhost", "127.0.0.1")
        and socket.headers.get("origin") == "http://" + host
    )


async def stream(socket: WebSocket, session: Session | Homing):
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
    global fault, last_check
    if not trusted(socket):
        await socket.close(code=1008)
        return
    await socket.accept()
    running = False
    msg = None
    acquired = False
    try:
        msg = await asyncio.wait_for(socket.receive_json(), timeout=5)
        acquired = device.acquire(blocking=False)
        if not acquired:
            raise ValueError("已有台架会话，请先停止")
        # Consume any ticket under the same lock as the serial device, including on failure.
        previous, last_check = last_check, None
        if msg == {"op": "reset", "powerOff": True}:
            fault = ""
            result = {"op": "reset"}
        elif fault:
            raise ValueError(fault)
        elif msg == {"op": "inspect"}:
            result, last_check = await asyncio.to_thread(inspect)
        elif isinstance(msg, dict) and msg.get("op") == "capture":
            try:
                result, _ = await asyncio.to_thread(inspect, Capture.model_validate(msg))
            except ValueError as exc:
                detail = (
                    "采集参数无效，请重新读取设备" if isinstance(exc, ValidationError) else str(exc)
                )
                result = {"op": "captureError", "detail": detail}
        else:
            if isinstance(msg, dict) and msg.get("op") == "home600":
                if previous is None:
                    raise ValueError("请先读取设备，再确认六轴已拆除负载")
                previous.validate(HomeRequest.model_validate(msg), profile())
                session = Homing(previous)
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
            if isinstance(session, Homing):
                result.update(homed=session.arrived is not None, positions=session.arrived)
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
        refused = acquired and not fault and isinstance(msg, dict) and msg.get("op") == "home600"
        result = {"op": "homeRejected" if refused else "fault", "detail": detail}
    finally:
        if acquired:
            device.release()
    with suppress(WebSocketDisconnect, RuntimeError):
        await socket.send_json(result)
        await socket.close()
