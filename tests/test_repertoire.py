import json
from contextlib import closing
from pathlib import Path

from bemaster.score.library import catalog, connect, ingest

ROOT = Path(__file__).resolve().parents[1]


def test_web_catalog_matches_shared_sources(tmp_path):
    output = tmp_path / "catalog.json"
    inputs = [ROOT / "scores/repertoire.json"]
    with closing(connect(tmp_path / "test.sqlite3")) as db:
        report = ingest(db, inputs)
        assert not report["errors"] and report["added"] > 0
        assert ingest(db, inputs)["unchanged"] == report["added"]
        result = catalog(db, output)
        assert result["exported"] == report["added"] and not result["skipped"]
    assert json.loads(output.read_text(encoding="utf-8")) == json.loads(
        (ROOT / "web/catalog.json").read_text(encoding="utf-8")
    )
