"""Collect encoder endpoints in a local, unverified R17 draft. Never drive an axis."""

import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal, Self

from pydantic import ConfigDict, Field, model_validator

from bemaster.score.models import Data, Label

from .actions import CHANNELS, Finger, Step, max_span


class Capture(Data):
    op: Literal["capture"]
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    finger: Finger | Literal["ALL"]
    action: Literal["homeDown", "homeUp", "other"]

    @model_validator(mode="after")
    def valid_pose(self) -> Self:
        if self.finger == "ALL" and self.action != "homeDown":
            raise ValueError("全手只可采集放下和托持起点")
        if self.finger in ("RR", "RP") and self.action == "homeUp":
            raise ValueError("托持指须以放下位为起点")
        return self


class Endpoint(Data):
    model_config = ConfigDict(extra="ignore")
    id: int
    home: Step | None
    down: Step | None
    up: Step | None

    def set_sample(self, action: str, pos: int) -> None:
        if action == "other":
            if self.home is None or self.home not in (self.down, self.up):
                raise ValueError(f"M{self.id} 请先采集起点")
            if self.home == self.down:
                self.up = pos
            else:
                self.down = pos
        elif action == "homeDown":
            self.home = self.down = pos
        else:
            self.home = self.up = pos
        if (
            self.up is not None
            and self.down is not None
            and not 2 < abs(self.up - self.down) <= max_span(self.id)
        ):
            raise ValueError(f"M{self.id} 两端过近、跨零或超过装配行程，请核对位置")


class Draft(Data):
    # Only the endpoint fields are projected to the browser. Keep everything else on disk.
    model_config = ConfigDict(extra="ignore")
    assembly: Literal["R17-right-TPF"]
    fingering: Literal["pendant-c-v1"]
    port: Label
    serial_number: Label
    revision: str
    joints: list[Endpoint]

    @classmethod
    def read(cls, raw: bytes) -> Self:
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("bench_verified") is not False:
            raise ValueError("只能向未确认的调试配置采集位置")
        draft = cls.model_validate(data | {"revision": hashlib.sha256(raw).hexdigest()})
        if [j.id for j in draft.joints] != list(range(1, 7)):
            raise ValueError("配置须依次包含 1–6 号舵机")
        return draft

    def view(self) -> dict:
        return self.model_dump(include={"revision", "joints"})

    def save(self, path: Path, req: Capture, positions: dict[int, int]) -> Self:
        raw = path.read_bytes()
        if self.revision != req.revision or hashlib.sha256(raw).hexdigest() != req.revision:
            raise ValueError("配置已更新，请重新读取设备")
        doc = json.loads(raw)
        ids = range(1, 7) if req.finger == "ALL" else CHANNELS[req.finger]
        for i in ids:
            sample = self.joints[i - 1].model_copy()
            sample.set_sample(req.action, positions[i])
            doc["joints"][i - 1].update(sample.model_dump())
        updated = (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode()
        draft = Draft.read(updated)
        with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as f:
            f.write(updated)
            f.close()
            if path.read_bytes() != raw:
                raise ValueError("配置已更新，请重新读取设备")
            Path(f.name).replace(path)
        return draft
