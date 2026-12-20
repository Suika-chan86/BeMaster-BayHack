import json
from contextlib import closing

import pytest

from bemaster.score.__main__ import main
from bemaster.score.library import catalog, connect, fetch, find, ingest, write_json
from bemaster.score.models import ScoreError


@pytest.fixture
def db(tmp_path):
    with closing(connect(tmp_path / "music.sqlite3")) as db:
        yield db


def test_partial_import_is_idempotent_and_conflicts_need_opt_in(db, tmp_path):
    file = tmp_path / "data.json"
    a = {
        "scoreId": "song",
        "title": "测试曲",
        "initials": "csq",
        "source": "BeMaster",
        "notation": "1234",
    }
    write_json(file, [a, {"title": "bad"}, a, {**a, "title": "改名"}])
    result = ingest(db, [file])
    assert result["added"] == 1 and result["unchanged"] == 1
    assert [(i["row"], i["code"]) for i in result["errors"]] == [(2, "schema"), (4, "conflict")]
    assert find(db, "测试") == find(db, "CSQ") == find(db, "bemaster")
    assert fetch(db, "song").title == "测试曲"
    assert ingest(db, [file], replace=True)["updated"] == 1
    assert fetch(db, "song").title == "改名"


def test_catalog_excludes_unsupported_and_preserves_previous_export(db, tmp_path):
    src = tmp_path / "batch.json"
    dst = tmp_path / "catalog.json"
    write_json(
        src,
        [
            {"scoreId": "short", "title": "半拍", "notation": "1/ 2/ 345"},
            {"scoreId": "high", "title": "高音", "notation": "1' 2 3 4"},
        ],
    )
    write_json(dst, ["prior"])
    assert ingest(db, [src])["added"] == 2
    with pytest.raises(ScoreError):
        catalog(db, dst)
    assert json.loads(dst.read_text()) == ["prior"]
    text = tmp_path / "长音.txt"
    text.write_text("1 2 3 4 | 5 - 0 0", encoding="utf-8")
    assert ingest(db, [text])["added"] == 1
    report = catalog(db, dst)
    assert [s["code"] for s in report["skipped"]] == ["web", "fingering"]
    assert json.loads(dst.read_text(encoding="utf-8"))[0]["bars"] == ["1234", "5-00"]


def test_cli_normalize_import_compile_and_schema(tmp_path):
    text = tmp_path / "test.txt"
    text.write_text("1234 | 567-", encoding="utf-8")
    doc = tmp_path / "score.json"
    out = tmp_path / "plan.json"
    args = ["--db", str(tmp_path / "db.sqlite3")]
    assert main([*args, "normalize", "--file", str(text), "-o", str(doc)]) == 0
    assert main([*args, "import", str(doc)]) == 0
    assert main([*args, "compile", "--id", "test", "--from-bar", "2", "-o", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["events"][0]["midi"] == 67
    assert main([*args, "compile", "--id", "unknown"]) == 1
    assert main(["schemas", str(tmp_path)]) == 0
    assert len(list(tmp_path.glob("*.schema.json"))) == 3
