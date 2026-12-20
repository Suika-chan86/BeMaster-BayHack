import asyncio
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from .coach import router as coach
from .diagnostics import FRAMES, check_loopback
from .hand.api import router as hand
from .hand.training import router as training

app = FastAPI(title="BeMaster")
app.include_router(coach)
app.include_router(hand)
app.include_router(training)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"mode": "simulation"}


@app.websocket("/ws/check")
async def check(socket: WebSocket) -> None:
    await socket.accept()
    try:
        start = asyncio.get_running_loop().time()
        for frame in FRAMES:
            deadline = start + frame.targetMs / 1000
            await asyncio.sleep(max(0, deadline - asyncio.get_running_loop().time()))
            result = await asyncio.to_thread(check_loopback, frame)
            await socket.send_json(result.model_dump())
        await socket.close()
    except WebSocketDisconnect:
        return


assets = Path(__file__).resolve().parents[1] / "dist"
if (assets / "index.html").is_file():
    app.mount("/", StaticFiles(directory=assets, html=True), name="web")
