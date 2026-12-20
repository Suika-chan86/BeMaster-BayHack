import {
  ChartNoAxesCombined,
  ChevronRight,
  ClipboardList,
  Download,
  History,
  ListMusic,
  MonitorPlay,
  Play,
  ScanLine,
  Settings2,
  ShieldCheck,
  Square,
  Timer,
  Wifi,
  X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { clock, fingers, type Song, songs } from "../music";
import type { Practice } from "../usePractice";
import { Devices, Readings, RightDiagnostics } from "./Devices";
import { Assessment, actionName, formatTime, names, Records } from "./Report";
import { RigEditor } from "./Rig";
import {
  canShowFingering,
  driveEndpoint,
  driveName,
  feedbackText,
  fingerIds,
  fourTargetsReady,
  hasSegments,
  hasTargets,
  type Plan,
  type Posture,
  type Profile,
  previewAxes,
  read,
  recordUrl,
  requiresSegments,
  rightLinkageAxes,
  type Scope,
  type Selection,
  scopeNames,
  sixReady,
  type TrainingState,
  useTraining,
} from "./session";

const tabs = [
  ["assess", "训练评估", ChartNoAxesCombined],
  ["devices", "设备标定", Settings2],
  ["drive", "曲谱助力", ListMusic],
  ["history", "训练记录", History],
] as const;
type Tab = (typeof tabs)[number][0];
const rightFirstLesson: Selection = { song: "star", bpm: 40, start: 0, end: 4 };
const status = {
  inspect: "设备自检中",
  calibrate: "读取姿态中",
  monitor: "只读监测",
  record: "采集评估",
  collect: "跟谱采集 · 待标定",
  demo: "模拟试练",
  drive: "台架联动",
  preview: "软件预演 · 不接设备，不评分",
};
type SettingsProps = {
  song: Song;
  value: Selection;
  change: (v: Selection) => void;
};
function Settings({ song, value, change }: SettingsProps) {
  const bars = song.bars.map((_, i) => (i + 1) * 4);
  return (
    <div className="tw-settings">
      <label>
        当前曲谱
        <select
          value={value.song}
          onChange={(e) => {
            const item = songs.find((s) => s.id === e.target.value);
            if (item)
              change({ song: item.id, bpm: item.tempo, start: 0, end: item.bars.length * 4 });
          }}
        >
          {songs.map((s) => (
            <option key={s.id} value={s.id}>
              {s.title}
            </option>
          ))}
        </select>
      </label>
      <label>
        实际 BPM
        <input
          type="number"
          min={20}
          max={400}
          step="any"
          value={value.bpm || ""}
          onChange={(e) => change({ ...value, bpm: Number(e.target.value) })}
        />
      </label>
      <label>
        起始小节
        <select
          value={value.start}
          onChange={(e) => {
            const start = Number(e.target.value);
            change({ ...value, start, end: Math.max(start + 4, value.end) });
          }}
        >
          {bars.map((end) => (
            <option key={end} value={end - 4}>
              {end / 4}
            </option>
          ))}
        </select>
      </label>
      <label>
        结束小节
        <select
          value={value.end}
          onChange={(e) => change({ ...value, end: Number(e.target.value) })}
        >
          {bars
            .filter((n) => n > value.start)
            .map((end) => (
              <option key={end} value={end}>
                {end / 4}
              </option>
            ))}
        </select>
      </label>
      <button
        type="button"
        className="tw-link"
        onClick={() =>
          change(
            value.end - value.start === 4
              ? { ...value, start: 0, end: song.bars.length * 4 }
              : { ...value, end: value.start + 4 },
          )
        }
      >
        {value.end - value.start === 4 ? "全曲" : "只练一小节"}
      </button>
    </div>
  );
}

function PreviewTargets({
  plan,
  ms,
  rightFour,
  profile,
}: {
  plan: Plan;
  ms: number;
  rightFour: boolean;
  profile?: Profile;
}) {
  // Compare sounding notes only. A rest carries the prior pose and never creates an action.
  const current = plan.notes.findLast((n) => n.startMs <= ms);
  const pose = current?.rest
    ? plan.notes.findLast((n) => !n.rest && n.startMs < current.startMs)
    : current;
  const prior = pose && plan.notes.findLast((n) => !n.rest && n.startMs < pose.startMs);
  const axes = rightFour ? rightLinkageAxes : previewAxes;
  const changed = axes.filter(
    ({ maskIndex }) => !current?.rest && prior && prior.mask[maskIndex] !== pose?.mask[maskIndex],
  );
  const message = !pose
    ? "休止 · 等待首音"
    : current?.rest
      ? "休止 · 保持原位"
      : !prior
        ? "建立初始姿态"
        : changed.length
          ? `换指 · ${changed.map((axis) => axis.name).join("、")}`
          : "相同指法 · 保持原位";
  return (
    <section className="tw-preview" aria-label="右手目标动作预演">
      <div className="tw-line">
        <h3>{hasTargets(plan) ? "右手目标步数" : "右手指法 · 未测位置留空"}</h3>
        <span>{message}</span>
      </div>
      <div className="tw-preview-grid" data-four={rightFour}>
        {axes.map((axis) => {
          const state = pose?.mask[axis.maskIndex] === "1" ? "down" : "up";
          const measured =
            profile && driveEndpoint(profile, "R", Number(axis.id.slice(1)) - 1)?.[state];
          const value = pose ? (pose.rightTargets?.[axis.id] ?? measured) : null;
          return (
            <div key={axis.id} data-changed={changed.some((a) => a.id === axis.id)}>
              <small>
                {axis.id} · {axis.name}
              </small>
              <b>{value ?? "—"}</b>
              <span>
                {!pose ? "待首音" : state === "down" ? "放下" : "抬起"}
                {pose && value == null && " · 待标定"}
              </span>
            </div>
          );
        })}
      </div>
      <p>仅显示乐谱目标，不读取或驱动舵机。休止和相同指法延续上一姿态。</p>
    </section>
  );
}

function Preparation({
  sides,
  posture,
  refresh,
}: {
  sides: TrainingState["sides"];
  posture?: Posture;
  refresh?: () => void;
}) {
  const states = { up: "抬起", down: "放下", unknown: "未明确" };
  return (
    <section className="tw-prepare" aria-label="首拍准备">
      <div className="tw-line">
        <h3>首拍准备</h3>
        <small>{refresh ? "最近一次实测 · 非实时" : "倒数实测 · 首拍后隐藏"}</small>
        {refresh && (
          <button className="tw-link" type="button" onClick={refresh}>
            <ScanLine size={15} />
            重新自检
          </button>
        )}
      </div>
      <div className="tw-finger-grid" data-scope={sides.length === 1 ? "right" : "both"}>
        {sides.flatMap(fingerIds).map((id) => {
          const pose = posture?.[id] ?? "unknown";
          return (
            <div key={id} data-pose={pose}>
              <span>{names[id]}</span>
              <strong>{states[pose]}</strong>
            </div>
          );
        })}
      </div>
      <p>
        {!posture
          ? refresh
            ? "请重新自检查看最近指位。"
            : "正在等待连续读数。"
          : "只显示实测指位。请自行准备首拍，保持姿态稳定。"}
      </p>
    </section>
  );
}

function RightOverview({ plan }: { plan: Plan }) {
  const first = plan.notes.find((n) => !n.rest);
  if (!first) return null;
  return (
    <section className="tw-overview" aria-label="右手指法统计">
      {previewAxes.map((axis, i) => {
        const finger = fingerIds("R")[i];
        const count = plan.actions.filter((a) => a.finger === finger).length;
        const held = first.mask[axis.maskIndex] === "1" ? "保持盖孔" : "保持抬起";
        return (
          <span key={axis.id}>
            {axis.name} <strong>{count ? `抬落 ${count} 次` : held}</strong>
          </span>
        );
      })}
    </section>
  );
}

function SegmentStatus({ plan, run }: { plan: Plan; run: TrainingState["run"] }) {
  const queued = hasSegments(plan);
  const feedback = run?.op === "drive" ? run.frame?.feedback : undefined;
  return (
    <section className="tw-bench" aria-label="分段计划与回读">
      <div className="tw-line">
        <strong>位置模式 · 中点 → 端点</strong>
        <span className="tw-badge" data-sim={!queued}>
          {queued ? `已生成 ${plan.segmentCount} 组分段指令` : "分段队列未生成"}
        </span>
      </div>
      {run?.op === "drive" ? (
        <p>{feedback ? feedbackText(feedback) : "等待板端回读确认…"}</p>
      ) : (
        <p>{!queued && "分段计划就绪前不能启动助力。"}软件预演仅展示指法端点。</p>
      )}
      <details className="tw-version">
        <summary>分段用时与回读校正</summary>
        <p>
          每次换指分两段，每段使用该轴实测到位时间，两段间隔 200
          ms。启动前回读起点，小偏差用于修正首个中点。
        </p>
        <p>
          后续由舵机按绝对位置闭环控制，板端检查到位，网页显示各轴每段的回读验收结果。超差停机，运行期间不插入新指令。
        </p>
      </details>
    </section>
  );
}

function Timeline({
  value,
  song,
  session,
  overview,
}: {
  value: Selection;
  song: Song;
  session: TrainingState;
  overview?: Plan;
}) {
  const { run, scope, sides } = session;
  const [, tick] = useState(0);
  const started = run?.origin !== undefined;
  useEffect(() => {
    if (!started) return;
    const timer = window.setInterval(() => tick(performance.now()), 32);
    return () => clearInterval(timer);
  }, [started]);
  const period = 60000 / value.bpm;
  const duration = run?.duration ?? (value.end - value.start) * period;
  const elapsed = run?.origin === undefined ? 0 : performance.now() - run.origin;
  const ms = Math.max(0, Math.min(duration, elapsed));
  const beat = Math.min(value.end - 1, Math.floor(ms / period) + value.start);
  const bar = Math.floor(beat / 4);
  const standby = !run || run.op === "inspect" || run.op === "calibrate";
  const lead = elapsed < 0;
  const message = standby
    ? "准备练习"
    : run.stopping
      ? "停止中"
      : !started
        ? "等待同步"
        : lead
          ? `预备 ${Math.ceil(-elapsed / 1000)} 秒`
          : run.op === "preview"
            ? "目标动作预演"
            : ms >= duration
              ? "整理数据"
              : status[run.op];
  return (
    <>
      <div className="tw-timeline">
        <div className="tw-line">
          <strong>{message}</strong>
          <span>
            {song.title} · {value.bpm} BPM
          </span>
          <time>
            {clock(ms / 1000)} / {clock(duration / 1000)}
          </time>
        </div>
        <div className="tw-measures">
          {[bar, bar + 1]
            .filter((i) => i * 4 < value.end)
            .map((i) => (
              <div key={i}>
                <small>第 {i + 1} 小节</small>
                <div className="tw-beats">
                  {[...(song.bars[i] ?? "")].map((symbol, j) => {
                    const pos = i * 4 + j;
                    return (
                      <strong key={pos} data-current={beat === pos} data-past={beat > pos}>
                        {symbol === "-" ? "–" : symbol}
                      </strong>
                    );
                  })}
                </div>
              </div>
            ))}
        </div>
        <progress aria-label="本次练习进度" value={ms} max={duration} />
        <div className="tw-line">
          <span>{standby ? `每拍 ${Math.round(period)} ms` : `第 ${(beat % 4) + 1} 拍`}</span>
          <span>
            {standby
              ? "按选段练习一次"
              : run.op === "preview"
                ? "软件预演 · 无设备指令"
                : run.op === "drive"
                  ? `已发 ${run.frame?.count ?? 0} 组指令`
                  : `${run.frame?.count ?? 0} 个样本 · ${run.op === "demo" ? "模拟采样" : `${scopeNames[scope]}反馈`}`}
          </span>
        </div>
        {standby && overview && <RightOverview plan={overview} />}
      </div>
      {run?.op === "preview" && (
        <PreviewTargets
          plan={run.plan}
          ms={ms}
          rightFour={session.rightFour}
          profile={session.profile}
        />
      )}
      {run?.op === "record" && lead && !run.stopping && (run.frame?.elapsedMs ?? -1) < 0 && (
        <Preparation sides={sides} posture={run.frame?.posture} />
      )}
    </>
  );
}

function ActionTable({
  plan,
  scope,
  calibrated,
  rightFour,
  sixth,
}: {
  plan: Plan;
  scope: Scope;
  calibrated: boolean;
  rightFour: boolean;
  sixth: boolean;
}) {
  const firstSound = plan.notes.find((note) => !note.rest);
  const events = plan.actions.filter((a) => scope === "both" || a.finger.startsWith("R"));
  const showTargets =
    scope === "right" && calibrated && plan.notes.some((n) => !n.rest && n.rightTargets);
  return (
    <details className="tw-plan">
      <summary>
        <ClipboardList size={17} />
        查看{scopeNames[scope]}动作计划 · {plan.notes.length} 个音符 · {events.length} 次抬落
        <ChevronRight size={16} />
      </summary>
      <p>
        按每个音符的起点对齐动作。相同指法、延音和休止保持原位。首次建立{scopeNames[scope]}
        姿态，后续只更新变化的手指。
        {rightFour ? "右手 5、6 号按独立标定的端点共同完成一个拇指姿态。" : "右手使用 1、2、5 号。"}
        3、4 号始终只读。
        {showTargets && "目标步数仅供预览，不授权或启动助力。"}
      </p>
      <div>
        <table aria-label={`乐谱目标与${scopeNames[scope]}原子动作`}>
          <thead>
            <tr>
              <th>小节</th>
              <th>起点</th>
              <th>时长</th>
              <th>盖孔手指</th>
              {showTargets && (
                <th>
                  右手目标步数 <small>R1 / R2 / R5{rightFour && " / R6"}</small>
                </th>
              )}
              <th>目标动作</th>
            </tr>
          </thead>
          <tbody>
            {plan.notes.map((n) => {
              const actions = events.filter((a) => Math.abs(a.tMs - n.startMs) < 1);
              return (
                <tr key={n.index}>
                  <td>{n.bar}</td>
                  <td>{formatTime(n.startMs)}</td>
                  <td>{formatTime(n.durationMs)}</td>
                  <td>
                    {n.rest
                      ? "休止"
                      : fingers
                          .filter(
                            (_, i) =>
                              n.mask[i] === "1" &&
                              (scope === "both" ||
                                previewAxes.some((axis) => axis.maskIndex === i)),
                          )
                          .join("、") || (scope === "right" ? "右手全开" : "全开")}
                  </td>
                  {showTargets && (
                    <td className="tw-targets">
                      {n.rest || !n.rightTargets
                        ? "—"
                        : [
                            n.rightTargets.R1,
                            n.rightTargets.R2,
                            n.rightTargets.R5,
                            ...(rightFour
                              ? [
                                  sixth && n.rightTargets.R6 != null
                                    ? n.rightTargets.R6
                                    : "R6 待标定",
                                ]
                              : []),
                          ].join(" / ")}
                    </td>
                  )}
                  <td>
                    {actions.map(actionName).join("、") ||
                      (n === firstSound ? "建立初始姿态" : "保持")}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function usePlan(
  value: Selection,
  scope: Scope,
  revision?: Profile,
): { plan?: Plan; error?: string } {
  const [state, set] = useState<{
    plan?: Plan;
    error?: string;
    value: Selection;
    revision?: Profile;
  }>();
  const valid = value.bpm >= 20 && value.bpm <= 400;
  useEffect(() => {
    if (!valid) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      read<Plan>("/api/training/plan", controller.signal, {
        ...value,
        scope,
        ...(scope === "right" && revision?.layout === "BM4R2" ? { layout: "BM4R2" } : {}),
      })
        .then((plan) => {
          if (!controller.signal.aborted) set({ plan, value, revision });
        })
        .catch((ex) => {
          if (!controller.signal.aborted) set({ value, revision, error: ex.message });
        });
    }, 100);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [value, revision, valid, scope]);
  if (!valid) return { error: "实际速度需在 20–400 BPM 之间。" };
  return state?.value === value && state.revision === revision ? state : {};
}

function BenchPositions({
  session,
  refresh,
  disabled,
}: {
  session: TrainingState;
  refresh: () => void;
  disabled: boolean;
}) {
  const check = session.benchCheck;
  const hasAxes = !!check?.axes.length;
  return (
    <section className="tw-bench" aria-label="台架起点核对">
      <div className="tw-line">
        <h3>{hasAxes ? "上次卸力自检 · 步" : "台架起点待核对"}</h3>
        <button type="button" className="tw-link" disabled={disabled} onClick={refresh}>
          <ScanLine size={16} />
          重新自检
        </button>
      </div>
      {check && hasAxes ? (
        <>
          <div className="tw-bench-table">
            <table aria-label="自检读数、练习参考和独立台架起点">
              <thead>
                <tr>
                  <th>通道 · 当前</th>
                  <th>练习抬 → 落</th>
                  <th>台架起点 ± 容差</th>
                </tr>
              </thead>
              <tbody>
                {check.axes.map((axis) => {
                  const side = axis.id.startsWith("R") ? "R" : "L";
                  const name = driveName(side, Number(axis.id.slice(1)) - 1, session.rightFour);
                  const outside =
                    axis.outside == null
                      ? ""
                      : axis.outside > 0
                        ? `超出 ${axis.outside} 步`
                        : "参考内";
                  return (
                    <tr key={axis.id}>
                      <th scope="row">
                        {axis.id} · {axis.position}
                        <small>{name}</small>
                      </th>
                      <td>
                        {axis.up ?? "—"} → {axis.down ?? "—"}
                        <small data-issue={axis.outside != null && axis.outside > 0}>
                          {[
                            axis.span == null ? "" : `跨度 ${axis.span}`,
                            axis.crossesZero ? "跨零" : "",
                            outside,
                          ]
                            .filter(Boolean)
                            .join(" · ") || "未标定"}
                        </small>
                      </td>
                      <td>
                        {axis.home == null ? (
                          "未配置"
                        ) : (
                          <>
                            {axis.home} ± {axis.tolerance ?? "—"}
                            <small data-issue={axis.atHome === false}>
                              偏差 {Math.abs(axis.position - axis.home)} 步
                              {axis.atHome == null ? "" : axis.atHome ? " · 在起点" : " · 未到位"}
                            </small>
                          </>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p>练习端点不能作为机械限位。位置变化后请重新自检，遇阻请断电排查，勿硬扳。</p>
          {check.diagnostics && (
            <RightDiagnostics data={check.diagnostics} fourAxis={session.fourAxis} />
          )}
        </>
      ) : (
        <p>暂无有效起点读数。采集或监测后，启动台架助力前需重新自检。</p>
      )}
    </section>
  );
}

function Lesson({
  value,
  change,
  session,
  calibrate,
  drive,
  blocked,
}: Omit<SettingsProps, "song"> & {
  session: TrainingState;
  calibrate: () => void;
  drive: boolean;
  blocked: boolean;
}) {
  const { run, checked, profile, begin, scope, label, sides, rightFour } = session;
  const [ack, agree] = useState(false);
  const [editing, edit] = useState(false);
  const { plan, error } = usePlan(value, scope, profile);
  const song = songs.find((s) => s.id === value.song) ?? songs[0];
  const live = run && run.op !== "inspect";
  const reason = drive ? plan?.driveReason || profile?.driveReason : profile?.reason;
  const calibrated = drive ? profile?.driveReady && plan?.driveReady : profile?.ready;
  const validTargets = !rightFour || fourTargetsReady(plan, profile);
  const segmented = drive && requiresSegments(rightFour, value.song);
  const enabled =
    plan &&
    checked &&
    calibrated &&
    (!drive || (session.driveChecked && validTargets && (!segmented || hasSegments(plan))));
  const startReason =
    drive && session.benchCheck && !session.benchCheck.startReady
      ? session.benchCheck.reason || "台架起点尚未确认，请重新自检。"
      : "";
  const collectOnly = !drive && checked && profile && !profile.ready;
  const canPreview = drive && scope === "right" && canShowFingering(plan);
  const firstLesson =
    value.song === rightFirstLesson.song &&
    value.bpm === rightFirstLesson.bpm &&
    value.start === rightFirstLesson.start &&
    value.end === rightFirstLesson.end;
  function start() {
    if (!enabled || run || blocked) return;
    if (!drive) {
      begin({ ...value, op: "record" });
      return;
    }
    if (
      ack &&
      window.confirm(
        `确认仅在无人佩戴的固定台架上启动${label}${rightFour ? "四轴" : ""}助力？第 ${value.start / 4 + 1}–${value.end / 4} 小节，${value.bpm} BPM。${rightFour ? "R5、R6 将共同完成拇指姿态，未核实实物对应关系时请取消。" : ""}预备期间就可能运动，请留出安全空间。`,
      )
    ) {
      agree(false);
      if (rightFour) {
        begin({ ...value, op: "drive", layout: "BM4R2", confirm: "unworn-right-four-TPF" }, plan);
      } else
        begin(
          {
            ...value,
            op: "drive",
            confirm: scope === "right" ? "unworn-right-TPF" : "unworn-TPF",
          },
          plan,
        );
    }
  }
  if (editing && drive && profile?.ready && !run) {
    return <RigEditor session={session} profile={profile} close={() => edit(false)} />;
  }
  return (
    <>
      {!live && (
        <Settings
          value={value}
          song={song}
          change={(v) => {
            session.clear();
            agree(false);
            change(v);
          }}
        />
      )}
      {!live && scope === "right" && !drive && song.id === rightFirstLesson.song && (
        <div className="tw-first">
          <button
            type="button"
            className="tw-btn"
            disabled={!!run}
            aria-pressed={firstLesson}
            onClick={() => {
              session.clear();
              change(rightFirstLesson);
            }}
          >
            <Timer size={16} />6 秒换指练习
          </button>
          <p>
            {firstLesson
              ? "右手自检通过后，点开始采集评分。预备结束后计时 6 秒，自动保存，无需按停止。"
              : "《小星星》第一小节 · 40 BPM"}
          </p>
        </div>
      )}
      {error && (
        <div className="tw-info" role="alert">
          {error}
        </div>
      )}
      {plan && (
        <Timeline
          value={value}
          song={song}
          session={session}
          overview={drive && scope === "right" ? plan : undefined}
        />
      )}
      {!error && !plan && <p role="status">正在计算每个音符的换指时刻…</p>}
      {segmented && plan && <SegmentStatus plan={plan} run={run} />}
      {run?.op === "preview" || run?.op === "record" ? null : live ? (
        <>
          <div className="tw-line">
            <h3>
              {label}
              {run.op === "demo" ? "模拟位置" : "实测位置"}
            </h3>
            <span className="tw-caption">
              {run.op === "demo"
                ? "使用模拟数据 · 不计入记录"
                : drive
                  ? "台架助力 · 无人佩戴"
                  : "只读采集 · 无舵机驱动"}
            </span>
          </div>
          <Readings
            sides={sides}
            fourAxis={
              (run.op === "drive" && rightFour) ||
              (run.op === "collect" && scope === "both" && session.fourAxis)
            }
            positions={run.frame?.positions}
            profile={run.op === "demo" ? undefined : profile}
          />
        </>
      ) : (
        <>
          <div className="tw-line tw-actions">
            <div className="tw-buttons">
              {!checked ? (
                <button
                  type="button"
                  className="tw-btn tw-solid"
                  onClick={() => begin({ op: "inspect" })}
                  disabled={blocked || !!run}
                >
                  <ScanLine size={18} />
                  {label}自检
                </button>
              ) : !profile?.ready ? (
                <button
                  type="button"
                  className="tw-btn tw-solid"
                  onClick={calibrate}
                  disabled={blocked || !!run}
                >
                  去标定手指
                  <ChevronRight size={16} />
                </button>
              ) : (
                <button
                  type="button"
                  className="tw-btn tw-solid"
                  disabled={!enabled || blocked || !!run || (drive && !ack)}
                  onClick={start}
                >
                  <Play size={16} />
                  {drive ? "启动台架助力" : "开始采集评分"}
                </button>
              )}
              {drive && scope === "right" && (
                <button
                  type="button"
                  className="tw-btn"
                  disabled={!canPreview || !!run || blocked}
                  onClick={() => {
                    if (!canPreview || !plan || run || blocked) return;
                    agree(false);
                    session.preview(plan);
                  }}
                >
                  <MonitorPlay size={17} />
                  预演目标动作
                </button>
              )}
              {collectOnly && (
                <button
                  type="button"
                  className="tw-btn"
                  disabled={!plan || !!run || blocked}
                  onClick={() => begin({ ...value, op: "collect" })}
                >
                  只采集，稍后评分
                </button>
              )}
              {!drive && (
                <button
                  type="button"
                  className="tw-btn"
                  disabled={!plan || !!run || blocked}
                  onClick={() => begin({ ...value, op: "demo" })}
                >
                  模拟试练
                </button>
              )}
            </div>
            <span className="tw-caption">
              {drive
                ? scope === "right"
                  ? "软件预演不接设备，不评分"
                  : "按指位驱动 · 不测指尖力"
                : "50 Hz 只读采集 · 无参考音和指法提示"}
            </span>
          </div>
          {!drive && !run && !blocked && checked && profile?.ready && (
            <Preparation
              sides={sides}
              posture={session.posture}
              refresh={() => begin({ op: "inspect" })}
            />
          )}
          {drive && checked && !run && (
            <BenchPositions
              session={session}
              disabled={blocked}
              refresh={() => {
                agree(false);
                begin({ op: "inspect" });
              }}
            />
          )}
          {drive && enabled && (
            <label className="tw-ack">
              <input type="checkbox" checked={ack} onChange={(e) => agree(e.target.checked)} />
              已确认无人佩戴、{label}已固定在 TPF 台架上，核对了起点、行程及独立急停。
              {rightFour && "已在实物上逐一核实 R5 和 R6 的独立抬落端点对应同一拇指姿态。"}
            </label>
          )}
          <div className="tw-info" data-safety={drive}>
            <ShieldCheck size={18} />
            <div>
              {drive
                ? "实机助力仅限无人台架，不测指尖力。预备时就可能运动，出现异常请立即切断动力。"
                : "原型须先通过台架验证。确认机构可安全脱离、卸力后能轻松回驱才可独立复练。只读采集不驱动舵机，严禁佩戴上力。"}
              {drive && scope === "right" && !checked && (
                <p>
                  {rightFour
                    ? "四轴预演只使用本机标定。实机助力前须点「右手自检」，核对固件和台架起点。"
                    : "请先点「右手自检」识别台架。识别到 BM4R2 或 BM6R 后可查看四轴目标和参数。"}
                </p>
              )}
              {drive && rightFour && (
                <p>R5、R6 需要各自标定，按同一个拇指姿态驱动。未核实实物对应关系时禁止启用。</p>
              )}
              {drive && rightFour && profile && !profile.ready && (
                <p>
                  已记录的抬起位（步）　
                  {rightLinkageAxes
                    .map(
                      ({ id, index }) => `${id} ${driveEndpoint(profile, "R", index)?.up ?? "—"}`,
                    )
                    .join("　")}
                  。未实测的位置留空，仍可预演指法。
                </p>
              )}
              {drive && rightFour && profile?.ready && !sixReady(profile) && (
                <p>
                  R6 待标定。请在「设备标定」补全 6 号抬落位置。
                  {canPreview && "仍可预演 R1、R2、R5 的目标动作。"}
                </p>
              )}
              {drive && rightFour && !!plan && calibrated && !validTargets && sixReady(profile) && (
                <p>四轴目标与已测端点不一致，请重新自检核对曲谱计划。</p>
              )}
              {collectOnly && (
                <p>未标定也可跟谱采集。请保持手型及装配不变，完成标定后在训练记录中补评。</p>
              )}
              {!drive && (
                <p>没有设备也可模拟试练，按当前选段生成示例报告，不会计入真实训练记录。</p>
              )}
              {!!reason && !calibrated && <p>{reason}</p>}
              {startReason && startReason !== reason && <p>{startReason}</p>}
            </div>
          </div>
          {drive && profile?.ready && (!session.fourAxis || rightFour) && (
            <button
              type="button"
              className="tw-rig-open"
              aria-expanded="false"
              disabled={blocked || !!run}
              onClick={() => {
                session.invalidate();
                agree(false);
                edit(true);
              }}
            >
              <Settings2 size={17} />
              {rightFour && "四轴"}台架参数 · 高级
              <ChevronRight size={16} />
            </button>
          )}
          {plan && (
            <ActionTable
              plan={plan}
              scope={scope}
              calibrated={!!profile?.ready}
              rightFour={rightFour}
              sixth={sixReady(profile)}
            />
          )}
        </>
      )}
    </>
  );
}

type TrainingProps = {
  p: Practice;
  close: () => void;
  initialTab: Tab;
  rightFirst?: boolean;
  initialSong?: Song;
  initialLayout?: Profile["layout"];
};

export function Training(props: TrainingProps) {
  const [scope, changeScope] = useState<Scope>("right");
  const [tab, choose] = useState<Tab>(props.initialTab);
  // Remount the whole device session. A new scope must pass its own inspection and confirmation.
  return (
    <TrainingSession
      key={scope}
      {...props}
      scope={scope}
      changeScope={changeScope}
      tab={tab}
      choose={choose}
    />
  );
}

function TrainingSession({
  p,
  close,
  rightFirst,
  initialSong,
  initialLayout,
  scope,
  changeScope,
  tab,
  choose,
}: TrainingProps & {
  scope: Scope;
  changeScope: (scope: Scope) => void;
  tab: Tab;
  choose: (tab: Tab) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const session = useTraining(scope, initialLayout);
  const { run, stop, report, notice } = session;
  const firmwareNote =
    !run && !report && tab !== "history"
      ? session.firmware
          .map(({ side, version, required, compatible, fourAxis }) => {
            const board = `${side === "R" ? "右手" : "左手"} ${version || "固件版本未知"}`;
            if (side === "R" && session.controllerLocked)
              return `${board} 保护锁定。${compatible ? "当前固件兼容，无需刷写。" : ""}请先断电检查机构，排除故障后再上电自检。`;
            if (scope === "both" && side === "L" && version === "BM4" && !compatible)
              return session.fourAxis
                ? "左手 BM4 支持同步采集。"
                : "左手 BM4 支持双手同步采集，双手台架助力已锁定。";
            if (scope === "both" && fourAxis)
              return `${board} 可同步采集和标定，6 号只读。网页双手助力已锁定。`;
            if (fourAxis)
              return compatible
                ? `${board} 兼容常规四轴台架。`
                : `${board} 仅支持只读联调，请核对台架配置并重新自检。`;
            if (compatible) return `${board} 固件兼容。`;
            const requirement = required ? `台架驱动需要 ${required}` : "台架驱动已锁定";
            return `${board} 仅支持采集，${requirement}。`;
          })
          .join(" ")
      : "";
  const warnFirmware = !!firmwareNote && (!session.firmwareReady || session.controllerLocked);
  const busy = !!run || !!session.evaluating || session.saving;
  const [selection, select] = useState<Selection>(() =>
    initialSong
      ? { song: initialSong.id, bpm: initialSong.tempo, start: 0, end: initialSong.bars.length * 4 }
      : rightFirst && scope === "right"
        ? rightFirstLesson
        : {
            song: p.song.id,
            bpm: p.tempo,
            start: p.loop?.from ?? 0,
            end: p.loop?.to ?? p.length,
          },
  );
  const blocked = p.hand.phase !== "idle" && p.hand.phase !== "ready";
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  useEffect(() => {
    if (tab || report || run?.op) scroll.current?.scrollTo(0, 0);
  }, [tab, report, run?.op]);
  function switchTab(next: Tab) {
    if (run || session.evaluating || session.saving) return;
    session.clear();
    session.setReport(undefined);
    choose(next);
    if (next === "history") session.reload();
  }
  function exit() {
    if (run) stop();
    else if (!session.evaluating && !session.saving) close();
  }
  return (
    <dialog
      ref={dialog}
      className="wifi-lab"
      onCancel={(e) => {
        e.preventDefault();
        exit();
      }}
      aria-labelledby="training-title"
    >
      <header>
        <div className="tw-line tw-heading">
          <h2 id="training-title">
            <Wifi size={22} />
            {session.label}
            {initialSong && tab === "assess"
              ? "自主练习"
              : initialSong && tab === "drive"
                ? "舵机驱动练习"
                : " Wi-Fi 训练"}
          </h2>
          {!run && (
            <fieldset className="tw-choice tw-scope" aria-label="选择训练设备">
              {(["right", "both"] as const).map((mode) => (
                <button
                  type="button"
                  key={mode}
                  disabled={busy}
                  aria-pressed={scope === mode}
                  onClick={() => {
                    if (!busy) changeScope(mode);
                  }}
                >
                  {mode === "right" ? "仅右手" : "双手"}
                </button>
              ))}
            </fieldset>
          )}
          {run ? (
            <button type="button" className="tw-btn tw-stop" onClick={stop} disabled={run.stopping}>
              <Square size={14} fill="currentColor" />
              {run.stopping
                ? "停止中…"
                : run.op === "preview"
                  ? "停止预演"
                  : run.op === "drive"
                    ? "停止并卸力"
                    : "停止"}
            </button>
          ) : (
            <div className="tw-buttons">
              <span
                className="tw-badge"
                data-checked={session.checked}
                data-locked={session.controllerLocked}
              >
                {session.controllerLocked
                  ? "驱动已锁定"
                  : session.checked
                    ? session.firmwareReady
                      ? "已自检"
                      : "自检 · 只读"
                    : "设备待检查"}
              </span>
              <button
                type="button"
                className="icon"
                aria-label={`关闭${session.label}训练`}
                onClick={exit}
                disabled={!!session.evaluating || session.saving}
              >
                <X />
              </button>
            </div>
          )}
        </div>
        {!run && (
          <div className="tw-tabs">
            {tabs.map(([id, label, Icon]) => (
              <button
                key={id}
                type="button"
                disabled={!!session.evaluating || session.saving}
                aria-pressed={tab === id}
                onClick={() => switchTab(id)}
              >
                <Icon size={17} />
                {label}
              </button>
            ))}
          </div>
        )}
        {run && (
          <div className="tw-running" role="status">
            {run.stopping
              ? "已请求停止，等待确认"
              : run.op === "record"
                ? "采集完成后自动保存。提前停止或离开页面将中止评分。"
                : `${status[run.op]} · Esc 可停止`}
          </div>
        )}
      </header>
      <div className="tw-scroll" ref={scroll}>
        {blocked && (
          <div className="tw-info" role="alert">
            右手 USB 会话尚未结束或存在故障。请先回到设备状态确认已卸力。
          </div>
        )}
        {(notice || firmwareNote) && (
          <div
            className={warnFirmware ? "tw-notice tw-info" : "tw-notice"}
            data-safety={warnFirmware}
            role={notice?.error || session.controllerLocked ? "alert" : "status"}
          >
            {[notice?.text, firmwareNote].filter(Boolean).join(" ")}
          </div>
        )}
        {!run && !report && session.rawId && (tab === "devices" || tab === "assess") && (
          <a
            className="tw-link"
            href={recordUrl(session.rawId)}
            download={`BeMaster-${scope}-raw-${session.rawId}.json`}
          >
            <Download size={15} />
            下载最近一次未评分的原始数据
          </a>
        )}
        {report ? (
          <Assessment
            report={report}
            session={session}
            back={() => switchTab(tab)}
            calibrate={() => switchTab("devices")}
          />
        ) : tab === "history" ? (
          <Records session={session} />
        ) : tab === "devices" ? (
          <Devices session={session} blocked={blocked} />
        ) : (
          <Lesson
            key={tab}
            value={selection}
            change={select}
            session={session}
            drive={tab === "drive"}
            calibrate={() => switchTab("devices")}
            blocked={blocked}
          />
        )}
      </div>
    </dialog>
  );
}
