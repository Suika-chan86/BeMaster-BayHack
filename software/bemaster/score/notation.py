"""Read compact jianpu or a normalized score. Never infer omitted beats."""

import json
import re
from pathlib import Path

from .models import PITCHES, PPQ, Event, Header, Score, ScoreError

TOKEN = re.compile(r"([#b]?)([0-7])('+|,+)?(/{0,2})(\.?)(~?)")
SCALE = (0, 2, 4, 5, 7, 9, 11)


def midi(score: Score, event: Event) -> int | None:
    if not event.degree:
        return None
    return PITCHES[score.key] + SCALE[event.degree - 1] + event.accidental + 12 * event.octave


def validate(score: Score) -> None:
    seen = set()
    cursor = 0
    previous = None
    for event in score.events:
        bar = cursor // score.bar_ticks + 1
        if event.id in seen:
            raise ScoreError("duplicate", "事件 ID 重复", bar, event.id)
        seen.add(event.id)
        if event.startTick != cursor:
            raise ScoreError(
                "timing", "事件有重叠或空缺，请显式写出休止", bar, event.id, expectedTick=cursor
            )
        if not event.degree and (event.accidental or event.octave or event.tieToNext):
            raise ScoreError("rest", "休止不能升降、移八度或连音", bar, event.id)
        if previous and previous.tieToNext and midi(score, previous) != midi(score, event):
            raise ScoreError("tie", "连音必须连接相同音高", bar, event.id)
        cursor += event.durationTick
        if cursor > bar * score.bar_ticks:
            raise ScoreError("cross_bar", "跨小节请拆成两个音并用连音连接", bar, event.id)
        previous = event
    if previous.tieToNext:
        raise ScoreError("tie", "末尾缺少连音目标", bar, previous.id)
    if cursor % score.bar_ticks:
        raise ScoreError("meter", "末小节时值不足", bar, previous.id)
    if score.words is not None and len(score.words) != bar:
        raise ScoreError("words", "分小节歌词数量与谱面不一致")


def parse_score(data: dict) -> Score:
    if not isinstance(data, dict):
        raise ScoreError("format", "每首曲谱应为 JSON 对象")
    if "notation" not in data:
        score = Score.model_validate(data)
        validate(score)
        return score
    metadata = dict(data)
    notation = metadata.pop("notation")
    if not isinstance(notation, str) or "events" in metadata:
        raise ScoreError("format", "请单独提供 notation 文本或 events 列表")
    # Let the same schema validate headers for both formats before expanding tokens.
    header = Header.model_validate(
        {
            "schema": "bemaster.score.v1",
            "key": "C",
            "meter": "4/4",
            "bpm": 80,
            **metadata,
        }
    )
    events = []
    cursor = 0
    bars = notation.strip().removesuffix("|").removeprefix("|").split("|")
    for bar, raw in enumerate(bars, 1):
        start = cursor
        for token in raw.split():
            tokens = list(token) if re.fullmatch("[0-7-]+", token) else [token]
            for symbol in tokens:
                eid = f"n{len(events) + 1}"
                if symbol == "-" and cursor > start:
                    events[-1].durationTick += PPQ
                    cursor += PPQ
                    continue
                match = TOKEN.fullmatch(symbol)
                if not match:
                    raise ScoreError("token", f"无法识别符号 {symbol}", bar, eid)
                alter, degree, octave, short, dot, tie = match.groups()
                octave = octave or ""
                duration = PPQ >> len(short)
                if dot:
                    duration += duration // 2
                events.append(
                    Event(
                        id=eid,
                        startTick=cursor,
                        durationTick=duration,
                        degree=int(degree),
                        accidental={"": 0, "#": 1, "b": -1}[alter],
                        octave=octave.count("'") - octave.count(","),
                        tieToNext=bool(tie),
                    )
                )
                cursor += duration
        if cursor - start != header.bar_ticks:
            raise ScoreError(
                "meter", f"第 {bar} 小节应为 {header.bar_ticks} tick，实际 {cursor - start}", bar
            )
    score = Score.model_validate({**header.model_dump(by_alias=True), "events": events})
    validate(score)
    return score


def read_input(path: Path) -> list:
    raw = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".txt":
        return [{"scoreId": path.stem, "title": path.stem, "notation": raw}]
    data = json.loads(raw)
    if data == []:
        raise ScoreError("empty", "曲谱文件为空")
    return data if isinstance(data, list) else [data]
