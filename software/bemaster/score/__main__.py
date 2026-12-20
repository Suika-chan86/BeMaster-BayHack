"""python -m bemaster.score --help"""

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from .compiler import compile_score, simulation
from .library import catalog, connect, diagnostic, fetch, find, ingest, write_json
from .models import Options, Plan, Profile, Score, ScoreError
from .notation import parse_score, read_input


def arguments(argv):
    parser = argparse.ArgumentParser(description="BeMaster 本地简谱生产与模拟计划")
    parser.add_argument("--db", type=Path, default=Path("data/bemaster.sqlite3"))
    tasks = parser.add_subparsers(dest="task", required=True)
    batch = tasks.add_parser("import", help="批量导入 JSON 或 TXT")
    batch.add_argument("files", nargs="+", type=Path)
    batch.add_argument("--replace", action="store_true")
    query = tasks.add_parser("list", help="按 ID、标题、来源或首字母查询")
    query.add_argument("query", nargs="?", default="")
    web = tasks.add_parser("catalog", help="导出当前网页可用的曲目")
    web.add_argument("-o", "--output", type=Path, default=Path("web/catalog.json"))
    schemas = tasks.add_parser("schemas", help="导出 JSON Schema")
    schemas.add_argument("directory", type=Path)
    for task, help_text in [("normalize", "导出标准简谱"), ("compile", "生成模拟练习计划")]:
        sub = tasks.add_parser(task, help=help_text)
        source = sub.add_mutually_exclusive_group(required=True)
        source.add_argument("--id", help="数据库中的曲目 ID")
        source.add_argument("--file", type=Path, help="单曲 JSON 或 TXT")
        sub.add_argument("-o", "--output", type=Path)
        if task == "compile":
            sub.add_argument("--speed", type=float, default=1)
            sub.add_argument("--from-bar", type=int, default=1)
            sub.add_argument("--to-bar", type=int)
            sub.add_argument("--profile", type=Path, help="指法和动作时间 JSON")
    return parser.parse_args(argv)


def run(args):
    if args.task == "schemas":
        for kind in (Score, Profile, Plan):
            write_json(
                args.directory / (kind.__name__.lower() + ".schema.json"), kind.model_json_schema()
            )
        return {"directory": str(args.directory)}
    if args.task in ("import", "list", "catalog"):
        with closing(connect(args.db)) as db:
            if args.task == "import":
                return ingest(db, args.files, args.replace)
            if args.task == "catalog":
                return catalog(db, args.output)
            return {"results": find(db, args.query)}
    if args.file:
        records = read_input(args.file)
        if len(records) != 1:
            raise ScoreError("batch", "请先批量导入，再通过 --id 选曲")
        score = parse_score(records[0])
    else:
        with closing(connect(args.db)) as db:
            score = fetch(db, args.id)
    output = score
    if args.task == "compile":
        profile = (
            Profile.model_validate_json(args.profile.read_bytes()) if args.profile else simulation()
        )
        options = Options(speed=args.speed, fromBar=args.from_bar, toBar=args.to_bar)
        output = compile_score(score, profile, options)
    data = output.model_dump(by_alias=True)
    if not args.output:
        return data
    write_json(args.output, data)
    return {"file": str(args.output), "scoreId": score.scoreId, "events": len(output.events)}


def main(argv=None):
    try:
        result = run(arguments(argv))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result.get("errors") else 0
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(json.dumps(diagnostic(exc), ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
