import asyncio
import base64
import json
import struct
from contextlib import asynccontextmanager

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

from bemaster import coach
from bemaster.app import app
from bemaster.coach import map_api

AUDIO = "audio/pcm"
URL = "/api/coach/recognize"
LOCAL = "http://127.0.0.1:8000"
SOCKET = "ws://127.0.0.1:8000/api/coach/realtime"


@pytest.mark.parametrize(
    ("text", "score", "expected"),
    [
        ("把这一小节再放慢一点", 0.95, "slowBar"),
        ("暂停", 0.20, "clarify"),
        ("不要暂停", 0.99, "ignore"),
        ("开始练习", 0.99, "manual"),
        ("随意的输出", 1, "clarify"),
    ],
)
def test_local_restricted_commands(monkeypatch, text, score, expected):
    monkeypatch.setattr(
        coach, "recognize", lambda _: coach.Recognition(text=text, confidence=score)
    )
    with TestClient(app) as client:
        response = client.post(URL, headers={"Content-Type": AUDIO}, content=bytes(4000))
        assert response.json()["intent"] == expected
        assert response.headers["cache-control"] == "no-store"


def test_size_format_fallback(monkeypatch):
    def unavailable(_):
        raise OSError()

    monkeypatch.setattr(coach, "recognize", unavailable)
    headers = {"Content-Type": AUDIO}
    with TestClient(app) as client:
        assert client.post(URL, content=b"data").status_code == 415
        assert client.post(URL, headers=headers, content=bytes(4001)).status_code == 400
        assert (
            client.post(URL, headers=headers, content=bytes(coach.MAX_BYTES + 2)).status_code == 413
        )
        assert client.post(URL, headers=headers, content=bytes(6000)).status_code == 503
        assert client.get("/api/health").status_code == 200


def test_cloud_key_and_origin_gates(monkeypatch, tmp_path):
    monkeypatch.delenv("MAP_API_KEY", raising=False)
    monkeypatch.setattr(map_api, "KEY_FILE", tmp_path / "map.key")
    monkeypatch.setattr(coach, "available", lambda: True)
    with TestClient(app) as client:
        assert not client.get("/api/coach/status").json()["mapReady"]
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(SOCKET, headers={"origin": LOCAL}),
        ):
            pass
        map_api.KEY_FILE.write_text("secret-for-test", encoding="utf8")
        status = client.get("/api/coach/status")
        assert status.json()["mapReady"] and "secret-for-test" not in status.text
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(SOCKET, headers={"origin": "https://example.org"}),
        ):
            pass


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        (["放慢", "本小节。"], "slowBar"),
        (["手动播放"], "manual"),
        (["放慢速度=slower"], "clarify"),
        (["暂停", "停止"], "clarify"),
        (["不要暂停"], "clarify"),
    ],
)
def test_map_realtime_boundaries(monkeypatch, parts, expected):
    monkeypatch.setenv("MAP_API_KEY", "test-only")
    outgoing = []
    messages = asyncio.Queue()

    def respond(event_type, **kwargs):
        messages.put_nowait(json.dumps({"type": event_type, **kwargs}))

    class Upstream:
        async def recv(self):
            return await messages.get()

        async def send(self, data):
            frame = json.loads(data)
            outgoing.append(frame)
            if frame["type"] == "session.init":
                respond("session.created")
            elif frame["type"] == "input.append":
                assert frame["input"]["force_listen"] is False
                if not any(base64.b64decode(frame["input"]["audio"])):
                    for part in parts:
                        respond("response.output.delta", kind="text", text=part)
                    respond("response.output.delta", kind="audio", audio="ignored")
                respond("response.output.delta", kind="listen")

    @asynccontextmanager
    async def connect(endpoint, additional_headers, **kwargs):
        assert endpoint == map_api.ENDPOINT
        assert additional_headers == {"Authorization": "Bearer test-only"}
        respond("session.queued")
        respond("session.queue_update")
        respond("session.queue_done")
        yield Upstream()

    monkeypatch.setattr(map_api, "connect", connect)
    with (
        TestClient(app) as client,
        client.websocket_connect(SOCKET, headers={"origin": LOCAL}) as ws,
    ):
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(struct.pack("<hh", -32768, 16384) + bytes(map_api.CHUNK - 4))
        ws.send_text("finish")
        result = ws.receive_json()
        assert result["intent"] == expected
        if expected == "clarify":
            assert result["text"] == ""
        else:
            assert result["text"] in coach.COMMANDS[expected]
        assert "test-only" not in str(result)
        assert ws.receive()["type"] == "websocket.close"
    assert [frame["type"] for frame in outgoing] == [
        "session.init",
        "input.append",
        "input.append",
        "session.close",
    ]
    samples = base64.b64decode(outgoing[1]["input"]["audio"])
    assert len(samples) == 64000 and struct.unpack("<ff", samples[:8]) == (-1, 0.5)
    assert not any(base64.b64decode(outgoing[2]["input"]["audio"]))


def test_map_waits_for_recording_to_finish_before_returning_early_label():
    finished = asyncio.Event()

    class Upstream:
        def __init__(self):
            self.frames = iter([{"kind": "text", "text": "暂停"}, {"kind": "listen"}])

        async def recv(self):
            frame = next(self.frames, None)
            if frame is None:
                finished.set()
                frame = {"kind": "listen"}
            return json.dumps({"type": "response.output.delta", **frame})

    assert asyncio.run(map_api.read_label(Upstream(), finished)) == "暂停"
    assert finished.is_set()
