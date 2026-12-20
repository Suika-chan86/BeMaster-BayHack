"""Loopback-only dual-hand training and bench sessions for the practice room."""

import asyncio
import csv
import hashlib
import io
import json
import logging
import sqlite3
import uuid
from contextlib import closing, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import Field, TypeAdapter, ValidationError, model_validator

from bemaster.score.models import Data

from . import training_plan as plan
from . import wifi
from .api import device, trusted
from .commission import check_settings, parse_check
from .evaluation import evaluate, expected_actions, observed_actions, posture
from .motion import motion_summary
from .timeline import ORDER

router = APIRouter()
log = logging.getLogger(__name__)


class Inspect(Data):
    scope: plan.Scope = "both"
    op: Literal["inspect", "monitor"]


class Calibrate(Data):
    scope: plan.Scope = "both"
    op: Literal["calibrate"]
    side: Literal["L", "R"]
    finger: Literal["I", "M", "T", "T6", "all"]
    pose: Literal["up", "down"]


class Training(plan.Selection):
    op: Literal["record", "demo", "collect"]


class PlanSelection(plan.Selection):
    layout: plan.Layout = "standard"

    @property
    def segmented(self) -> bool:
        # Server-owned policy applies to preview and drive, even with a stale client.
        return self.scope == "right" and self.layout == "BM4R2" and self.song == "star"

    @model_validator(mode="after")
    def check_layout(self):
        if self.layout == "BM4R2" and self.scope != "right":
            raise ValueError("四轴参数只能用于右手")
        return self


class Drive(PlanSelection):
    op: Literal["drive"]
    confirm: Literal["unworn-TPF", "unworn-right-TPF", "unworn-right-four-TPF"]


MESSAGE = TypeAdapter(Annotated[Inspect | Calibrate | Training | Drive, Field(discriminator="op")])


def db():
    folder = plan.DATA / "training"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    c = sqlite3.connect(folder / "scores.sqlite3")
    c.execute(
        "CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, source TEXT, summary TEXT, body TEXT)"
    )
    return c


def binding(scope="both"):
    return hashlib.sha256(json.dumps(plan.device_ids(scope), sort_keys=True).encode()).hexdigest()


def summary_of(result):
    return {k: v for k, v in result.items() if k not in ("notes", "actual", "expected")}


def store(source, samples, stats, sel=None, notes=None, calibration=None, scope="both"):
    if sel:
        scope = sel.scope
    identifier = uuid.uuid4().hex
    result = {
        "id": identifier,
        "created": datetime.now(UTC).isoformat(),
        "source": source,
        "scope": scope,
    }
    if sel:
        result.update(sel.model_dump(include={"song", "start", "end", "bpm"}))
        if sel.op == "collect":
            result.update(
                {
                    "pending": True,
                    "score": None,
                    "accuracy": None,
                    "hold": None,
                    "timing": None,
                    "coverage": 0,
                    "missed": 0,
                    "extra": 0,
                    "actual": [],
                    "expected": expected_actions(notes, scope),
                    "notes": [],
                    "reason": "已保留本次读数和本次指法时间线。完成同一装配的姿态标定后可补评。",
                }
            )
        else:
            result.update(evaluate(notes, samples, calibration, sel.bpm, scope))
    result["axes"] = {s: list(plan.playing(s)) for s in plan.sides(scope)}
    if source == "wifi":
        result["sampling"] = {s: stats[s] for s in plan.sides(scope) if s in stats}
    summary = summary_of(result)
    export = result | {
        "samples": samples,
        "stats": stats,
        "nominalHz": 50,
        "reference": notes,
        "calibration": calibration,
        "fingering": plan.FINGERING.fingeringVersion,
        "version": "bemaster.training.v1",
    }
    if result.get("pending"):
        export["binding"] = binding(scope)
    with closing(db()) as c, c:
        c.execute(
            "INSERT INTO sessions VALUES(?,?,?,?)",
            (
                identifier,
                source,
                json.dumps(summary, ensure_ascii=False, allow_nan=False),
                json.dumps(export, ensure_ascii=False, allow_nan=False),
            ),
        )
        if source == "demo":
            c.execute(
                "DELETE FROM sessions WHERE source='demo' AND rowid NOT IN (SELECT rowid FROM sessions WHERE source='demo' ORDER BY rowid DESC LIMIT 12)"
            )
    return result


