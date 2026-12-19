import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from bemaster.app import app
from bemaster.hand import api, session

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
