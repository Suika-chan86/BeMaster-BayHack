import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from bemaster.app import app
from bemaster.hand import api, homing, session

HEADERS = {"origin": "http://127.0.0.1:8000", "host": "127.0.0.1:8000"}
RUN = {
    "op": "prepare",
    "song": "star",
    "confirm": "unworn-TPF",
    "calibration": "fixture",
    "fingering": "pendant-c-v1",
    "bpm": 60,
    "shapes": ["111111", "111111", "011011", "011011"],
    "start": 0,
    "repeat": 0,
}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "CONFIG", tmp_path / "right-hand.json")
    monkeypatch.setattr(api, "fault", "")
    monkeypatch.setattr(api, "last_check", None)
    with TestClient(app, client=("127.0.0.1", 52301)) as client:
        yield client


def query(client, msg):
    with client.websocket_connect("/ws/hand", headers=HEADERS) as ws:
        ws.send_json(msg)
        return ws.receive_json()


def test_origin_and_calibration_required(client):
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect("/ws/hand", headers=HEADERS | {"origin": "https://example.org"}),
    ):
        pass
    assert "right-hand.json" in query(client, RUN)["detail"]


@pytest.fixture
def events(hand, monkeypatch):
    hand.fingering = RUN["fingering"]
    api.CONFIG.write_text(hand.model_dump_json())
    history = []

    class FakeBus:
        settled = frozenset(range(1, 7))

        def __init__(self, port, serial_number):
            assert (port, serial_number) == ("virtual", "fixture")
            history.append("open")

        def inspect(self):
            history.append("inspect")
            return dict.fromkeys(range(1, 7), 1000)

        def prepare(self, axes, guard):
            guard()
            history.append("prepare")

        def feedback(self):
            return dict.fromkeys(range(1, 7), 1000)

        def move(self, targets):
            history.append(targets)

        def close(self):
            history.append("close")

    monkeypatch.setattr(api, "Bus", FakeBus)
    monkeypatch.setattr(session, "Bus", FakeBus)
    monkeypatch.setattr(homing, "Bus", FakeBus)
    return history


def test_read_only_and_invalid_request(client, events):
    assert query(client, {"op": "inspect"})["positions"] == [1000] * 6
    assert events == ["open", "inspect", "close"]
    for patch in [
        {"shapes": ["123"]},
        {"shapes": ["000000"] * 4},
        {"song": "absent"},
        {"repeat": None},
        {"calibration": "old"},
        {"confirm": False},
        {"bpm": float(0)},
        {"targets": [1]},
    ]:
        assert query(client, RUN | patch)["op"] == "fault"
    assert events == ["open", "inspect", "close"]


def test_stop_cancels_pending_and_releases_first(client, events):
    with client.websocket_connect("/ws/hand", headers=HEADERS) as ws:
        ws.send_json(RUN)
        assert ws.receive_json()["op"] == "ready"
        assert "已有" in query(client, {"op": "inspect"})["detail"]
        ws.send_json({"op": "stop"})
        assert ws.receive_json()["op"] == "released"
        assert events == ["open", "prepare", "close"]


def test_clock_fault_latches_and_requires_reset(client, events):
    with client.websocket_connect("/ws/hand", headers=HEADERS) as ws:
        ws.send_json(RUN)
        assert ws.receive_json()["op"] == "ready"
        ws.send_json({"op": "pulse", "elapsed": 1})
        assert ws.receive_json()["op"] == "fault"
    assert query(client, RUN)["op"] == "fault"
    assert events == ["open", "prepare", "close"]
    assert query(client, {"op": "reset", "powerOff": True})["op"] == "reset"
    assert query(client, {"op": "inspect"})["op"] == "inspected"


def test_missing_heartbeat_releases(client, events):
    with client.websocket_connect("/ws/hand", headers=HEADERS) as ws:
        ws.send_json(RUN)
        assert ws.receive_json()["op"] == "ready"
        t0 = time.monotonic()
        msg = ws.receive_json()
        assert time.monotonic() - t0 < 1.5
        assert "心跳" in msg["detail"]
        assert events == ["open", "prepare", "close"]


@pytest.fixture
def draft(client, events, monkeypatch):
    data = json.loads((Path(__file__).parents[1] / "data/right-hand.example.json").read_text())
    data.update(port="virtual", serial_number="fixture")
    api.CONFIG.write_text(json.dumps(data))
    positions = dict.fromkeys(range(1, 7), 1000)

    def read(_):
        events.append("inspect")
        return positions.copy()

    monkeypatch.setattr(api.Bus, "inspect", read)
    viewed = query(client, {"op": "inspect"})
    assert viewed["calibration"] is None
    assert viewed["positions"] == list(positions.values())
    assert set(viewed["draft"]) == {"revision", "joints"}
    assert events == ["open", "inspect", "close"]
    events.clear()
    return positions, {
        "op": "capture",
        "revision": viewed["draft"]["revision"],
        "action": "homeDown",
        "finger": "ALL",
    }


