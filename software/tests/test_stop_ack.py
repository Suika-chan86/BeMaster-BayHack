"""A browser stop can arrive while natural completion is awaiting the last STOP ACK."""

import asyncio
from types import SimpleNamespace

import pytest

from bemaster.hand import training, wifi


@pytest.mark.parametrize(("scope", "delayed"), [("right", "R"), ("both", "L"), ("both", "R")])
@pytest.mark.parametrize("lost", [False, True])
def test_stop_during_release_confirmation(monkeypatch, scope, delayed, lost):
    async def run():
        sides = {"R"} if scope == "right" else {"L", "R"}
        sent, confirmed = set(), set()
        all_sent = asyncio.Event()
        clicked = asyncio.Event()
        deliver = asyncio.Event()

        class Board(wifi.Board):
            async def call(self, command, **kwargs):
                if command == "SENSE":
                    return "POSE 100 1000 1000 1000 1000 1000 " + (
                        "-1" if self.side == "R" else "1000"
                    )
                op, session = command.split()
                if op == "STATE" and kwargs.get("allow_closed"):
                    return "ERR closed"
                assert op == "STOP"
                sent.add(self.side)
                if sent == sides:
                    all_sent.set()
                if self.side == delayed:
                    await deliver.wait()
                    if lost:
                        raise ValueError("STOP 超时")
                confirmed.add(self.side)
                return f"STOPPED {session}"

        class Socket:
            async def send_json(self, msg):
                pass

            async def receive_json(self):
                await all_sent.wait()
                clicked.set()
                return {"op": "stop"}

        async def perform(req, emit, stop):
            boards = {s: Board(s) for s in sides}
            async with wifi.supervised(boards, drive=True):
                await emit({"op": "ready"})
            return {"op": "complete", "detail": "已确认卸力"}

        monkeypatch.setattr(training, "perform", perform)
        req = SimpleNamespace(scope=scope, op="drive")
        async with asyncio.timeout(2):
            task = asyncio.create_task(training.session(Socket(), req))
            await clicked.wait()
            # Give the WebSocket watcher time to cancel the job while the ACK is pending.
            await asyncio.sleep(0.01)
            premature = task.done()
            deliver.set()
            if lost:
                with pytest.raises(ValueError, match="未确认.*卸力"):
                    await task
                assert delayed not in confirmed
            else:
                reply = await task
                assert confirmed == sides
                assert "已确认卸力" in reply["detail"]
            assert not premature

    asyncio.run(run())
