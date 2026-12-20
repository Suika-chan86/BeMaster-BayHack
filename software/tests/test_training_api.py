"""Loopback HTTP and WebSocket contracts with private, ephemeral training data."""

import asyncio
from contextlib import asynccontextmanager
from functools import partial
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from bemaster.app import app
from bemaster.hand import training
from bemaster.hand import training_plan as plan
from bemaster.hand.training_plan import notes_for as catalog_notes

BASE = "http://127.0.0.1:9000"
HEADERS = {"host": "127.0.0.1:9000", "origin": BASE}
WS = "/ws/training"
PROFILE = "/api/training/profile"
DOWNLOAD = "/api/training/records/"
PREVIEW = "/api/training/plan"
SELECTION = {"song": "fixture", "bpm": 120, "start": 0, "end": 2}
KEY = "eb" * 32
UP = [1000] * 6
DOWN = [1030, 1030, 1000, 1000, 1020, 980]
TRACE = {"L": [1030, 1000, 1000, 1000, 1000, 1000], "R": [1000, 1000, 1000, 1000, 1020, 980]}


def notes_for(selection):
    # Purely symbolic two-pose fixture. Deliberately independent from the sensor rows.
    length = 60000 / selection.bpm
    return [
        {
            "index": i,
            "bar": 1,
            "startMs": i * length,
            "durationMs": length,
            "rest": False,
            "mask": mask,
        }
        for i, mask in enumerate(["000000", "010001"])
    ]


@pytest.fixture
def rig(monkeypatch, tmp_path):
    monkeypatch.setattr(plan, "DATA", tmp_path)
    monkeypatch.setenv("BEMASTER_PAIR_DIR", str(tmp_path / "pairing"))
    monkeypatch.setattr(plan, "notes_for", notes_for)
    for i, name in enumerate(("Left", "Right"), 1):
        pair = {"mac": f"02000000000{i}", "side": name}
        plan.save_private(plan.pair_dir() / f"{name}.json", pair)
        plan.save_private(
            plan.pair_dir() / f"{name}-session.json", pair | {"key": KEY, "persistent": True}
        )
    sim = SimpleNamespace(
        events=[],
        caps=training.wifi.DRIVE_CAPS.copy(),
        locked=False,
        left_locked=False,
        positions={s: UP.copy() for s in plan.SIDES},
        unstable=False,
        wait_for_stop=False,
        fail=False,
    )
    sim.rows = [
        {
            "side": side,
            "seq": i,
            "tMs": i * 20,
            "boardMs": 10000 + i * 20,
            "values": (UP if i < 25 else TRACE[side]).copy(),
        }
        for i in range(50)
        for side in plan.SIDES
    ]

    async def check(side, command, **kwargs):
        assert command == "CHECK"
        if side == "L":
            assert sim.caps[side] == "BM6L 50"
        ids = (1, 2, 5, 6) if sim.caps[side] in ("BM4R2 50", "BM6R 50", "BM6L 50") else (1, 2, 5)
        return " ".join(
            [f"CHECK {int(sim.left_locked if side == 'L' else sim.locked)}"]
            + [
                f"{i},{sim.positions[side][i - 1]},60,29,0,4095,36,200,80,32,1000,1000,50,1,160,250"
                for i in ids
            ]
        )

    @asynccontextmanager
    async def wireless(scope="both"):
        sim.events.append("open")
        try:
            yield {
                s: SimpleNamespace(side=s, caps=sim.caps[s], call=partial(check, s))
                for s in plan.sides(scope)
            }
        finally:
            sim.events.append("closed")

    async def sense(board):
        sim.events.append(board.side)
        values = sim.positions[board.side].copy()
        if sim.unstable and sim.events.count(board.side) % 3 == 0:
            values[5] += 10
        return values

    async def record(boards, duration, pre, emit, stop, *, calibration=None):
        assert set(boards) in ({"R"}, set(plan.SIDES))
        sim.events.append("sample")
        await emit({"op": "ready", "prerollMs": pre, "durationMs": duration})
        await emit({"op": "frame", "positions": TRACE, "count": len(sim.rows), "elapsedMs": 900})
        if sim.wait_for_stop:
            await asyncio.wait_for(stop.wait(), timeout=2)
        if sim.fail:
            raise ValueError("采集异常")
        return [r for r in sim.rows if r["side"] in boards], {
            s: {"received": 50, "dropped": 0} for s in boards
        }

    def forbidden(*args, **kwargs):
        pytest.fail("unintended drive or network call")

    monkeypatch.setattr(training.wifi, "wireless", wireless)
    monkeypatch.setattr(training.wifi.Board, "sense", sense)
    monkeypatch.setattr(training.wifi.Board, "connect", forbidden)
    monkeypatch.setattr(training.wifi, "record", record)
    monkeypatch.setattr(training.wifi, "drive", forbidden)
    return sim


@pytest.fixture
def client(rig):
    with TestClient(app, base_url=BASE, client=("127.0.0.1", 51200), headers=HEADERS) as local:
        yield local
    assert not training.device.locked()


@pytest.fixture
def calibrated(rig):
    poses = plan.empty_poses(plan.device_ids())
    for side in plan.SIDES:
        for i in plan.playing(side):
            axis = getattr(poses, side)[i - 1]
            axis.up, axis.down = UP[i - 1], DOWN[i - 1]
    plan.save_private(plan.DATA / "wifi-poses.json", poses.model_dump())
    return poses


def exchange(client, op, **args):
    with client.websocket_connect(WS, headers=HEADERS) as ws:
        ws.send_json({"op": op, **args})
        messages = []
        while True:
            message = ws.receive_json()
            messages.append(message)
            if message["op"] not in ("preparing", "ready", "frame"):
                return messages