def test_capture_readonly_and_not_ready(client, events, draft):
    pos, req = draft
    pos[6] = 0
    reply = query(client, req)
    assert reply["op"] == "inspected"
    assert reply["calibration"] is None
    assert events == ["open", "inspect", "inspect", "close"]
    assert reply["draft"]["joints"][5] == {"id": 6, "home": 0, "down": 0, "up": None}
    assert "位置采集" in query(client, RUN)["detail"]
    assert (
        "位置采集"
        in query(
            client,
            {
                "op": "cycle",
                "finger": "RI",
                "confirm": "unworn-TPF-fixture",
                "calibration": "fixture",
            },
        )["detail"]
    )
    assert query(client, req)["op"] == "captureError"
    assert len(events) == 4
    pos[5], pos[6] = 900, 80
    req.update(action="other", finger="RT", revision=reply["draft"]["revision"])
    result = query(client, req)
    assert result["op"] == "inspected"
    saved = json.loads(api.CONFIG.read_text())
    assert [j["up"] for j in saved["joints"]] == [None, None, None, None, 900, 80]
    assert not saved["bench_verified"] and saved["joints"][0]["speed_pct"] == 90
    assert saved["joints"][4]["speed_pct"] is None
    assert not any(k in events for k in ("move", "prepare"))


def test_capture_rejects_arbitrary_values_and_verified_config(client, events, draft, hand):
    _, req = draft
    original = api.CONFIG.read_bytes()
    for change in [
        {"finger": "RR", "action": "homeUp"},
        {"finger": "ALL", "action": "other"},
        {"finger": "R5"},
        {"positions": [500] * 6},
        {"bench_verified": True},
    ]:
        assert query(client, req | change)["op"] == "captureError"
    assert api.CONFIG.read_bytes() == original
    ready = hand.model_dump_json()
    api.CONFIG.write_text(ready)
    assert query(client, req)["op"] == "captureError"
    assert api.CONFIG.read_text() == ready
    assert not events


def test_capture_stability_and_atomic_pair(client, draft, monkeypatch):
    pos, req = draft
    result = query(client, req)
    req.update(finger="RT", action="other", revision=result["draft"]["revision"])
    original = api.CONFIG.read_bytes()
    pos[5], pos[6] = 950, 1300
    assert "M6" in query(client, req)["detail"]
    assert api.CONFIG.read_bytes() == original
    pos[6] = 1050
    unstable = iter([pos, pos | {5: 960}])
    monkeypatch.setattr(api.Bus, "inspect", lambda _: next(unstable))
    assert "未稳定" in query(client, req)["detail"]
    assert api.CONFIG.read_bytes() == original


def test_capture_raised_home_first(client, draft):
    pos, req = draft
    result = query(client, req | {"finger": "RI", "action": "homeUp"})
    assert result["draft"]["joints"][0] == {"id": 1, "home": 1000, "up": 1000, "down": None}
    pos[1] = 1120
    other = query(
        client, req | {"finger": "RI", "action": "other", "revision": result["draft"]["revision"]}
    )
    assert other["draft"]["joints"][0] == {"id": 1, "home": 1000, "up": 1000, "down": 1120}


def home_request(check):
    return {"op": "home600", "confirm": "all-six-detached-unloaded", "ticket": check["homeTicket"]}


@pytest.mark.parametrize(
    "change", [{"confirm": "unworn-TPF"}, {"target": 1200}, {"ticket": "made-up"}, {"speed": 8000}]
)
def test_detached_home_requires_fresh_check_and_exact_command(client, events, draft, change):
    check = query(client, {"op": "inspect"})
    req = home_request(check)
    events.clear()
    assert query(client, req | change)["op"] == "homeRejected"
    assert query(client, req)["op"] == "homeRejected"
    assert not events


def test_detached_home_binds_to_device_and_expires(client, events, draft, monkeypatch):
    request = home_request(query(client, {"op": "inspect"}))
    old = api.CONFIG.read_text()
    api.CONFIG.write_text(old.replace("fixture", "another"))
    assert query(client, request)["op"] == "homeRejected"
    api.CONFIG.write_text(old)
    request = home_request(query(client, {"op": "inspect"}))
    events.clear()
    from dataclasses import replace

    monkeypatch.setattr(api, "last_check", replace(api.last_check, expires=0))
    assert query(client, request)["op"] == "homeRejected" and not events


def test_homing_in_draft_does_not_enable_calibration_or_capture(client, events, draft):
    pos, _ = draft
    pos.update(dict.fromkeys(pos, 600))
    original = api.CONFIG.read_bytes()
    request = home_request(query(client, {"op": "inspect"}))
    reply = query(client, request)
    assert reply == {"op": "released", "homed": True, "positions": [600] * 6}
    assert query(client, request)["op"] == "homeRejected"
    assert api.CONFIG.read_bytes() == original and "prepare" not in events
    assert "位置采集" in query(client, RUN)["detail"]


def test_stop_during_home_handshake_stays_unpowered(client, events, draft):
    req = home_request(query(client, {"op": "inspect"}))
    with client.websocket_connect("/ws/hand", headers=HEADERS) as ws:
        ws.send_json(req)
        assert ws.receive_json()["op"] == "ready"
        ws.send_json({"op": "stop"})
        assert ws.receive_json() == {"op": "released", "homed": False, "positions": None}
    assert "prepare" not in events
