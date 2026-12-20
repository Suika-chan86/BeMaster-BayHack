import { Activity, BookOpen, Check, ScanLine } from "lucide-react";
import { useState } from "react";
import { actionName, fingers, labels } from "./Report";
import {
  type Action,
  axisNames,
  type Finger,
  groups,
  type Motion,
  type Pose,
  type Positions,
  type Profile,
  previewAxes,
  rightLinkageAxes,
  type ServoDiagnostics,
  type Side,
  type TrainingState,
} from "./session";

const digits = ["I", "M", "T"] as const;
const poses = ["up", "down"] as const;
const poseName = { up: "抬起位", down: "放下位" };
// Encoder progress only. Drive limits and target positions remain absolute.
const encoderDelta = (start: number, end: number) => ((end - start + 6144) % 4096) - 2048;
type Target = { side: Side; finger: Finger | "all" };
function targetName({ side, finger }: Target) {
  return labels[side] + (finger === "all" ? "三指" : fingers[finger]);
}

function missing(profile: Profile | undefined, { side, finger }: Target) {
  return poses.filter((pose) =>
    groups[side][finger].some((i) => profile?.[side]?.[i]?.[pose] == null),
  );
}
export function RightDiagnostics({
  data,
  fourAxis,
}: {
  data: ServoDiagnostics;
  fourAxis: boolean;
}) {
  const rows = (fourAxis ? rightLinkageAxes : previewAxes).flatMap(({ id, name }) => {
    const axis = data.axes.find((item) => item.id === id);
    return axis ? [{ ...axis, name }] : [];
  });
  return (
    <details className="tw-version">
      <summary>右手舵机自检详情{data.locked && " · 台架驱动已锁定"}</summary>
      <div className="tw-bench">
        <p>上次卸力自检的只读数据。输出参数以千分比（‰）显示，输出上限不代表指尖实际受力。</p>
        {rows.length ? (
          <div className="tw-bench-table">
            <table aria-label="右手舵机电压、温度及输出配置">
              <thead>
                <tr>
                  <th>
                    通道<small>保护配置</small>
                  </th>
                  <th>
                    电压<small>温度</small>
                  </th>
                  <th>
                    最小启动输出<small>当前输出上限</small>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((axis) => (
                  <tr key={axis.id}>
                    <th scope="row">
                      {axis.id} · {axis.name}
                      <small data-issue={!axis.protection}>
                        {axis.protection ? "通过" : "未通过"}
                      </small>
                    </th>
                    <td>
                      {axis.volts} V<small>{axis.temperature} °C</small>
                    </td>
                    <td>
                      {axis.minimumOutput}‰<small>{axis.currentLimit}‰</small>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p>本次未返回右手舵机详情。</p>
        )}
      </div>
    </details>
  );
}

function encoderReading(value?: number | null) {
  return value != null && Number.isInteger(value) && value >= 0 && value < 4096 ? value : null;
}

function RightLinkage({ session }: { session: TrainingState }) {
  const live = session.run?.op === "monitor";
  return (
    <section className="tw-linkage" aria-label="右手四轴只读联调">
      <div className="tw-line">
        <h3>右手四轴联调 · 只读</h3>
        <small>{live ? "实时位置 · 步" : "最近一次读数 · 步"}</small>
      </div>
      <div className="tw-preview-grid">
        {rightLinkageAxes.map(({ id, index, name }) => {
          const current = encoderReading(session.positions?.R[index]);
          const previous = encoderReading(session.run?.previousRight?.[index]);
          const delta =
            current != null && previous != null ? encoderDelta(previous, current) : null;
          return (
            <div key={id}>
              <small>
                {id} · {name}
              </small>
              <b>{current ?? "—"}</b>
              {live && (
                <span>
                  {delta == null || Math.abs(delta) === 2048
                    ? "步差 —"
                    : delta === 0
                      ? "无变化"
                      : `步差 ${delta > 0 ? "+" : ""}${delta}`}
                </span>
              )}
            </div>
          );
        })}
      </div>
      <p>
        拇指关节 5 和关节 6 相互独立。
        {live
          ? "步差按相邻读数的最短距离计算，正负仅表示读数增减。"
          : "点「实时监测」查看相邻读数的步差。"}
        {session.scope === "both"
          ? "双手模式同步读取右手 6 号实际位置，不参与评分或双手助力。"
          : "关节 6 单独标定，不参与三指评分。四轴台架助力时，5、6 号各用实测端点，共同完成同一拇指姿态。"}
      </p>
      {session.rightDiagnostics && <RightDiagnostics data={session.rightDiagnostics} fourAxis />}
    </section>
  );
}

function RightSixReference({ session, disabled }: { session: TrainingState; disabled: boolean }) {
  const saved = session.profile?.rightSix;
  const missing = poses.filter((pose) => saved?.[pose] == null);
  function capture(pose: Pose) {
    const old = saved?.[pose];
    if (
      old != null &&
      !window.confirm(
        `覆盖右手 6 号独立${poseName[pose]}（原读数 ${old} 步）？三指练习标定保持不变，四轴台架参数需重新复核。`,
      )
    )
      return;
    session.begin({ op: "calibrate", side: "R", finger: "T6", pose });
  }
  return (
    <section className="tw-calibration" aria-label="右手 6 号独立联调参考">
      <div className="tw-line">
        <h3>拇指关节 6 · 独立标定</h3>
        <span className="tw-caption" aria-live="polite">
          {missing.length ? `缺${missing.map((p) => poseName[p]).join("、")}` : "两个参考位已记录"}
        </span>
      </div>
      <p>
        上次抬起 {saved?.up ?? "—"} 步 · 放下 {saved?.down ?? "—"}{" "}
        步。仅在无人台架上卸力静止后记录，遇阻勿硬扳。请核对实物，确保 5、6
        号的抬起位同为拇指抬起，放下位同为拇指放下。
      </p>
      <div className="tw-buttons">
        {poses.map((pose) => (
          <button
            type="button"
            key={pose}
            className={missing[0] === pose ? "tw-btn tw-solid" : "tw-btn"}
            disabled={disabled}
            onClick={() => capture(pose)}
          >
            6 号 · 记录{poseName[pose]}
          </button>
        ))}
      </div>
    </section>
  );
}

export function Readings({
  sides,
  positions,
  profile,
  selected,
  fourAxis = false,
}: {
  sides: readonly Side[];
  positions?: Positions;
  profile?: Profile;
  selected?: Target;
  fourAxis?: boolean;
}) {
  return (
    <div className="tw-readings">
      {sides.map((side) => (
        <div key={side}>
          <table
            aria-label={`${labels[side]}${fourAxis && side === "R" ? 6 : axisNames[side].length} 轴读数`}
          >
            <thead>
              <tr>
                <th>{labels[side]}</th>
                <th>当前步数</th>
                {selected ? (
                  <>
                    <th>抬起</th>
                    <th>放下</th>
                  </>
                ) : (
                  <th>抬 → 落</th>
                )}
              </tr>
            </thead>
            <tbody>
              {axisNames[side].map((axis, i) => {
                const display = fourAxis && side === "R" && i === 4 ? "拇指关节 5" : axis;
                const val = positions?.[side]?.[i];
                const up = profile?.[side]?.[i]?.up;
                const down = profile?.[side]?.[i]?.down;
                const active = selected?.side === side && groups[side][selected.finger].includes(i);
                const progress =
                  val != null && up != null && down != null && up !== down
                    ? encoderDelta(up, val) / encoderDelta(up, down)
                    : null;
                return (
                  <tr key={axis} data-selected={active}>
                    <th scope="row">
                      <small>{i + 1}</small>
                      {display}
                    </th>
                    <td>
                      <b>{val ?? "—"}</b>
                    </td>
                    {i === 2 || i === 3 ? (
                      <td colSpan={selected ? 2 : 1} className="tw-quiet">
                        只读
                      </td>
                    ) : selected ? (
                      <>
                        <td>{up ?? "—"}</td>
                        <td>{down ?? "—"}</td>
                      </>
                    ) : progress === null ? (
                      <td className="tw-quiet">—</td>
                    ) : (
                      <td>
                        <meter
                          min="0"
                          max="1"
                          value={Math.max(0, Math.min(1, progress))}
                          aria-label={`${labels[side]}${display}放下进度`}
                        />
                      </td>
                    )}
                  </tr>
                );
              })}
              {fourAxis && side === "R" && (
                <tr>
                  <th scope="row">
                    <small>6</small>拇指关节 6
                  </th>
                  <td>
                    <b>{encoderReading(positions?.R[5]) ?? "—"}</b>
                  </td>
                  {sides.length > 1 ? (
                    <td className="tw-quiet" colSpan={selected ? 2 : 1}>
                      同步只读
                    </td>
                  ) : selected ? (
                    <>
                      <td>{profile?.rightSix?.up ?? "—"}</td>
                      <td>{profile?.rightSix?.down ?? "—"}</td>
                    </>
                  ) : (
                    <td className="tw-quiet">独立参考</td>
                  )}
                </tr>
              )}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}

function timing(values?: number[]) {
  if (!values?.length) return "—";
  return `${values.length} 次 · ${Math.round(Math.max(...values))} ms`;
}

function ObservedActions({ actions }: { actions: Action[] }) {
  return (
    <details className="tw-motion">
      <summary>实际动作时间线 · {actions.length} 次抬落 · 只读不打分</summary>
      <p>时间从监测开始算起，只列出识别到的指位变化。未对照曲谱，不计入训练成绩。</p>
      {actions.length ? (
        <ol className="tw-observed" aria-label="监测动作时间线">
          {actions.map((action) => (
            <li key={`${action.finger}-${action.action}-${action.tMs}`}>
              <time dateTime={`PT${action.tMs / 1000}S`}>{(action.tMs / 1000).toFixed(3)} 秒</time>
              <b>{actionName(action)}</b>
            </li>
          ))}
        </ol>
      ) : (
        <p>本次未识别到完整抬落。请核对标定端点及读数是否随手指变化。</p>
      )}
    </details>
  );
}

function PassiveMotion({ motion, sides }: { motion: Motion[]; sides: readonly Side[] }) {
  return (
    <details className="tw-motion" open>
      <summary>被动行程 · 各方向次数与最慢用时</summary>
      <p>
        仅反映本次被动动作节奏，不能用来填写实机换指耗时或限位。横线表示未标定或未观测到完整行程。
      </p>
      <div className="tw-readings">
        {sides.map((side) => (
          <div key={side}>
            <table aria-label={`${labels[side]}被动行程`}>
              <thead>
                <tr>
                  <th>{labels[side]}</th>
                  <th>抬起</th>
                  <th>放下</th>
                </tr>
              </thead>
              <tbody>
                {digits.map((finger) => {
                  const item = motion.find((m) => m.finger === side + finger);
                  return (
                    <tr key={finger}>
                      <th scope="row">{fingers[finger]}</th>
                      <td>{timing(item?.upMs)}</td>
                      <td>{timing(item?.downMs)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ))}
      </div>
    </details>
  );
}

export function Devices({ session, blocked }: { session: TrainingState; blocked: boolean }) {
  const [choice, choose] = useState<Target & { profile?: Profile }>();
  const { profile, positions, run, checked, begin, monitor, sides, scope, label, channels } =
    session;
  const busy = blocked || !!run;
  const steps = sides.flatMap((side) =>
    digits.map((finger) => ({ side, finger, todo: missing(profile, { side, finger }) })),
  );
  const pending = steps.filter((step) => step.todo.length);
  const wrapped = sides.flatMap((side) =>
    groups[side].all.flatMap((i) => {
      const axis = profile?.[side]?.[i];
      return axis?.up != null && axis.down != null && Math.abs(axis.down - axis.up) > 2048
        ? [`${side}${i + 1}`]
        : [];
    }),
  );
  // An invalid pair needs a deliberate re-take. Never treat two saved numbers as a validated pair.
  const rejected = steps.find(
    (step) =>
      !step.todo.length &&
      groups[step.side][step.finger].some((i) =>
        profile?.reason.startsWith(`${step.side}${i + 1} `),
      ),
  );
  const current =
    choice &&
    (choice.profile === profile || profile?.ready || (!rejected && missing(profile, choice).length))
      ? choice
      : (rejected ?? pending[0] ?? { side: sides[0] ?? "R", finger: "I" as const });
  const { side, finger } = current;
  const todo = missing(profile, current);
  const next = pending.find(
    (step) => step.side !== side || (finger !== "all" && step.finger !== finger),
  );
  const upcoming = todo[1]
    ? `${targetName(current)}${poseName[todo[1]]}`
    : next?.todo[0]
      ? `${targetName(next)}${poseName[next.todo[0]]}`
      : "";
  function capture(pose: Pose) {
    const overwrite = groups[side][finger].some((i) => profile?.[side]?.[i]?.[pose] != null);
    if (
      overwrite &&
      !window.confirm(`覆盖${targetName(current)}的${poseName[pose]}记录？更新后需复核台架标定。`)
    )
      return;
    choose({ side, finger, profile });
    begin({ op: "calibrate", side, finger, pose });
  }
  const monitoring = run?.op === "monitor";
  return (
    <div className="tw-device">
      {!run && monitor?.actions && <ObservedActions actions={monitor.actions} />}
      {!run && monitor?.motion && <PassiveMotion sides={sides} motion={monitor.motion} />}
      <div className="tw-line">
        <div>
          <h3>
            {label} · {channels} 路编码器
          </h3>
          <p>
            {monitoring
              ? `正在监测 · 已收 ${run.frame?.count ?? 0} 个样本`
              : checked
                ? "最近一次读取 · 重新自检可更新"
                : `${label}控制板与电脑须接入同一局域网。`}
          </p>
        </div>
        <div className="tw-buttons">
          {!run && (
            <a
              className="tw-link"
              href={`/api/training/guide?scope=${scope}${profile?.layout === "BM4R2" ? "&layout=BM4R2" : ""}`}
              target="_blank"
              rel="noreferrer"
            >
              <BookOpen size={16} />
              查看标定指南
            </a>
          )}
          <button
            type="button"
            className={checked ? "tw-btn" : "tw-btn tw-solid"}
            disabled={busy}
            onClick={() => begin({ op: "inspect" })}
          >
            <ScanLine size={16} />
            {checked ? "重新自检" : `${label}自检`}
          </button>
          <button
            type="button"
            className={profile?.ready ? "tw-btn tw-solid" : "tw-btn"}
            disabled={busy || !checked}
            onClick={() => begin({ op: "monitor" })}
          >
            <Activity size={16} />
            实时监测
          </button>
        </div>
      </div>
      {session.fourAxis && <RightLinkage session={session} />}
      {session.fourAxis && scope === "right" && checked && !monitoring && (
        <RightSixReference session={session} disabled={busy} />
      )}
      {!monitoring && (
        <div className="tw-calibration">
          <div className="tw-info" data-safety="true">
            练习标定仅使用右手 1、2、5 号。{scope === "both" && "左手标定 1、2、5、6 号。"}
            断电装盘，连同陶笛固定在无人台架上。确认卸力且能轻松回驱，遇阻断电，禁止硬掰或佩戴上力。
          </div>
          <div className="tw-line">
            <h3>标定按孔手指</h3>
            <span className="tw-caption">
              {profile
                ? `已记录 ${steps.length - pending.length}/${steps.length} 指 · ${steps.length * 2 - pending.reduce((n, step) => n + step.todo.length, 0)}/${steps.length * 2} 个姿态`
                : "尚未载入"}
            </span>
          </div>
          <div className="tw-steps" data-scope={scope}>
            {steps.map((step) => {
              const selected = step.side === side && (finger === "all" || step.finger === finger);
              return (
                <button
                  type="button"
                  key={step.side + step.finger}
                  disabled={busy}
                  aria-pressed={selected}
                  onClick={() => choose({ side: step.side, finger: step.finger, profile })}
                >
                  <b>{targetName(step)}</b>
                  <small>
                    {rejected === step
                      ? "待复核"
                      : step.todo.length === 2
                        ? "待抬 / 落"
                        : step.todo[0]
                          ? `缺${poseName[step.todo[0]]}`
                          : "已记录"}
                  </small>
                </button>
              );
            })}
          </div>
          {wrapped.length > 0 && (
            <div className="tw-info" data-safety="true" role="status">
              {wrapped.join("、")} 跨零 · 仅采集，助力锁定
            </div>
          )}
          <div className="tw-step-note" aria-live="polite">
            <strong>
              {targetName(current)} · {groups[side][finger].map((i) => side + (i + 1)).join("、")}
            </strong>
            {todo[0] && <b>待记录{poseName[todo[0]]}</b>}
            {upcoming && !rejected && <small>下一项　{upcoming}</small>}
            {(rejected || (!pending.length && !profile?.ready)) && (
              <p role="alert">{profile?.reason}</p>
            )}
            <p>
              {!checked
                ? `请先做${label}自检。自检通过后，在台架上摆好姿态再记录，操作不会上力。`
                : todo[0] === "up"
                  ? "让模拟指腹刚好完全离开音孔，保持静止，点「记录抬起位」。"
                  : todo[0] === "down"
                    ? "让模拟指腹刚好盖住音孔，不继续下压。保持静止，点「记录放下位」。"
                    : profile?.ready
                      ? `${label}标定已通过。可用实时监测核对抬落节奏，或去训练评估试练一小节。`
                      : "已记录抬落两端，请核对下方读数。选中手指可重新记录。"}
              {finger === "T" &&
                (side === "R" ? " 右拇指练习标定仅记录关节 5。" : " 左拇指 5、6 号一起记录。")}
            </p>
          </div>
          <div className="tw-buttons tw-pose" data-scope={scope}>
            {scope === "both" && (
              <div className="tw-choice">
                {sides.map((hand) => (
                  <button
                    key={hand}
                    type="button"
                    disabled={busy}
                    aria-pressed={hand === side}
                    onClick={() => choose({ side: hand, finger, profile })}
                  >
                    {labels[hand]}
                  </button>
                ))}
              </div>
            )}
            <div className="tw-choice">
              {(["all", "I", "M", "T"] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  disabled={busy}
                  aria-pressed={option === finger}
                  onClick={() => choose({ side, finger: option, profile })}
                >
                  {option === "all" ? "三指" : fingers[option]}
                </button>
              ))}
            </div>
            <div className="tw-buttons">
              {poses.map((pose) => (
                <button
                  key={pose}
                  type="button"
                  className={pose === todo[0] && checked ? "tw-btn tw-solid" : "tw-btn"}
                  disabled={!checked || busy}
                  onClick={() => capture(pose)}
                >
                  {!todo.includes(pose) && <Check size={15} />}
                  记录{poseName[pose]}
                </button>
              ))}
            </div>
          </div>
        </div>
      )}
      <Readings
        sides={sides}
        positions={positions}
        profile={profile}
        selected={{ side, finger }}
        fourAxis={session.fourAxis}
      />
      <p>
        {scope === "right" ? "右手" : "每手"} 50 Hz，最长 60 秒。监测不计分，3、4
        号只读，无需装盘。右拇指评分仅使用 5 号。
        {steps.some((step) => !step.todo.length) &&
          "监测结束后可查看实际动作时间线和被动行程时间。"}
      </p>
      {profile?.revision && (
        <details className="tw-version">
          <summary>台架标定版本</summary>
          <code>{profile.revision}</code>
          <p>{profile.driveReady ? "已通过驱动标定检查" : profile.driveReason}</p>
        </details>
      )}
    </div>
  );
}
