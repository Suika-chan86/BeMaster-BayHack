"""Pure simulator. This module never opens a device."""

from fractions import Fraction
from pathlib import Path

from .models import PPQ, Action, Frame, Options, Plan, Profile, Score, ScoreError
from .notation import midi, validate


def simulation() -> Profile:
    return Profile.model_validate_json(Path(__file__).with_name("simulation.json").read_bytes())


def compile_score(score: Score, profile: Profile, options: Options | None = None) -> Plan:
    validate(score)
    options = options or Options()
    last = score.events[-1]
    bars = (last.startTick + last.durationTick) // score.bar_ticks
    end = options.toBar or bars
    if not options.fromBar <= end <= bars:
        raise ScoreError("range", f"选段超出曲谱范围 1–{bars}")
    origin = (options.fromBar - 1) * score.bar_ticks
    scale = Fraction(60000, PPQ * score.bpm) / Fraction(str(options.speed))

    def ms(tick):
        return round((tick - origin) * scale)

    frames = []
    held = profile.initialHoles
    travel = profile.moveMs.model_dump()
    preroll = 0
    limit = Fraction(4)
    conflict = None
    for index, event in enumerate(score.events):
        if event.startTick >= end * score.bar_ticks:
            break
        bar = 1 + event.startTick // score.bar_ticks
        pitch = midi(score, event)
        if pitch is not None:
            target = profile.pitches.get(str(pitch))
            if target is None:
                raise ScoreError(
                    "fingering", f"未配置 MIDI {pitch} 的完整指法", bar, event.id, midi=pitch
                )
        else:
            target = held
        if event.startTick < origin:
            held = target
            continue
        at = ms(event.startTick)
        duration = ms(event.startTick + event.durationTick) - at
        if duration <= 0:
            raise ScoreError("resolution", "毫秒精度不足，请降速", bar, event.id)
        actions = []
        for finger, bit in target.model_dump().items():
            if frames and getattr(held, finger) == bit:
                continue
            start = at - travel[finger]
            if frames:
                ticks = event.startTick - frames[-1].startTick
                limit = min(limit, Fraction(ticks * 60000, PPQ * score.bpm * travel[finger]))
                if start < frames[-1].targetMs and conflict is None:
                    conflict = ScoreError(
                        "speed", f"{finger} 换指时间不足，请降低速度", bar, event.id, finger=finger
                    )
            preroll = max(preroll, -start)
            actions.append(Action(finger=finger, command="lower" if bit else "lift", startMs=start))
        frames.append(
            Frame(
                **event.model_dump(),
                sourceIndex=index,
                bar=bar,
                midi=pitch,
                attack=pitch is not None and (not frames or not frames[-1].tieToNext),
                targetMs=at,
                durationMs=duration,
                holes=target,
                actions=actions,
            )
        )
        held = target
    if conflict:
        # Keep the first conflict location but suggest a speed valid for the entire segment.
        conflict.info.update(maxSpeed=int(limit * 1000) / 1000, maxBpm=int(limit * score.bpm))
        raise conflict
    return Plan(
        schema="bemaster.plan.v1",
        scoreId=score.scoreId,
        title=score.title,
        instrument=profile.instrument,
        fingeringVersion=profile.fingeringVersion,
        calibrationVersion=profile.calibrationVersion,
        key=score.key,
        meter=score.meter,
        bpm=score.bpm,
        speed=options.speed,
        fromBar=options.fromBar,
        toBar=end,
        preRollMs=preroll,
        durationMs=ms(end * score.bar_ticks),
        events=frames,
        diagnostics=["仅供模拟练习，未验证实物封孔与动作耗时"],
    )