def local(request):
    host = request.headers.get("host", "")
    origin = request.headers.get("origin")
    if (
        not request.client
        or request.client.host not in ("127.0.0.1", "::1")
        or host.partition(":")[0] not in ("127.0.0.1", "localhost")
        or origin not in (None, "http://" + host)
        or request.headers.get("sec-fetch-site") == "cross-site"
    ):
        raise HTTPException(403, "仅允许本机练习室访问")


@router.get("/api/training/guide")
def guide(request: Request):
    local(request)
    return FileResponse(
        Path(__file__).with_name("calibration.html"),
        media_type="text/html",
        headers={"Cache-Control": "no-store"},
    )


def checked_profile(scope: plan.Scope, layout: plan.Layout):
    if layout == "BM4R2" and scope != "right":
        raise HTTPException(422, "四轴参数只能用于右手")
    return plan.profile(scope, layout)


@router.get("/api/training/profile")
def profile(request: Request, scope: plan.Scope = "both", layout: plan.Layout = "standard"):
    local(request)
    with closing(db()) as c:
        history = [
            {"scope": "both"} | json.loads(r[0])
            for r in c.execute(
                "SELECT summary FROM sessions WHERE source='wifi' "
                "AND COALESCE(json_extract(summary,'$.scope'),'both')=? "
                "ORDER BY rowid DESC LIMIT 200",
                (scope,),
            )
        ]
    return JSONResponse(
        {"profile": checked_profile(scope, layout), "history": history},
        headers={"Cache-Control": "no-store"},
    )


@router.get("/api/training/monitors")
def monitors(request: Request, scope: plan.Scope = "both"):
    """Keep unscored observations separate from attempts at a selected passage."""
    local(request)
    with closing(db()) as c:
        rows = c.execute(
            "SELECT id, json_extract(summary,'$.created') FROM sessions WHERE source='raw' "
            "AND COALESCE(json_extract(summary,'$.scope'),'both')=? ORDER BY rowid DESC LIMIT 100",
            (scope,),
        )
        return JSONResponse(
            [{"id": i, "created": created} for i, created in rows],
            headers={"Cache-Control": "no-store"},
        )


def decode_recording(data):
    """Replay a raw recording with its original endpoints and today's channel map."""
    scope = data.get("scope", "both")
    samples = data["samples"]
    active = plan.sides(scope)
    calibrated = data.get("calibration")
    actions = None
    if calibrated and all(
        s in calibrated
        and len(calibrated[s]) >= max(plan.playing(s))
        and all(
            all(calibrated[s][i - 1].get(key) is not None for key in ("up", "down"))
            for i in plan.playing(s)
        )
        for s in active
    ):
        try:
            poses = plan.empty_poses()
            for s in active:
                for i in plan.playing(s):
                    getattr(poses, s)[i - 1] = plan.Endpoint.model_validate(calibrated[s][i - 1])
            poses.validate_capture(scope)
            actions = observed_actions(samples, poses.endpoints(scope), scope)
        except ValueError:
            actions = None
    duration = 0 if not samples else round(samples[-1]["tMs"] - samples[0]["tMs"])
    return {
        "id": data["id"],
        "scope": scope,
        "created": data["created"],
        "sampleCount": len(samples),
        "durationMs": duration,
        "actions": actions,
        "axes": {s: list(plan.playing(s)) for s in active},
    }


