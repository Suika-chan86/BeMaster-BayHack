from fastapi.testclient import TestClient

from bemaster.app import app


def test_simulated_change_reaches_browser() -> None:
    with TestClient(app) as client, client.websocket_connect("/ws/check") as socket:
        initial = socket.receive_json()
        changed = socket.receive_json()

    assert initial["mode"] == changed["mode"] == "simulation"
    assert initial["targetMs"] == 0
    assert initial["holes"] == dict.fromkeys(("LI", "LM", "LT", "RI", "RM", "RT"), 1)
    assert changed["targetMs"] == 1000
    assert changed["holes"] == {**initial["holes"], "RI": 0}