@pytest.mark.parametrize(
    "change",
    [
        {"origin": "http://localhost:9222"},
        {"host": "not-local.invalid", "origin": "http://not-local.invalid"},
    ],
)
def test_cross_origin_or_foreign_host_is_rejected(client, rig, change):
    assert client.get(PROFILE, headers=change).status_code == 403
    assert client.get(DOWNLOAD + "missing", headers=change).status_code == 403
    assert client.post(PREVIEW, json=SELECTION, headers=change).status_code == 403
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(WS, headers=HEADERS | change):
        pass
    assert rig.events == []


def test_nonlocal_client_and_cross_site_fetch_are_rejected(client, rig):
    assert client.get(PROFILE, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    with TestClient(app, base_url=BASE, client=("192.0.2.1", 8200), headers=HEADERS) as remote:
        assert remote.get(PROFILE).status_code == 403
        with pytest.raises(WebSocketDisconnect), remote.websocket_connect(WS, headers=HEADERS):
            pass
    assert not rig.events


def test_preview_timing_and_missing_pairing_never_open_devices(client, rig, monkeypatch, tmp_path):
    monkeypatch.setenv("BEMASTER_PAIR_DIR", str(tmp_path / "missing"))
    response = client.get(PROFILE)
    assert response.headers["cache-control"] == "no-store"
    assert not response.json()["profile"]["ready"]
    assert "配对" in response.json()["profile"]["reason"]
    assert response.json()["history"] == []
    for bpm in (60, 120):
        result = client.post(PREVIEW, json=SELECTION | {"bpm": bpm})
        assert result.status_code == 200
        preview = result.json()
        assert preview["durationMs"] == 120000 / bpm
        assert [a["tMs"] for a in preview["actions"]] == [60000 / bpm] * 2
        assert not preview["driveReady"] and preview["driveReason"]
    assert client.post(PREVIEW, json=SELECTION | {"bpm": 0}).status_code == 422
    assert exchange(client, "record", **SELECTION)[-1]["op"] == "fault"
    assert rig.events == []


def test_missing_endpoints_and_untrusted_drive_input(client, rig):
    assert not client.get(PROFILE).json()["profile"]["ready"]
    assert exchange(client, "record", **SELECTION)[-1]["op"] == "fault"
    for change in [{}, {"confirm": "unworn-TPF", "targets": [123]}, {"confirm": "unworn-TPF"}]:
        assert exchange(client, "drive", **SELECTION, **change)[-1]["op"] == "fault"
    assert (
        exchange(client, "calibrate", side="L", finger="I", pose="up", values=UP)[-1]["op"]
        == "fault"
    )
    assert not rig.events


def test_inspect_is_read_only_thumb_capture_atomic_and_unstable_capture_preserves_file(client, rig):
    path = plan.DATA / "wifi-poses.json"
    snapshot = exchange(client, "inspect")[-1]
    assert snapshot["op"] == "status"
    assert snapshot["firmware"] == {
        "R": {"version": "BM5R2", "required": "BM5R2", "compatible": True},
        "L": {"version": "BM4L2", "required": "BM4L2", "compatible": True},
    }
    assert snapshot["positions"] == rig.positions and not path.exists()
    rig.events.clear()
    rig.positions["L"] = DOWN.copy()
    detail = exchange(client, "calibrate", side="L", finger="T", pose="down")[-1]
    assert rig.events.count("L") == rig.events.count("R") == 3
    assert detail["profile"]["L"][4:] == [{"down": 1020, "up": None}, {"down": 980, "up": None}]
    assert all(a["down"] is None for a in detail["profile"]["L"][:4] + detail["profile"]["R"])
    original = path.read_bytes()
    rig.unstable = True
    rig.positions["L"] = UP.copy()
    error = exchange(client, "calibrate", side="L", finger="T", pose="up")[-1]
    assert error["op"] == "fault" and "稳定" in error["detail"]
    assert path.read_bytes() == original


def test_right_inspection_separates_actual_firmware_from_saved_poses(client, rig, calibrated):
    rig.caps["R"] = "BM4 50"
    status = exchange(client, "inspect", scope="right")[-1]
    assert status["profile"]["ready"]
    assert status["firmware"] == {"R": {"version": "BM4", "required": "BM5R2", "compatible": False}}
    assert "diagnostics" not in status["benchCheck"]
    rig.caps["R"] = "BM5R2 50"
    result = exchange(client, "calibrate", scope="right", side="R", finger="I", pose="up")[-1]
    assert result["firmware"]["R"]["compatible"] is True
    assert [a["id"] for a in result["benchCheck"]["diagnostics"]["axes"]] == ["R1", "R2", "R5"]
    assert "L" not in rig.events


@pytest.mark.parametrize("version", ["BM4R2", "BM6R"])
def test_four_joint_check_does_not_authorize_three_axis_score(client, rig, calibrated, version):
    rig.caps["R"] = f"{version} 50"
    rig.positions["R"][5] = 962
    result = exchange(client, "inspect", scope="right")[-1]
    assert result["positions"]["R"][5] == 962
    assert result["firmware"]["R"]["version"] == version
    assert result["firmware"]["R"]["compatible"]
    assert result["firmware"]["R"]["required"] == version
    assert result["profile"]["layout"] == "BM4R2"
    assert not result["profile"]["driveReady"]
    assert "R6" in result["profile"]["driveReason"]
    assert not result["benchCheck"]["startReady"]
    assert result["profile"]["R"][5] == {"up": None, "down": None}
    assert [a["id"] for a in result["benchCheck"]["diagnostics"]["axes"]] == [
        "R1",
        "R2",
        "R5",
        "R6",
    ]
    assert "L" not in rig.events


def test_bm6_standard_pair_can_record_but_not_use_three_axis_parameters(client, rig, bench_config):
    rig.caps = {"L": "BM6L 50", "R": "BM6R 50"}
    body = bench_config | {"confirm": "verified-unworn-rig"}
    assert client.post("/api/training/rig", json=body).json()["profile"]["driveReady"]
    status = exchange(client, "inspect")[-1]
    assert status["firmware"] == {
        "L": {"version": "BM6L", "required": "BM6L", "compatible": True},
        "R": {"version": "BM6R", "required": "BM5R2", "compatible": False},
    }
    assert status["profile"]["layout"] == "standard"
    check = status["benchCheck"]
    assert not check["startReady"] and "四轴" in check["reason"]
    for hand, field in (("L", "leftDiagnostics"), ("R", "diagnostics")):
        assert [a["id"] for a in check[field]["axes"]] == [f"{hand}{i}" for i in (1, 2, 5, 6)]
    report = exchange(client, "record", **SELECTION)[-1]["report"]
    assert report["scope"] == "both" and report["score"] == 100
    result = exchange(client, "drive", **SELECTION, confirm="unworn-TPF")[-1]
    assert result["op"] == "fault" and "三轴" in result["detail"]


def test_bm6_left_inspection_uses_left_registers_without_overriding_right(
    client, rig, bench_config
):
    rig.caps["L"] = "BM6L 50"
    body = bench_config | {"confirm": "verified-unworn-rig"}
    assert client.post("/api/training/rig", json=body).json()["profile"]["driveReady"]
    assert exchange(client, "inspect")[-1]["benchCheck"]["startReady"]
    rig.left_locked = True
    check = exchange(client, "inspect")[-1]["benchCheck"]
    assert not check["startReady"] and "左手" in check["reason"]
    assert check["leftDiagnostics"]["locked"] and not check["diagnostics"]["locked"]
    rig.left_locked = False
    rig.positions["L"][5] = 990
    check = exchange(client, "inspect")[-1]["benchCheck"]
    assert not check["startReady"] and "L6" in check["reason"]


FOUR = {"scope": "right", "layout": "BM4R2"}
SIXTH = {"scope": "right", "side": "R", "finger": "T6"}
FOUR_CONFIRM = "unworn-right-four-TPF"


def test_star_out_of_range_endpoints_preview_but_never_connect(
    client, rig, calibrated, monkeypatch
):
    from collections import Counter

    monkeypatch.setattr(plan, "notes_for", catalog_notes)
    # Synthetic spans cover an oversized index, a wrapped middle and an oversized thumb.
    for i, up, down in [(1, 1536, 512), (2, 256, 3584), (5, 2304, 768)]:
        calibrated.R[i - 1] = plan.Endpoint(up=up, down=down)
    plan.save_private(plan.DATA / "wifi-poses.json", calibrated.model_dump())
    selection = FOUR | {"song": "star", "start": 0, "end": 48, "bpm": 80}
    preview = client.post(PREVIEW, json=selection).json()
    assert preview["durationMs"] == 36000 and not preview["driveReady"]
    assert preview["segmented"] and preview["segmentCount"] == 0
    assert len(preview["notes"]) == 42
    assert Counter(a["finger"] for a in preview["actions"]) == {"RI": 12, "RM": 14}
    assert {a["tMs"] for a in preview["actions"]} <= {n["startMs"] for n in preview["notes"]}
    for n in preview["notes"]:
        assert n["rightTargets"] == {
            "R1": 512 if n["mask"][2] == "1" else 1536,
            "R2": 3584 if n["mask"][3] == "1" else 256,
            "R5": 768,
        }
    first = client.post(PREVIEW, json=selection | {"end": 4, "bpm": 40}).json()
    assert first["durationMs"] == 6000
    assert first["actions"] == [{"finger": "RM", "action": "up", "tMs": 3000}]
    refused = exchange(client, "drive", **selection, confirm=FOUR_CONFIRM)[-1]
    assert refused["op"] == "fault" and refused["detail"] == preview["driveReason"]
    assert all(word in refused["detail"] for word in ("1024", "768", "跨零", "1536", "R6"))
    assert not rig.events


def test_star_requires_segmentation_and_rechecks_tempo_at_start(
    client, rig, bench_config, monkeypatch
):
    monkeypatch.setattr(plan, "notes_for", catalog_notes)
    rig.caps["R"] = training.wifi.RIGHT_FOUR_CAPS
    for pose, values in (("up", UP), ("down", DOWN)):
        rig.positions["R"] = values.copy()
        exchange(client, "calibrate", **SIXTH, pose=pose)
    rig.positions["R"] = UP.copy()
    config = (
        bench_config
        | FOUR
        | {
            "confirm": "verified-unworn-rig",
            "revision": client.get(PROFILE, params=FOUR).json()["profile"]["revision"],
        }
    )
    del config["L"]
    config["R"][5] = config["R"][4].copy()
    assert client.post("/api/training/rig", json=config).json()["profile"]["driveReady"]
    request = FOUR | {"song": "star", "bpm": 80, "start": 0, "end": 48}
    preview = client.post(PREVIEW, json=request).json()
    assert preview["segmented"] and preview["driveReady"] and preview["segmentCount"] > 0
    rig.events.clear()
    fast = request | {"bpm": 180}
    assert not client.post(PREVIEW, json=fast).json()["driveReady"]
    assert "BPM" in exchange(client, "drive", **fast, confirm=FOUR_CONFIRM)[-1]["detail"]
    assert (
        exchange(client, "drive", **request, segmented=False, confirm=FOUR_CONFIRM)[-1]["op"]
        == "fault"
    )
    assert not rig.events

    async def inspect(boards, notes, duration, verified, poses, emit, *, segmented):
        assert segmented and duration == 36000 and list(boards) == ["R"]
        _, jobs = plan.drive_plan(notes, poses, verified, segmented=True)
        assert len(jobs["R"]) == preview["segmentCount"]
        assert sum(goal != -1 for job in jobs["R"] for goal in job[2:]) == 60

    monkeypatch.setattr(training.wifi, "drive", inspect)
    assert exchange(client, "drive", **request, confirm=FOUR_CONFIRM)[-1]["op"] == "complete"


def test_sixth_reference_can_be_first_but_is_bound_to_the_controller(client, rig):
    rig.caps["R"] = training.wifi.RIGHT_FOUR_CAPS
    status = exchange(client, "calibrate", **SIXTH, pose="down")[-1]
    assert status["profile"]["rightSix"] == {"up": None, "down": 1000}
    assert not status["profile"]["ready"] and not status["profile"]["driveReady"]
    assert not (plan.DATA / "wifi-poses.json").exists()
    path = plan.DATA / "training" / "right-six.json"
    plan.save_private(path, {"device": "another", "up": 1000, "down": 1020})
    assert client.get(PROFILE, params=FOUR).json()["profile"]["rightSix"] == {
        "up": None,
        "down": None,
    }


def test_reference_requires_right_four_firmware_and_stable_reads(client, rig, calibrated):
    file = plan.DATA / "training" / "right-six.json"
    assert exchange(client, "calibrate", **SIXTH, pose="up")[-1]["op"] == "fault"
    rig.caps["R"] = training.wifi.RIGHT_FOUR_CAPS
    for invalid in ({"scope": "both"}, {"side": "L"}):
        assert exchange(client, "calibrate", **(SIXTH | invalid), pose="up")[-1]["op"] == "fault"
    rig.unstable = True
    assert "稳定" in exchange(client, "calibrate", **SIXTH, pose="up")[-1]["detail"]
    assert not file.exists() and "L" not in rig.events
    assert client.get(PROFILE + "?layout=BM4R2").status_code == 422
    assert client.post(PREVIEW, json=SELECTION | {"layout": "BM4R2"}).status_code == 422
    assert not exchange(client, "inspect", scope="both")[-1]["firmware"]["R"]["compatible"]


@pytest.mark.parametrize("caps", ["BM4R2 50", "BM6R 50"])
def test_four_joint_capture_preview_and_separate_rig(
    client, rig, calibrated, bench_config, monkeypatch, caps
):
    rig.caps["R"] = caps
    calibrated.R[5] = plan.Endpoint(up=2000, down=2040)
    saved = plan.DATA / "wifi-poses.json"
    plan.save_private(saved, calibrated.model_dump())
    previous = saved.read_bytes()
    sel = SELECTION | FOUR
    for pose, values in (("up", UP), ("down", DOWN)):
        pending = client.post(PREVIEW, json=sel).json()
        assert not pending["driveReady"] and "R6" in pending["driveReason"]
        assert all(set(n["rightTargets"]) == {"R1", "R2", "R5"} for n in pending["notes"])
        rig.positions["R"] = values.copy()
        response = exchange(client, "calibrate", **SIXTH, pose=pose)[-1]
        assert response["profile"]["rightSix"][pose] == values[5]
        assert response["profile"]["R"][5] == {"up": None, "down": None}
    assert saved.read_bytes() == previous
    rig.positions["R"] = UP.copy()
    revision = response["profile"]["revision"]
    assert revision != calibrated.revision("right")
    view = client.get(PROFILE, params=FOUR).json()["profile"]
    assert view["rightSix"] == {"up": 1000, "down": 980} and view["layout"] == "BM4R2"
    assert exchange(client, "monitor", scope="right")[-1]["poseRevision"] == revision
    url = "/api/training/rig"
    body = FOUR | {
        "confirm": "verified-unworn-rig",
        "R": bench_config["R"].copy(),
        "revision": revision,
        "expires": bench_config["expires"],
    }
    assert client.post(url, json=body).status_code == 409
    body["R"][5] = body["R"][4] | {"move_ms": 220, "home": 980}
    assert client.post(url, json=body).status_code == 409
    body["R"][5]["home"] = 1000
    assert client.post(url, json=body).json()["profile"]["driveReady"]
    assert client.get(url, params=FOUR).json()["R"] == body["R"]
    assert not plan.rig_path("right").exists()
    preview = client.post(PREVIEW, json=sel).json()
    assert preview["driveReady"] and preview["layout"] == "BM4R2"
    assert [n["rightTargets"]["R6"] for n in preview["notes"]] == [1000, 980]
    assert [n["rightTargets"]["R5"] for n in preview["notes"]] == [1000, 1020]
    assert exchange(client, "inspect", scope="right")[-1]["benchCheck"]["startReady"]
    rig.locked = True
    assert not exchange(client, "inspect", scope="right")[-1]["benchCheck"]["startReady"]
    rig.locked = False
    rig.events.clear()
    assert exchange(client, "drive", **sel, confirm="unworn-right-TPF")[-1]["op"] == "fault"
    assert (
        exchange(client, "drive", **SELECTION, scope="right", confirm=FOUR_CONFIRM)[-1]["op"]
        == "fault"
    )
    assert not rig.events

    async def fake(boards, notes, duration, verified, poses, emit):
        lead, jobs = plan.drive_plan(notes, poses, verified)
        assert verified.layout == "BM4R2" and list(boards) == ["R"]
        assert jobs["R"] == [
            (500, 720, -1, -1, -1, -1, -1, 980),
            (560, 720, -1, -1, -1, -1, 1020, -1),
        ]
        await emit({"op": "ready", "durationMs": duration, "prerollMs": lead})

    monkeypatch.setattr(training.wifi, "drive", fake)
    assert exchange(client, "drive", **sel, confirm=FOUR_CONFIRM)[-1]["op"] == "complete"
    rig.positions["R"][5] += 2
    exchange(client, "calibrate", **SIXTH, pose="up")
    assert not client.post(PREVIEW, json=sel).json()["driveReady"]


def test_released_reference_uses_short_arc_and_never_implies_bench_limits(client, rig, calibrated):
    points = calibrated.R
    points[0].up, points[0].down = 1800, 900
    points[1].up, points[1].down = 220, 3500
    points[4].up, points[4].down = 1510, 620
    path = plan.DATA / "wifi-poses.json"
    plan.save_private(path, calibrated.model_dump())
    before = path.read_bytes()
    rig.positions["R"] = [1250, 4080, 0, 0, 1572, 0]
    response = exchange(client, "inspect", scope="right")[-1]
    check = response["benchCheck"]
    assert response["profile"]["ready"] and not check["startReady"]
    assert "跨零" in check["reason"]
    rows = check["axes"]
    assert [a["id"] for a in rows] == ["R1", "R2", "R5"]
    assert [a["span"] for a in rows] == [900, 816, 890]
    assert [a["crossesZero"] for a in rows] == [False, True, False]
    assert [a["outside"] for a in rows] == [0, 0, 62]
    assert all(a["home"] is a["atHome"] is a["tolerance"] is None for a in rows)
    rig.positions["R"][1] = 280
    other = exchange(client, "inspect", scope="right")[-1]["benchCheck"]
    assert other["axes"][1]["outside"] == 60
    assert path.read_bytes() == before and not plan.rig_path("right").exists()
    assert "L" not in rig.events


def test_checked_home_uses_verified_start_tolerance_and_absolute_limits(
    client, rig, calibrated, bench_config
):
    body = {
        "R": bench_config["R"],
        "scope": "right",
        "revision": calibrated.revision("right"),
        "confirm": "verified-unworn-rig",
        "expires": bench_config["expires"],
    }
    body["R"][0] = body["R"][0] | {"tolerance": 8, "low": 1000}
    assert client.post("/api/training/rig", json=body).status_code == 200
    for position, ready in [(999, False), (1000, True), (1004, True), (1005, False)]:
        rig.positions["R"][0] = position
        check = exchange(client, "inspect", scope="right")[-1]["benchCheck"]
        axis = check["axes"][0]
        assert axis["home"] == 1000 and axis["tolerance"] == 4
        assert axis["atHome"] is ready and check["startReady"] is ready
        assert ("R1" in check["reason"]) is not ready
    rig.positions["R"][0] = 1000
    rig.locked = True
    status = exchange(client, "inspect", scope="right")[-1]
    assert status["profile"]["ready"] and not status["benchCheck"]["startReady"]
    assert status["benchCheck"]["diagnostics"]["locked"]
    assert "L" not in rig.events


def test_profile_ready_only_after_both_sides_have_two_endpoints_and_drive_needs_rig(client, rig):
    for side in plan.SIDES:
        for pose, values in [("up", UP), ("down", DOWN)]:
            rig.positions[side] = values.copy()
            result = exchange(client, "calibrate", side=side, finger="all", pose=pose)[-1]
            assert result["profile"]["ready"] == (side == "R" and pose == "down")
    profile = client.get(PROFILE).json()["profile"]
    assert profile["ready"] and not profile["driveReady"] and profile["revision"]
    assert profile["L"][2] == profile["R"][3] == {"up": None, "down": None}
    rig.events.clear()
    assert exchange(client, "drive", confirm="unworn-TPF", **SELECTION)[-1]["op"] == "fault"
    assert not rig.events


def test_record_history_download_and_demo_are_separate(client, rig, calibrated, monkeypatch):
    messages = exchange(client, "record", **SELECTION)
    assert [m["op"] for m in messages] == ["ready", "frame", "complete"]
    assert messages[0]["durationMs"] == 1000 and messages[0]["prerollMs"] > 0
    assert rig.events == ["open", "sample", "closed"]
    result = messages[-1]["report"]
    assert result["source"] == "wifi" and result["score"] == 100
    assert result["actual"] == result["expected"] and len(result["expected"]) == 2
    history = client.get(PROFILE).json()["history"]
    assert [r["id"] for r in history] == [result["id"]]
    assert {"actual", "expected", "notes", "samples"}.isdisjoint(history[0])
    download = client.get(DOWNLOAD + result["id"])
    assert download.status_code == 200 and download.headers["cache-control"] == "no-store"
    assert "attachment" in download.headers["content-disposition"] and KEY not in download.text
    exported = download.json()
    assert exported["samples"] == rig.rows
    assert exported["calibration"] == calibrated.endpoints()
    assert exported["reference"] == notes_for(plan.Selection(**SELECTION))
    assert exported["nominalHz"] == 50 and exported["stats"]["R"]["received"] == 50
    assert client.get(DOWNLOAD + "missing").status_code == 404
    rig.events.clear()
    # Advance the simulation clock so the real demo, evaluator and SQLite store all run.
    clock = iter(range(0, 50000, 5000))
    monkeypatch.setattr(training.wifi, "now", lambda: next(clock))
    demo = exchange(client, "demo", **SELECTION)[-1]["report"]
    assert demo["source"] == "demo" and demo["id"] != result["id"]
    assert client.get(DOWNLOAD + demo["id"]).json()["source"] == "demo"
    assert client.get(PROFILE).json()["history"] == history
    assert not rig.events


@pytest.mark.parametrize("op", ["record", "monitor"])
def test_stop_saves_raw_only_after_cleanup_and_releases_exclusive_slot(client, rig, calibrated, op):
    rig.wait_for_stop = True
    with client.websocket_connect(WS, headers=HEADERS) as ws:
        ws.send_json({"op": op} | (SELECTION if op == "record" else {}))
        assert ws.receive_json()["op"] == "ready"
        assert ws.receive_json()["op"] == "frame"
        ws.send_json({"op": "pulse"})
        busy = exchange(client, "inspect")[-1]
        assert busy["op"] == "fault" and "已有" in busy["detail"]
        ws.send_json({"op": "stop"})
        stopped = ws.receive_json()
        assert stopped["op"] == "stopped" and "report" not in stopped
        assert rig.events == ["open", "sample", "closed"]
    raw = client.get(DOWNLOAD + stopped["rawId"]).json()
    assert raw["source"] == "raw" and raw["samples"] == rig.rows and "score" not in raw
    if op == "monitor":
        assert raw["stats"]["passiveTransitions"] == stopped["motion"]
        assert len(stopped["motion"]) == 6
    else:
        assert "motion" not in stopped
    assert not client.get(PROFILE).json()["history"]
    assert exchange(client, "inspect")[-1]["op"] == "status"


def test_fault_during_sampling_never_creates_a_grade(client, rig, calibrated):
    rig.fail = True
    assert exchange(client, "record", **SELECTION)[-1]["op"] == "fault"
    assert rig.events[-1] == "closed"
    assert client.get(PROFILE).json()["history"] == []
    assert exchange(client, "inspect")[-1]["op"] == "status"


@pytest.mark.parametrize("disconnect", [True, False])
def test_page_disconnect_or_missing_heartbeat_cleans_up_without_grading(
    client, rig, calibrated, disconnect
):
    rig.wait_for_stop = True
    with client.websocket_connect(WS, headers=HEADERS) as ws:
        ws.send_json({"op": "record", **SELECTION})
        assert ws.receive_json()["op"] == "ready"
        assert ws.receive_json()["op"] == "frame"
        if disconnect:
            # Let the endpoint handle an actual disconnect before TestClient
            # cancels its application task on context manager exit.
            ws.close(code=1001)
            assert training.device.acquire(timeout=1.5)
            training.device.release()
        else:
            fault = ws.receive_json()
            assert fault["op"] == "fault" and "心跳" in fault["detail"]
    assert rig.events == ["open", "sample", "closed"]
    assert not client.get(PROFILE).json()["history"]
    records = client.get("/api/training/monitors").json()
    assert len(records) == 1
    saved = client.get(DOWNLOAD + records[0]["id"]).json()
    assert saved["samples"] == rig.rows and "score" not in saved
    assert exchange(client, "inspect")[-1]["op"] == "status"


def test_one_hand_missing_cannot_generate_numeric_score(client, rig, calibrated):
    rig.rows = [r for r in rig.rows if r["side"] == "L"]
    result = exchange(client, "record", **SELECTION)[-1]
    assert result["op"] == "complete"
    assert result["report"]["score"] is None
    assert result["report"]["coverage"] == 0 and result["report"]["reason"]


def test_pending_capture_and_one_time_delayed_evaluation(client, rig):
    first = exchange(client, "collect", **SELECTION)[-1]["report"]
    assert first["pending"] and first["score"] is None and not first["actual"]
    path = DOWNLOAD + first["id"]
    pending = client.get(path).json()
    assert pending["samples"] == rig.rows
    assert client.post(path + "/evaluate").status_code == 409
    for s in plan.SIDES:
        for state, pos in [("down", DOWN), ("up", UP)]:
            rig.positions[s] = pos.copy()
            exchange(client, "calibrate", side=s, pose=state, finger="all")
    result = client.post(path + "/evaluate").json()
    assert result["score"] == 100 and not result["pending"] and "samples" not in result
    assert result["id"] == first["id"] and result["created"] == first["created"]
    assert client.get(path).json()["samples"] == pending["samples"]
    assert client.post(path + "/evaluate").status_code == 409
    assert len(client.get(PROFILE).json()["history"]) == 1


def test_delayed_scoring_requires_original_devices(client, rig, calibrated):
    pending = exchange(client, "collect", **SELECTION)[-1]["report"]
    other = plan.empty_poses(plan.device_ids())
    other.L = calibrated.L
    other.R = calibrated.R
    other.devices["R"] = "020000000099"
    plan.save_private(plan.pair_dir() / "Right.json", {"mac": other.devices["R"], "side": "Right"})
    plan.save_private(
        plan.pair_dir() / "Right-session.json",
        {"mac": other.devices["R"], "key": KEY, "persistent": True},
    )
    plan.save_private(plan.DATA / "wifi-poses.json", other.model_dump())
    assert client.post(DOWNLOAD + pending["id"] + "/evaluate").status_code == 409


@pytest.fixture
def bench_config(calibrated):
    from datetime import UTC, datetime, timedelta

    motor = {
        "home": 1000,
        "low": 950,
        "high": 1050,
        "cap": 80,
        "speed": 300,
        "acc": 5,
        "move_ms": 160,
        "tolerance": 2,
    }
    future = (datetime.now(UTC) + timedelta(hours=5)).isoformat()
    return {
        "revision": calibrated.revision(),
        "L": [motor, motor, None, None, motor, motor],
        "R": [motor, motor, None, None, motor, None],
        "expires": future,
    }


def test_rig_review_and_staleness_no_motion(client, rig, calibrated, bench_config):
    url = "/api/training/rig"
    assert client.get(url).json()["L"] == []
    body = bench_config
    motor = body["L"][0]
    assert client.post(url, json=body).status_code == 422
    body["confirm"] = "verified-unworn-rig"
    assert client.post(url, json=body | {"revision": "stale"}).status_code == 409
    assert client.post(url, json=body | {"expires": "2020-01-01T00:00:00Z"}).status_code == 422
    assert client.post(url, json=body | {"L": [motor | {"cap": 101}] * 6}).status_code == 422
    assert client.post(url, json=body | {"R": [motor] * 6}).status_code == 409
    assert client.post(url, json=body).json()["profile"]["driveReady"]
    assert client.post(PREVIEW, json=SELECTION).json()["driveReady"]
    assert client.get(url).json()["R"] == body["R"]
    assert not rig.events
    calibrated.L[0].up += 5
    plan.save_private(plan.DATA / "wifi-poses.json", calibrated.model_dump())
    assert not client.get(PROFILE).json()["profile"]["driveReady"]


@pytest.mark.parametrize("cancel", [True, False])
def test_bench_playback_validated_and_cancelled_in_memory(
    client, rig, bench_config, monkeypatch, cancel
):
    bench_config["confirm"] = "verified-unworn-rig"
    response = client.post("/api/training/rig", json=bench_config)
    assert response.json()["profile"]["driveReady"]
    assert exchange(client, "drive", **SELECTION)[-1]["op"] == "fault"
    assert rig.events == []

    async def fake_drive(boards, notes, duration, verified, poses, emit):
        assert set(boards) == set(plan.SIDES)
        assert duration == 1000 and notes == notes_for(plan.Selection(**SELECTION))
        lead, jobs = plan.drive_plan(notes, poses, verified)
        assert jobs["L"] == [(500, 660, 1030, -1, -1, -1, -1, -1)]
        assert jobs["R"] == [(500, 660, -1, -1, -1, -1, 1020, -1)]
        rig.events.append("prepared")
        try:
            await emit({"op": "ready", "durationMs": duration, "prerollMs": 2450 + lead})
            if cancel:
                await asyncio.sleep(2)
            rig.events.append("finished")
        finally:
            rig.events.append("cleanup")

    monkeypatch.setattr(training.wifi, "drive", fake_drive)
    with client.websocket_connect(WS, headers=HEADERS) as ws:
        ws.send_json({"op": "drive", "confirm": "unworn-TPF", **SELECTION})
        assert ws.receive_json()["prerollMs"] == 2610
        if cancel:
            ws.send_json({"op": "stop"})
        result = ws.receive_json()
        assert result["op"] == ("stopped" if cancel else "complete")
        assert "卸力" in result["detail"]
    assert rig.events[:2] == ["open", "prepared"]
    assert ("finished" in rig.events) is not cancel
    assert rig.events[-2:] == ["cleanup", "closed"]
    assert not client.get(PROFILE).json()["history"]


def test_right_only_practice_without_left_pairing(client, rig, monkeypatch):
    saved = plan.empty_poses(plan.device_ids())
    saved.L[1].up, saved.L[1].down = 25, 1495
    plan.save_private(plan.DATA / "wifi-poses.json", saved.model_dump())
    real_pair = plan.pairing

    def right_only(side):
        assert side == "R"
        return real_pair(side)

    monkeypatch.setattr(plan, "pairing", right_only)
    selection = SELECTION | {"scope": "right"}
    url = PROFILE + "?scope=right"
    status = exchange(client, "inspect", scope="right")[-1]
    assert set(status["positions"]) == {"R"} and "L" not in status["profile"]
    assert not client.get(url).json()["profile"]["ready"]
    assert (
        exchange(client, "calibrate", scope="right", side="L", finger="I", pose="up")[-1]["op"]
        == "fault"
    )
    pending = exchange(client, "collect", **selection)[-1]["report"]
    assert pending["scope"] == "right" and pending["score"] is None
    assert len(pending["expected"]) == 1 and pending["expected"][0]["finger"] == "RT"
    for pose, value in [("up", UP), ("down", DOWN)]:
        rig.positions["R"] = value
        status = exchange(client, "calibrate", scope="right", side="R", finger="all", pose=pose)[-1]
        assert status["op"] == "status"
    assert client.get(url).json()["profile"]["ready"]
    assert plan.load_poses("right").L == saved.L
    scored = client.post(DOWNLOAD + pending["id"] + "/evaluate").json()
    assert scored["scope"] == "right" and scored["score"] == 100
    report = exchange(client, "record", **selection)[-1]["report"]
    assert report["score"] == 100 and report["actual"] == report["expected"] == pending["expected"]
    data = client.get(DOWNLOAD + report["id"]).json()
    assert (
        {"R"}
        == set(data["calibration"])
        == set(data["stats"])
        == {s["side"] for s in data["samples"]}
    )
    assert not any(x == "L" for x in rig.events)
    assert len(client.get(url).json()["history"]) == 2
    monkeypatch.setattr(plan, "pairing", real_pair)
    assert not client.get(PROFILE).json()["history"]
    assert not client.get(PROFILE).json()["profile"]["ready"]


def test_right_only_rig_scope_and_revision(client, rig, calibrated, bench_config, monkeypatch):
    url = "/api/training/rig"
    body = bench_config | {
        "scope": "right",
        "revision": calibrated.revision("right"),
        "confirm": "verified-unworn-rig",
    }
    assert client.post(url, json=body).status_code == 409
    del body["L"]
    assert client.post(url, json=body).json()["profile"]["driveReady"]
    assert "L" not in client.get(url + "?scope=right").json()
    assert not plan.rig_path("both").exists()
    calibrated.L[1].up = 0
    plan.save_private(plan.DATA / "wifi-poses.json", calibrated.model_dump())
    selection = SELECTION | {"scope": "right"}
    plan_reply = client.post(PREVIEW, json=selection).json()
    assert plan_reply["driveReady"] and len(plan_reply["actions"]) == 1
    for scope, confirm in [("both", "unworn-right-TPF"), ("right", "unworn-TPF")]:
        assert (
            exchange(client, "drive", scope=scope, confirm=confirm, **SELECTION)[-1]["op"]
            == "fault"
        )
    assert not rig.events

    async def fake(boards, notes, duration, verified, poses, emit):
        lead, jobs = plan.drive_plan(notes, poses, verified)
        assert list(boards) == list(jobs) == ["R"]
        assert jobs["R"] == [(500, 660, -1, -1, -1, -1, 1020, -1)]
        await emit({"op": "ready", "durationMs": duration, "prerollMs": lead})

    monkeypatch.setattr(training.wifi, "drive", fake)
    outcome = exchange(client, "drive", confirm="unworn-right-TPF", **selection)[-1]
    assert outcome["op"] == "complete" and "右手" in outcome["detail"]
    calibrated.R[1].up += 4
    plan.save_private(plan.DATA / "wifi-poses.json", calibrated.model_dump())
    assert not client.post(PREVIEW, json=selection).json()["driveReady"]


def test_right_only_partial_motion_and_stop(client, rig):
    for pose, value in [("up", UP), ("down", DOWN)]:
        rig.positions["R"] = value
        exchange(client, "calibrate", scope="right", side="R", finger="I", pose=pose)
    rig.wait_for_stop = True
    with client.websocket_connect(WS, headers=HEADERS) as ws:
        ws.send_json({"op": "monitor", "scope": "right"})
        assert ws.receive_json()["op"] == "ready"
        assert ws.receive_json()["op"] == "frame"
        ws.send_json({"op": "pulse", "scope": "right"})
        ws.send_json({"op": "stop", "scope": "right"})
        done = ws.receive_json()
    assert done["op"] == "stopped" and done["poseRevision"]
    assert {m["finger"] for m in done["motion"]} == {"RI", "RM", "RT"}
    raw = client.get(DOWNLOAD + done["rawId"]).json()
    assert raw["scope"] == "right" and set(raw["calibration"]) == {"R"}


def test_right_encoder_wrap_scores_but_cannot_move(client, rig, calibrated, bench_config):
    calibrated.R[1].up, calibrated.R[1].down = 4090, 14
    plan.save_private(plan.DATA / "wifi-poses.json", calibrated.model_dump())
    info = client.get(PROFILE + "?scope=right").json()["profile"]
    assert (
        info["ready"]
        and not info["driveReady"]
        and "R2" in info["driveReason"]
        and "跨零" in info["driveReason"]
    )
    for row in rig.rows:
        if row["side"] == "R":
            row["values"][1] = 4090
    result = exchange(client, "record", scope="right", **SELECTION)[-1]["report"]
    assert result["score"] == 100
    rig.events.clear()
    payload = {
        "scope": "right",
        "R": bench_config["R"],
        "expires": bench_config["expires"],
        "confirm": "verified-unworn-rig",
        "revision": info["revision"],
    }
    assert client.post("/api/training/rig", json=payload).status_code == 409
    error = exchange(client, "drive", scope="right", confirm="unworn-right-TPF", **SELECTION)[-1]
    assert error["op"] == "fault" and "跨零" in error["detail"] and not rig.events
    plan.capture("R", "M", "up", [{"R": [0, v, 0, 0, 0, 0]} for v in (4095, 1, 0)], "right")
    assert plan.load_poses("right").R[1].up == 0
    with pytest.raises(ValueError, match="不稳定"):
        plan.capture("R", "M", "up", [{"R": [0, v, 0, 0, 0, 0]} for v in (4093, 2, 0)], "right")
    assert plan.load_poses("right").R[1].up == 0


def test_observation_replay_uses_recorded_endpoints_and_only_the_selected_hand(
    client, rig, calibrated
):
    base = "/api/training/monitors"
    done = exchange(client, "monitor", scope="right")[-1]
    assert done["actions"] == [{"tMs": 500, "finger": "RT", "action": "down"}]
    assert client.get(base).json() == []
    identifier = done["rawId"]
    assert client.get(base + "?scope=right").json()[0]["id"] == identifier
    uri = base + "/" + identifier
    assert client.get(uri).status_code == 404
    before = client.get(DOWNLOAD + identifier).content
    rig.events.clear()
    calibrated.R[4].down = 1200
    plan.save_private(plan.DATA / "wifi-poses.json", calibrated.model_dump())
    report = client.get(uri + "?scope=right").json()
    assert report["actions"] == done["actions"]
    assert report["axes"] == {"R": [1, 2, 5]} and "score" not in report
    csv = client.get(uri + "?scope=right&export=true")
    assert csv.status_code == 200 and "右手,拇指,5,放下" in csv.text
    assert not rig.events and client.get(DOWNLOAD + identifier).content == before
    assert client.get(PROFILE + "?scope=right").json()["history"] == []


def test_unmarked_monitor_not_scored_or_rebound_to_later_endpoints(client, rig):
    identifier = exchange(client, "monitor", scope="right")[-1]["rawId"]
    uri = "/api/training/monitors/" + identifier + "?scope=right"
    assert client.get(uri).json()["actions"] is None
    assert client.get(uri + "&export=true").status_code == 409


def test_right_mapping_omits_previous_sixth_channel(client, rig, calibrated):
    p = calibrated
    fingerprint = p.revision("right")
    p.R[5].up, p.R[5].down = 2, 3900
    plan.save_private(plan.DATA / "wifi-poses.json", p.model_dump())
    assert p.revision("right") == fingerprint
    before = p.R[5].model_dump()
    value = exchange(client, "calibrate", scope="right", side="R", finger="T", pose="up")[-1][
        "profile"
    ]
    assert value["R"][5] == {"up": None, "down": None}
    assert plan.load_poses("right").R[5].model_dump() == before
    selection = SELECTION | {"scope": "right"}
    projected = client.post(PREVIEW, json=selection).json()["notes"]
    assert projected[0]["rightTargets"] == {"R1": 1000, "R2": 1000, "R5": 1000}
    assert projected[1]["rightTargets"] == {"R1": 1000, "R2": 1000, "R5": 1020}
    assert exchange(client, "record", **selection)[-1]["report"]["score"] == 100


def test_review_of_legacy_incomplete_record_uses_original_data(client, rig, calibrated):
    import json
    from contextlib import closing

    for row in rig.rows:
        if row["side"] == "R":
            row["values"][1] = 1015
            row["values"][4] = 1000
    live = exchange(client, "record", scope="right", **SELECTION)[-1]["report"]
    assert live["score"] is None
    identifier = live["id"]
    path = DOWNLOAD + identifier
    old = client.get(path).json()
    old.pop("perFinger", None)
    old["missed"] = 0
    with closing(training.db()) as conn, conn:
        conn.execute("UPDATE sessions SET body=? WHERE id=?", (json.dumps(old), identifier))
    before = client.get(path).content
    rig.events.clear()
    calibrated.R[4].down = 0
    plan.save_private(plan.DATA / "wifi-poses.json", calibrated.model_dump())
    report = client.get(path + "?review=true").json()
    assert report["score"] is None and report["reviewed"]
    assert "samples" not in report and "binding" not in report
    assert report["perFinger"]["RT"]["missed"] == 1
    assert report["perFinger"]["RM"]["score"] is None
    assert client.get(path).content == before
    assert not rig.events


def test_inspect_and_report_quality_are_independent_of_the_score(client, rig, calibrated):
    right = exchange(client, "inspect", scope="right")[-1]
    assert right["posture"] == {"RI": "up", "RM": "up", "RT": "up"}
    rig.positions["R"] = [1030, 1015, 1000, 1000, 1020, None]
    right = exchange(client, "inspect", scope="right")[-1]
    assert right["posture"] == {"RI": "down", "RM": "unknown", "RT": "down"}
    grading = exchange(client, "record", scope="right", **SELECTION)[-1]["report"]
    assert grading["sampling"]["R"] == {"received": 50, "dropped": 0}
    assert grading["score"] == 100