@router.get("/api/training/monitors/{identifier}")
def monitor_actions(
    request: Request, identifier: str, scope: plan.Scope = "both", export: bool = False
):
    local(request)
    with closing(db()) as c:
        row = c.execute(
            "SELECT body FROM sessions WHERE id=? AND source='raw' AND "
            "COALESCE(json_extract(summary,'$.scope'),'both')=?",
            (identifier, scope),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "找不到所选范围的监测记录")
    report = decode_recording(json.loads(row[0]))
    if not export:
        return JSONResponse(report, headers={"Cache-Control": "no-store"})
    if report["actions"] is None:
        raise HTTPException(409, "该次监测缺少有效姿态，无法识别动作")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["相对时间（毫秒）", "手别", "手指", "舵机编号", "动作"])
    for a in report["actions"]:
        s, f = a["finger"]
        ids = "/".join(map(str, plan.finger_ids(s)[f]))
        writer.writerow(
            [
                a["tMs"],
                "右手" if s == "R" else "左手",
                {"I": "食指", "M": "中指", "T": "拇指"}[f],
                ids,
                "抬起" if a["action"] == "up" else "放下",
            ]
        )
    return Response(
        buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="actions-{identifier}.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/api/training/records/{identifier}")
def record(request: Request, identifier: str, review: bool = False):
    local(request)
    with closing(db()) as c:
        row = c.execute("SELECT body FROM sessions WHERE id=?", (identifier,)).fetchone()
    if not row:
        raise HTTPException(404, "找不到这次训练记录")
    body = {"scope": "both"} | json.loads(row[0])
    if body.get("source") == "wifi" and "sampling" not in body:
        body["sampling"] = {
            s: body["stats"][s] for s in plan.sides(body["scope"]) if s in body.get("stats", {})
        }
    if review:
        # Historical recordings keep their original evidence and overall grade.
        # If an older unscored report predates per-finger assessment, augment only
        # the review response using the calibration and score frozen at that time.
        if (
            body.get("source") == "wifi"
            and not body.get("pending")
            and body.get("score") is None
            and "perFinger" not in body
            and body.get("calibration")
            and body.get("reference")
        ):
            try:
                newer = evaluate(
                    body["reference"],
                    body["samples"],
                    body["calibration"],
                    body["bpm"],
                    body["scope"],
                )
            except (ValueError, KeyError, TypeError):
                newer = None
            if newer is not None and newer["score"] is None:
                body.update(newer, reviewed=True)
        return JSONResponse(
            {
                key: value
                for key, value in body.items()
                if key not in ("samples", "calibration", "reference", "binding", "stats")
            },
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(
        body,
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="bemaster-{identifier}.json"',
        },
    )


