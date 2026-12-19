"""Export the entire practice library without opening a serial port."""

import argparse
import csv
import json
from pathlib import Path

from bemaster.score.models import PPQ, Plan

from .actions import Calibration, changes
from .catalog import catalog, compile_entry, masks
from .timeline import Playback, schedule


def export_plan(plan: Plan, hand: Calibration | None = None) -> dict:
    previous = None
    frames = []
    for frame in plan.events:
        frames.append(
            {
                "bar": frame.bar,
                "beat": 1 + frame.startTick // PPQ % 4,
                "atMs": frame.targetMs,
                "durationMs": frame.durationMs,
                "degree": frame.degree,
                "pose": changes(frame.holes),
                "send": changes(frame.holes, previous),
            }
        )
        previous = frame.holes
    result = {
        "id": plan.scoreId,
        "title": plan.title,
        "bpm": plan.bpm,
        "durationMs": plan.durationMs,
        "fingering": plan.fingeringVersion,
        "calibration": hand.version if hand else None,
        "frames": frames,
    }
    if hand:
        play = Playback(
            op="prepare",
            confirm="unworn-TPF",
            song=plan.scoreId,
            calibration=hand.version,
            fingering=plan.fingeringVersion,
            shapes=masks(plan),
            start=0,
            repeat=None,
            bpm=plan.bpm,
        )
        result["batches"] = [
            {"sendMs": round(start * 1000), "dueMs": round(due * 1000), "positions": batch.targets}
            for start, due, batch in schedule(hand, play)
        ]
    return result


def write(directory: Path, hand: Calibration | None = None):
    plans = [export_plan(compile_entry(item), hand) for item in catalog()]
    directory.mkdir(parents=True, exist_ok=True)
    data = {"schema": "bemaster.right.v1", "mode": "offline", "plans": plans}
    (directory / "plans.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    with (directory / "actions.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "曲目",
                "BPM",
                "小节",
                "拍",
                "到位毫秒",
                "时长毫秒",
                "音级",
                "1 食指",
                "2 中指",
                "3 无名指",
                "4 小指",
                "5 拇上",
                "6 拇下",
                "下发 ID",
            ]
        )
        for plan in plans:
            for frame in plan["frames"]:
                pose = frame["pose"]
                writer.writerow(
                    [
                        plan["title"],
                        plan["bpm"],
                        frame["bar"],
                        frame["beat"],
                        frame["atMs"],
                        frame["durationMs"],
                        frame["degree"] or "休",
                        *[("抬起" if pose[i] == "up" else "盖孔") for i in (1, 2)],
                        "托持",
                        "托持",
                        "补偿" if pose[5] == "up" else "定位",
                        "抬起" if pose[6] == "up" else "盖孔",
                        " ".join(map(str, sorted(frame["send"]))) or "保持",
                    ]
                )
    return len(plans), sum(len(plan["frames"]) for plan in plans)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="离线导出全库右手动作，不访问串口")
    parser.add_argument("--output", type=Path, default=Path("build/right-hand"))
    parser.add_argument("--calibration", type=Path, help="附加已验证的绝对编码器目标和发包时刻")
    args = parser.parse_args()
    try:
        hand = (
            Calibration.model_validate_json(args.calibration.read_bytes())
            if args.calibration
            else None
        )
        total, frames = write(args.output, hand)
        print(f"{total} 首 · {frames} 个事件 · {args.output} · 未连接设备")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
