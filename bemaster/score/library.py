"""Content-aware import and an explicit browser export of compatible scores."""

import json
import sqlite3
from pathlib import Path

from pydantic import ValidationError

from .compiler import compile_score, simulation
from .models import PPQ, Profile, Score, ScoreError
from .notation import parse_score, read_input


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS scores(
      id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL, source TEXT NOT NULL,
      initials TEXT NOT NULL, score TEXT NOT NULL,
      updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    return db


def diagnostic(exc: Exception) -> dict:
    if isinstance(exc, ScoreError):
        return exc.info
    if isinstance(exc, ValidationError):
        return {"code": "schema", "issues": exc.errors(include_url=False, include_input=False)[:8]}
    return {"code": "input", "message": str(exc)}


def store(db: sqlite3.Connection, score: Score, replace: bool) -> str:
    doc = score.model_dump_json(by_alias=True)
    old = db.execute("SELECT score FROM scores WHERE id=?", (score.scoreId,)).fetchone()
    if old and old[0] == doc:
        return "unchanged"
    if old and not replace:
        raise ScoreError("conflict", f"{score.scoreId} 已存在且内容不同，核对后用 --replace 更新")
    db.execute(
        """INSERT INTO scores(id,title,source,initials,score) VALUES (?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET title=excluded.title,source=excluded.source,
        initials=excluded.initials,score=excluded.score,updated_at=CURRENT_TIMESTAMP""",
        (score.scoreId, score.title, score.source, score.initials, doc),
    )
    return "updated" if old else "added"


def ingest(db: sqlite3.Connection, paths: list[Path], replace: bool = False) -> dict:
    report = {"added": 0, "updated": 0, "unchanged": 0, "errors": []}
    with db:
        for path in paths:
            try:
                records = read_input(path)
            except (ValueError, OSError) as exc:
                report["errors"].append({"file": str(path), **diagnostic(exc)})
                continue
            for row, record in enumerate(records, 1):
                try:
                    result = store(db, parse_score(record), replace)
                    report[result] += 1
                except ValueError as exc:
                    report["errors"].append({"file": str(path), "row": row, **diagnostic(exc)})
    return report


def find(db: sqlite3.Connection, query: str) -> list[dict]:
    rows = db.execute(
        """SELECT id,title,source FROM scores
      WHERE instr(lower(title || ' ' || source || ' ' || initials || ' ' || id),lower(?))
      ORDER BY rowid""",
        (query,),
    )
    return [{"id": key, "title": title, "source": source} for key, title, source in rows]


def fetch(db: sqlite3.Connection, key: str) -> Score:
    row = db.execute("SELECT score FROM scores WHERE id=?", (key,)).fetchone()
    if not row:
        raise ScoreError("missing", f"未找到曲谱 {key}")
    return Score.model_validate_json(row[0])


def web_song(score: Score, profile: Profile) -> dict:
    if score.key != "C" or score.meter != "4/4" or not 40 <= score.bpm <= 200:
        raise ScoreError("web", "网页仅支持 C 调、4/4、40–200 BPM")
    compile_score(score, profile)
    bars = []
    for event in score.events:
        if event.startTick % score.bar_ticks == 0:
            bars.append("")
        if event.durationTick % PPQ or event.octave or event.accidental or event.tieToNext:
            raise ScoreError("web", "当前网页仅支持整拍自然音、延音和休止", len(bars), event.id)
        bars[-1] += str(event.degree) + "-" * (event.durationTick // PPQ - 1)
    item = {
        "id": score.scoreId,
        "title": score.title,
        "source": score.source or "本地曲谱",
        "tempo": score.bpm,
        "initials": score.initials,
        "category": score.category,
        "level": score.level,
        "focus": score.focus,
        "bars": bars,
    }
    if score.words:
        item["words"] = score.words
    return item


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    tmp.replace(path)


def catalog(db: sqlite3.Connection, path: Path) -> dict:
    profile = simulation()
    songs = []
    skipped = []
    for key, doc in db.execute("SELECT id,score FROM scores ORDER BY rowid"):
        try:
            songs.append(web_song(Score.model_validate_json(doc), profile))
        except ValueError as exc:
            skipped.append({"id": key, **diagnostic(exc)})
    if not songs:
        raise ScoreError("empty", "没有兼容的曲谱，保留上次导出", skipped=skipped)
    write_json(path, songs)
    return {"exported": len(songs), "skipped": skipped, "file": str(path)}