@router.post("/api/training/records/{identifier}/evaluate")
def pending_score(request: Request, identifier: str):
    local(request)
    with closing(db()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            "SELECT body FROM sessions WHERE id=? AND source='wifi'", (identifier,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "找不到这次无线采集")
        data = json.loads(row[0])
        if not data.get("pending"):
            raise HTTPException(409, "该记录已完成评估，请重新打开")
        try:
            scope = data.setdefault("scope", "both")
            poses = plan.load_poses(scope)
            poses.validate_capture(scope)
            if (
                data.get("binding") != binding(scope)
                or data.get("fingering") != plan.FINGERING.fingeringVersion
            ):
                raise ValueError("设备或指法版本与本次采集不符，无法补评")
            calibration = poses.endpoints(scope)
            scored = evaluate(data["reference"], data["samples"], calibration, data["bpm"], scope)
        except (ValueError, OSError) as e:
            raise HTTPException(409, str(e)) from e
        data.update(
            scored, calibration=calibration, pending=False, evaluated=datetime.now(UTC).isoformat()
        )
        report = {
            k: v
            for k, v in data.items()
            if k not in ("samples", "stats", "reference", "calibration", "binding")
        }
        c.execute(
            "UPDATE sessions SET summary=?,body=? WHERE id=?",
            (
                json.dumps(summary_of(report), ensure_ascii=False, allow_nan=False),
                json.dumps(data, ensure_ascii=False, allow_nan=False),
                identifier,
            ),
        )
        return report


class ReviewedRig(Data):
    scope: plan.Scope = "both"
    layout: plan.Layout = "standard"
    L: plan.Motors | None = None
    R: plan.Motors
    revision: str
    expires: str
    confirm: Literal["verified-unworn-rig"]


@router.get("/api/training/rig")
def rig_view(request: Request, scope: plan.Scope = "both", layout: plan.Layout = "standard"):
    local(request)
    info = checked_profile(scope, layout)
    keys = plan.sides(scope)
    if not info["driveReady"]:
        return {
            "scope": scope,
            "layout": layout,
            "revision": info["revision"],
            **{s: [] for s in keys},
            "expires": None,
        }
    rig = plan.rig_for(plan.load_poses(scope, layout), scope, layout)
    return rig.model_dump(mode="json", include={"revision", "scope", "layout", *keys, "expires"})


@router.post("/api/training/rig")
def save_rig(request: Request, settings: ReviewedRig):
    local(request)
    if not request.headers.get("origin"):
        raise HTTPException(403, "仅允许从本机网页确认参数")
    if not device.acquire(blocking=False):
        raise HTTPException(409, "请先结束设备会话")
    try:
        try:
            if (settings.scope == "both") != (settings.L is not None):
                raise ValueError("台架参数与所选手别不符")
            poses = plan.load_poses(settings.scope, settings.layout)
            body = settings.model_dump(exclude={"confirm"}) | {
                "assembly": "R17-TPF",
                "verified": True,
                "fingering": plan.FINGERING.fingeringVersion,
            }
            rig = plan.Rig.model_validate_json(json.dumps(body))
            rig.check(poses)
        except ValidationError as e:
            raise HTTPException(422, "有效期须带时区且晚于当前时间，请核对参数范围") from e
        except ValueError as e:
            raise HTTPException(409, str(e)) from e
        plan.save_private(
            plan.rig_path(settings.scope, settings.layout),
            rig.model_dump(mode="json", exclude_none=True),
        )
        return {"profile": plan.profile(settings.scope, settings.layout)}
    finally:
        device.release()


@router.post("/api/training/plan")
def preview(request: Request, selection: PlanSelection):
    local(request)
    try:
        notes = plan.notes_for(selection)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    scope = selection.scope
    layout = selection.layout
    info = plan.profile(scope, layout)
    if scope == "right" and info["ready"]:
        sixth = info.get("rightSix") if layout == "BM4R2" else None
        for note in notes:
            if not note["rest"]:
                note["rightTargets"] = {
                    f"R{i}": v
                    for i, v in plan.note_targets(note["mask"], "R", info["R"], sixth).items()
                }
    reason = info["driveReason"]
    segment_count = 0
    if not reason:
        try:
            poses = plan.load_poses(scope, layout)
            _, jobs = plan.drive_plan(
                notes, poses, plan.rig_for(poses, scope, layout), segmented=selection.segmented
            )
            if selection.segmented:
                segment_count = len(jobs["R"])
        except ValueError as exc:
            reason = str(exc)
    return {
        "durationMs": (selection.end - selection.start) * 60000 / selection.bpm,
        "notes": notes,
        "actions": expected_actions(notes, scope),
        "scope": scope,
        "layout": layout,
        "segmented": selection.segmented,
        "segmentCount": segment_count,
        "driveReady": not reason,
        "driveReason": reason,
    }


async def simulate(notes, duration, pre, emit, scope="both"):
    active = plan.sides(scope)
    # Artificial encoder trace only, independent from the user's calibration & history.
    calibration = {
        s: [{"up": 1000, "down": 1000 + (100 if i != 6 else -90)} for i in range(1, 7)]
        for s in active
    }
    calibration["R"][5] = {"up": None, "down": None}
    samples = []
    origin = wifi.now() + pre
    await emit({"op": "ready", "prerollMs": pre, "durationMs": duration})
    cursor = -200
    while True:
        elapsed = wifi.now() - origin
        while cursor <= min(duration + 20, elapsed):
            for side in active:
                t = cursor - (60 if side == "R" else 20)
                k = max([n["index"] for n in notes if n["startMs"] <= t], default=0)
                values = [1100] * 6
                if side == "R":
                    values[5] = None
                for finger, axes in plan.finger_ids(side).items():
                    down = notes[k]["mask"][ORDER.index(side + finger)] == "1"
                    if k == 1 and side == active[0] and finger == "I" and len(notes) > 2:
                        down = not down
                    for axis in axes:
                        values[axis - 1] = calibration[side][axis - 1]["down" if down else "up"]
                samples.append(
                    {"side": side, "tMs": cursor, "values": values, "seq": (cursor + 200) // 20}
                )
            cursor += 20
        if samples:
            await emit(
                {
                    "op": "frame",
                    "elapsedMs": elapsed,
                    "positions": {r["side"]: r["values"] for r in samples[-len(active) :]},
                    "count": len(samples),
                }
            )
        if elapsed >= duration + 20:
            return calibration, samples
        await asyncio.sleep(0.05)


async def perform(req, emit, stop):
    scope = req.scope
    label = "右手" if scope == "right" else "双手"
    if isinstance(req, Calibrate) and req.side not in plan.sides(scope):
        raise ValueError("仅右手模式不能修改左手标定")
    sixth = isinstance(req, Calibrate) and req.finger == "T6"
    if sixth and (req.side != "R" or scope != "right"):
        raise ValueError("独立 6 号参考仅用于右手四轴联调")
    layout = req.layout if isinstance(req, Drive) else "standard"
    confirmations = {
        ("both", "standard"): "unworn-TPF",
        ("right", "standard"): "unworn-right-TPF",
        ("right", "BM4R2"): "unworn-right-four-TPF",
    }
    if isinstance(req, Drive) and req.confirm != confirmations.get((scope, layout)):
        raise ValueError("启动确认与所选手别或控制板不符")
    if isinstance(req, (Training, Drive)):
        notes = plan.notes_for(req)
        duration = (req.end - req.start) * 60000 / req.bpm
        pre = round(min(4000, max(1200, 120000 / req.bpm)))
    if req.op == "demo":
        calibration, samples = await simulate(notes, duration, pre, emit, scope)
        report = await asyncio.to_thread(store, "demo", samples, {}, req, notes, calibration)
        return {"op": "complete", "report": report, "detail": "模拟结果仅供预览，不计入个人成绩。"}
    calibration = None
    if req.op in ("record", "drive"):
        poses = plan.load_poses(scope, layout)
        poses.validate_capture(scope)
        calibration = poses.endpoints(scope)
        if req.op == "drive":
            rig = plan.rig_for(poses, scope, layout)
            plan.drive_plan(notes, poses, rig, segmented=req.segmented)
    async with wifi.wireless(scope) as boards:
        if set(boards) != set(plan.sides(scope)):
            raise ValueError("连接的设备与所选手别不符")
        four = wifi.standard_caps(boards["R"].caps) == wifi.RIGHT_FOUR_CAPS
        if req.op in ("inspect", "calibrate"):
            if sixth and not four:
                raise ValueError("独立 6 号记录需要右手 BM4R2 或 BM6R")
            reads = []
            for j in range(3 if req.op == "calibrate" else 1):
                if j:
                    await asyncio.sleep(0.06)
                reads.append(await wifi.both(boards, wifi.Board.sense))
            if sixth:
                plan.capture_sixth(req.pose, reads)
            elif req.op == "calibrate":
                plan.capture(req.side, req.finger, req.pose, reads, scope)
            layout = "BM4R2" if four and scope == "right" else "standard"
            info, verified_rig = plan.profile_snapshot(scope, layout)
            caps = {"R": wifi.RIGHT_FOUR_CAPS} if layout == "BM4R2" else wifi.DRIVE_CAPS
            # Compatibility comes from this Wi-Fi handshake, never the saved calibration.
            firmware = {}
            for side, board in boards.items():
                version = (board.caps or "").partition(" ")[0]
                compatible = wifi.standard_caps(board.caps) == caps[side]
                firmware[side] = {
                    "version": version,
                    "required": version if compatible else caps[side].partition(" ")[0],
                    "compatible": compatible,
                }
            result = {
                "op": "status",
                "positions": reads[-1],
                "profile": info,
                "firmware": firmware,
                "benchCheck": plan.bench_check(info, reads[-1], verified_rig),
            }
            check = result["benchCheck"]
            if firmware["R"]["compatible"] or four:
                if four and scope != "right":
                    check.update(startReady=False, reason="BM4R2 或 BM6R 四轴仅支持右手台架。")
                try:
                    details = parse_check(await boards["R"].call("CHECK", timeout=0.4), four=four)
                    check["diagnostics"] = details
                    fault = check_settings(
                        details, verified_rig if firmware["R"]["compatible"] else None
                    )
                except (ValueError, OSError):
                    # A successful SENSE remains useful for read-only training.
                    fault = "右手预检反馈不完整，台架助力已锁定，请重新自检。"
                if fault:
                    check.update(startReady=False, reason=fault)
            if "L" in boards and boards["L"].caps == wifi.BM6_CAPS["L"]:
                try:
                    left = parse_check(
                        await boards["L"].call("CHECK", timeout=0.4), four=True, side="L"
                    )
                    check["leftDiagnostics"] = left
                    fault = check_settings(left, verified_rig, side="L")
                except (ValueError, OSError):
                    fault = "左手预检反馈不完整，台架助力已锁定，请重新自检。"
                if fault:
                    check.update(startReady=False, reason=fault)
            if info["ready"]:
                result["posture"] = posture(reads[-1], info)
            return result
        if req.op == "drive":
            if four != (layout == "BM4R2"):
                raise ValueError("右手固件与所选四轴或三轴台架参数不符，未发送动作")
            if req.segmented:
                await wifi.drive(boards, notes, duration, rig, poses, emit, segmented=True)
                return {"op": "complete", "detail": "右手各段回读已核对，已确认卸力。"}
            await wifi.drive(boards, notes, duration, rig, poses, emit)
            return {"op": "complete", "detail": f"台架动作结束，{label}已确认卸力。"}
        if req.op == "monitor":
            samples, stats = await wifi.record(boards, 60000, 0, emit, stop)
            result = {"op": "stopped", "detail": "实时监测已停止，未向舵机发送运动指令。"}
            if samples:
                layout = "BM4R2" if scope == "right" and four else "standard"
                info = plan.profile(scope, layout)
                active = plan.sides(scope)
                if any(
                    info[s][i - 1]["up"] is not None and info[s][i - 1]["down"] is not None
                    for s in active
                    for i in plan.playing(s)
                ):
                    calibration = {s: info[s] for s in active}
                    result["motion"] = [
                        m for m in motion_summary(samples, calibration) if m["finger"][0] in active
                    ]
                    result["poseRevision"] = info.get("poseRevision", "")
                    stats["passiveTransitions"] = result["motion"]
                    if info["ready"]:
                        result["actions"] = observed_actions(samples, calibration, scope)
                        stats["observedActions"] = result["actions"]
                raw = await asyncio.to_thread(
                    store, "raw", samples, stats, None, None, calibration, scope
                )
                result["rawId"] = raw["id"]
            return result
        samples, stats = await wifi.record(
            boards, duration, pre, emit, stop, calibration=calibration
        )
    if stop.is_set():
        msg = {"op": "stopped", "detail": "已中止采集，本次不评分。"}
        if samples:
            raw = await asyncio.to_thread(
                store, "raw", samples, stats, calibration=calibration, scope=scope
            )
            msg["rawId"] = raw["id"]
            msg["detail"] = "已中止跟谱，已收到的读数保存在「训练记录 → 自由监测」，本次不评分。"
        return msg
    report = await asyncio.to_thread(store, "wifi", samples, stats, req, notes, calibration)
    return {
        "op": "complete",
        "report": report,
        "detail": report["reason"] or "本次指法评估已保存。",
    }


async def session(socket, req):
    stop = asyncio.Event()
    started = False

    async def emit(msg):
        nonlocal started
        if msg["op"] == "ready":
            started = True
        if stop.is_set() and req.op in ("monitor", "record", "collect"):
            return
        try:
            async with asyncio.timeout(0.25):
                await socket.send_json(msg)
        except (WebSocketDisconnect, OSError, TimeoutError):
            if req.op not in ("monitor", "record", "collect"):
                raise
            stop.set()

    async def guard():
        while True:
            async with asyncio.timeout(1.0 if req.op not in ("inspect", "calibrate") else 15):
                msg = await socket.receive_json()
            if isinstance(msg, dict) and msg.get("scope") == req.scope:
                msg.pop("scope")
            if msg == {"op": "stop"}:
                stop.set()
                return
            if msg != {"op": "pulse"}:
                raise ValueError("训练控制消息无效")

    async def keepalive():
        while True:
            await asyncio.sleep(2)
            if started:
                return
            await emit({"op": "preparing"})

    job = asyncio.create_task(perform(req, emit, stop))
    watcher = asyncio.create_task(guard())
    wait = asyncio.create_task(keepalive())
    try:
        await asyncio.wait([job, watcher], return_when=asyncio.FIRST_COMPLETED)
        if watcher.done():
            try:
                watcher.result()
            except (TimeoutError, WebSocketDisconnect, ValueError):
                if started and req.op in ("monitor", "record", "collect") and not job.done():
                    stop.set()
                    await job
                raise
            if not job.done() and not (started and req.op in ("record", "monitor", "collect")):
                job.cancel()
                released = False
                try:
                    await job
                except wifi.ReleasedAfterStop:
                    released = True
                except asyncio.CancelledError:
                    pass
                detail = {
                    "inspect": "自检已取消，尚未开始采集。",
                    "calibrate": "标定已停止，请刷新核对端点。",
                    "record": "采集准备已取消，尚未收到训练数据。",
                    "collect": "采集准备已取消，尚未收到训练数据。",
                    "monitor": "监测准备已取消，尚未收到数据。",
                }.get(req.op, "操作已停止。")
                if req.op == "drive":
                    detail = (
                        (
                            "台架已停止，右手已确认卸力。"
                            if req.scope == "right"
                            else "台架已停止，双手已确认卸力。"
                        )
                        if released
                        else "已取消预备，未确认卸力，请物理断电核对。"
                    )
                return {"op": "stopped", "detail": detail}
        return await job
    finally:
        for task in (job, watcher, wait):
            if not task.done() and not task.cancelling():
                task.cancel()
        await asyncio.gather(job, watcher, wait, return_exceptions=True)
        if not job.cancelled() and job.exception() is not None:
            raise job.exception()


@router.websocket("/ws/training")
async def training(socket: WebSocket):
    if not trusted(socket):
        await socket.close(code=1008)
        return
    await socket.accept()
    acquired = False
    try:
        req = MESSAGE.validate_python(await asyncio.wait_for(socket.receive_json(), 5))
        if req.op != "demo":
            acquired = device.acquire(blocking=False)
            if not acquired:
                raise ValueError("已有设备会话，请先停止")
        msg = await session(socket, req)
    except WebSocketDisconnect:
        return
    except ValidationError:
        msg = {"op": "fault", "detail": "训练请求或台架标定格式不正确"}
    except TimeoutError:
        msg = {
            "op": "fault",
            "detail": "练习室心跳或通信超时，操作已中止。驱动时请确认动力已切断。",
        }
    except (ValueError, OSError) as exc:
        msg = {
            "op": "fault",
            "detail": str(exc) if isinstance(exc, ValueError) else "设备通信或文件访问失败",
        }
    except Exception:
        log.exception("Training failed")
        msg = {
            "op": "fault",
            "detail": "无线训练异常，请检查设备及本地服务。若在驱动请立即切断动力。",
        }
    finally:
        if acquired:
            device.release()
    with suppress(RuntimeError, OSError, WebSocketDisconnect):
        await socket.send_json(msg)
        await socket.close()
