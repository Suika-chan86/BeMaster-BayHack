import { Hand, OctagonPause, ScanLine } from "lucide-react";
import { useEffect, useState } from "react";
import { shapes } from "./music";
import type { Practice } from "./usePractice";
import "./hand.css";

const channels = [
  { name: "食指", finger: 1, hole: 2, down: "盖孔", up: "抬起" },
  { name: "中指", finger: 2, hole: 3, down: "盖孔", up: "抬起" },
  { name: "无名指", finger: 3, hole: null, down: "托持", up: "抬起" },
  { name: "小指", finger: 4, hole: null, down: "托持", up: "抬起" },
  { name: "拇指上", finger: 5, hole: 5, down: "定位", up: "补偿" },
  { name: "拇指下", finger: 5, hole: 5, down: "盖孔", up: "抬起" },
];

const phases = {
  idle: "待检查",
  checking: "检查中",
  ready: "已就绪",
  preparing: "预备中",
  playing: "联动中",
  stopping: "停机中",
  fault: "故障锁定",
};

type Props = { p: Practice };

// R17/video/Geometry.csv, Play 0–24. Model phases (M5, M6) in degrees.
const thumbSamples = [
  [-6.698475, 0],
  [-6.115716, -0.487778],
  [-5.530975, -0.974676],
  [-4.944266, -1.460724],
  [-4.355606, -1.945952],
  [-3.765007, -2.430393],
  [-3.172484, -2.914074],
  [-2.578046, -3.397027],
  [-1.981704, -3.879281],
  [-1.383467, -4.360865],
  [-0.783342, -4.841808],
  [-0.181335, -5.322139],
  [0.422548, -5.801886],
  [1.028304, -6.281078],
  [1.635931, -6.759744],
  [2.245427, -7.23791],
  [2.856794, -7.715605],
  [3.470032, -8.192857],
  [4.085144, -8.669693],
  [4.702136, -9.146141],
  [5.321012, -9.62223],
  [5.941781, -10.097985],
  [6.56445, -10.573436],
  [7.18903, -11.048609],
  [7.815533, -11.523532],
] as const;
const last = thumbSamples.length - 1;
const traces = ([0, 1] as const).map((axis) =>
  thumbSamples.map((pair, i) => {
    const delta = pair[axis] - thumbSamples[0][axis];
    return { x: 5 + i * 8, y: 34 - 2 * delta, delta, phase: pair[axis] };
  }),
);

function angle(degrees: number, decimals: number) {
  return `${degrees > 0 ? "+" : ""}${degrees.toFixed(decimals)}°`;
}

function ThumbTrace({ lifted }: { lifted: boolean }) {
  const [sample, setSample] = useState(0);
  useEffect(() => {
    const end = lifted ? last : 0;
    if (sample === end) return;
    const jump = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const next = jump ? end : sample + Math.sign(end - sample);
    const timer = window.setTimeout(() => setSample(next), jump ? 0 : 28);
    return () => window.clearTimeout(timer);
  }, [lifted, sample]);
  return (
    <figure className="thumb-trace">
      <figcaption className="hand-row">
        <strong>拇指联动 · 相对盖孔位</strong>
        <span>
          采样 {sample + 1} / {thumbSamples.length}
        </span>
      </figcaption>
      <div className="thumb-plot">
        <svg viewBox="0 0 202 64" aria-hidden="true">
          <path d="M5 34H197" stroke="#9cb8af" strokeDasharray="3 3" />
          {traces.map((trace, axis) => {
            const point = trace[sample] ?? trace[0];
            if (!point) return null;
            const points = trace.map(({ x, y }) => `${x},${y}`);
            return (
              <g key={trace[0]?.phase} stroke="currentColor" strokeWidth="2" fill="none">
                <polyline points={points.join(" ")} opacity="0.28" />
                <polyline points={points.slice(0, sample + 1).join(" ")} />
                <circle cx={point.x} cy={point.y} r={axis ? 2.5 : 4} fill="white" />
              </g>
            );
          })}
        </svg>
        {traces.map((trace, axis) => {
          const point = trace[sample];
          return (
            point && (
              <div key={trace[0]?.phase}>
                <b>
                  M{axis + 5}　{angle(point.delta, 2)}
                </b>
                <small>相位 {angle(point.phase, 3)}</small>
              </div>
            )
          );
        })}
      </div>
      <span>R17 模拟角度，不能作为实机指令。</span>
    </figure>
  );
}

// Preview gestures are isolated from the song transport and serial connection.
function Channels({ p, preview }: Props & { preview?: number }) {
  const shape = shapes[p.note.fingering];
  const showSteps = preview === undefined && p.hand.mode === "bench";
  return (
    <ol className="hand-channels" aria-label={showSteps ? "目标与位置回读" : "模拟目标"}>
      {channels.map(({ name, finger, hole, down, up }, i) => {
        const lifted =
          preview === undefined ? hole !== null && shape?.[hole] === "0" : preview === finger;
        return (
          <li key={name} data-lift={lifted}>
            <span className="hand-axis" title={`舵机 ${i + 1}`}>
              {i + 1}
            </span>
            <div>
              <strong>{name}</strong>
              <span>{lifted ? up : down}</span>
              {showSteps && <small>回读 {p.hand.positions?.[i] ?? "—"} 步</small>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

export function HandStrip({ p }: Props) {
  const { mode, phase, detail } = p.hand;
  const bench = mode === "bench";
  if (p.independent && !bench) return null;
  const status = bench ? phases[phase] : p.count ? "预备拍" : p.running ? "跟谱模拟" : "模拟预览";
  return (
    <section
      className="hand-strip"
      aria-label="右手联动"
      data-fault={phase === "fault"}
      data-active={bench && (phase === "preparing" || phase === "playing")}
    >
      <div className="hand-caption">
        <Hand size={19} />
        <div>
          <strong>右手目标 · {status}</strong>
          <small>C 调挂坠笛指法参考</small>
        </div>
      </div>
      {!p.independent && <Channels p={p} />}
      {bench && (
        <button type="button" className="hand-stop" onClick={p.stop}>
          <OctagonPause size={18} /> 停机
        </button>
      )}
      {bench && phase === "fault" && <div role="alert">{detail}</div>}
    </section>
  );
}

const groups = {
  RI: { name: "食指", ids: [1] },
  RM: { name: "中指", ids: [2] },
  RR: { name: "无名指", ids: [3] },
  RP: { name: "小指", ids: [4] },
  RT: { name: "拇指（5、6 号）", ids: [5, 6] },
  ALL: { name: "整手（1–6 号）", ids: [1, 2, 3, 4, 5, 6] },
};
type Group = keyof typeof groups;

function Capture({ p, locked }: Props & { locked: boolean }) {
  const [finger, select] = useState<Group>("RI");
  const { draft, positions, capture } = p.hand;
  if (!draft) return null;
  const { name, ids } = groups[finger];
  const selected = draft.joints.filter((j) => ids.includes(j.id));
  const support = finger === "RR" || finger === "RP";
  const canStartUp = !support && finger !== "ALL";
  const startsAt = (end: "up" | "down") =>
    selected.length === ids.length && selected.every((j) => j.home !== null && j.home === j[end]);
  const other = startsAt("down") ? "up" : canStartUp && startsAt("up") ? "down" : null;

  function record(action: "homeDown" | "homeUp" | "other", label: string) {
    if (locked) return;
    const overwrite = selected.some((j) =>
      action === "other"
        ? other && j[other] !== null
        : j.home !== null || j.down !== null || j.up !== null,
    );
    if (overwrite && !window.confirm(`重新读取${name}并覆盖已有记录？本次采集${label}。`)) return;
    capture(finger, action);
  }

  const homeLabel = finger === "ALL" ? "整手放下为起点" : support ? "托持为起点" : "放下为起点";
  const otherLabel = other === "up" ? "记录抬起位" : other === "down" ? "记录放下位" : "记录另一端";
  return (
    <section className="hand-capture" aria-label="位置采集">
      <div className="hand-row">
        <strong>位置采集 · 步</strong>
        <select
          aria-label="采集手指"
          disabled={locked}
          value={finger}
          onChange={(e) => select(e.target.value as Group)}
        >
          {Object.entries(groups).map(([value, group]) => (
            <option key={value} value={value}>
              {group.name}
            </option>
          ))}
        </select>
      </div>
      <table aria-label="六轴回读与已保存的位置，单位步">
        <thead>
          <tr>
            <th>舵机</th>
            <th>回读</th>
            <th>起点</th>
            <th>放下</th>
            <th>抬起</th>
          </tr>
        </thead>
        <tbody>
          {draft.joints.map(({ id, home, down, up }) => (
            <tr key={id} data-selected={ids.includes(id)}>
              <th scope="row">
                {id} {channels[id - 1]?.name}
              </th>
              <td>{positions?.[id - 1] ?? "—"}</td>
              <td>{home ?? "—"}</td>
              <td>{down ?? "—"}</td>
              <td>{up ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="hand-fingers">
        <button type="button" disabled={locked} onClick={() => record("homeDown", homeLabel)}>
          {homeLabel}
        </button>
        {canStartUp && (
          <button type="button" disabled={locked} onClick={() => record("homeUp", "抬起为起点")}>
            抬起为起点
          </button>
        )}
        {finger !== "ALL" && (
          <button
            type="button"
            disabled={locked || !other}
            onClick={() => record("other", otherLabel)}
          >
            {otherLabel}
          </button>
        )}
      </div>
      <p>
        先记录起点，再逐指记录另一端。每次只读取舵机当前位置，保存到本机右手配置，不会上力。运行前仍需核对方向、限位和驱动参数。
      </p>
    </section>
  );
}

function Readings({ positions }: { positions: number[] | null }) {
  return (
    <section className="hand-readings" aria-label="最近回读，单位步">
      {channels.map(({ name }, i) => (
        <span key={name}>
          M{i + 1} <b>{positions?.[i] ?? "—"}</b> 步
        </span>
      ))}
    </section>
  );
}

function DetachedHome({ p }: Props) {
  const [confirmed, confirm] = useState(false);
  const { canHome, home600 } = p.hand;
  return (
    <section className="hand-home" aria-label="空载实机回位">
      <div className="hand-row">
        <strong>空载实机回位</strong>
        <b>1–6 号 · 绝对位置 600 步</b>
      </div>
      <p>此按钮会驱动真实舵机，即使页面处于模拟模式。回位最大约 307°，请在读取后 60 秒内确认。</p>
      {canHome ? (
        <label>
          <input type="checkbox" checked={confirmed} onChange={(e) => confirm(e.target.checked)} />
          我已拆除全部六轴连杆和负载，舵机已固定、无人接触，且可独立断电。
        </label>
      ) : (
        <p>请先点击「读取设备」，再确认空载状态。</p>
      )}
      <button
        type="button"
        disabled={!canHome || !confirmed}
        onClick={() => {
          confirm(false);
          home600();
        }}
      >
        恢复初始位置
      </button>
    </section>
  );
}

export function HandPanel({ p }: Props) {
  const [preview, setPreview] = useState(0);
  const stop = p.hand.stop;
  useEffect(() => () => stop(), [stop]);
  const { mode, phase, detail, positions, calibrated, choose, inspect, reset, draft } = p.hand;
  const bench = mode === "bench";
  const active = phase === "preparing" || phase === "playing" || phase === "stopping";
  const locked = active || phase === "checking" || phase === "fault";
  const local = import.meta.env.MODE !== "pages";
  if (p.hand.homing) {
    return (
      <div className="hand-panel hand-homing">
        <strong>{phase === "stopping" ? "正在停止回位" : "实机回位中"} · 1–6 号 → 600 步</strong>
        <button type="button" className="hand-stop" onClick={stop} disabled={phase === "stopping"}>
          <OctagonPause size={19} /> 停止回位
        </button>
        <p role="status">{detail}</p>
        <Readings positions={positions} />
        <p>保持无人接触。关闭窗口会请求停机。如无法确认卸力，请立即切断动力。</p>
      </div>
    );
  }
  return (
    <div className="hand-panel">
      <div className="hand-row">
        <strong>右手 · R17</strong>
        <fieldset className="fingering-options" aria-label="联动模式">
          <button
            type="button"
            aria-pressed={!bench}
            disabled={active}
            onClick={() => choose("simulation")}
          >
            模拟
          </button>
          <button
            type="button"
            aria-pressed={bench}
            disabled={!local || !calibrated || locked || p.independent}
            onClick={() => choose("bench")}
          >
            实机台架
          </button>
        </fieldset>
      </div>
      {active && (
        <button type="button" className="hand-stop" onClick={p.stop}>
          停止联动
        </button>
      )}
      {p.independent && <p>独立复练不会随曲谱驱动舵机。</p>}
      {bench && (
        <>
          <h3>台架单次往返</h3>
          <div className="hand-fingers">
            {Object.entries({ RI: "食指", RM: "中指", RR: "无名指", RP: "小指", RT: "拇指" }).map(
              ([finger, name]) => (
                <button
                  type="button"
                  key={finger}
                  disabled={phase !== "ready"}
                  onClick={() => p.hand.cycle(finger, name)}
                >
                  {name}
                </button>
              ),
            )}
          </div>
          <p>六轴上力，所选手指往返一次后全部卸力。请另行固定陶笛。关闭窗口将取消后续动作。</p>
        </>
      )}
      {local ? (
        <div className="hand-check" data-fault={phase === "fault"}>
          <div className="hand-row">
            <strong>台架检查 · {draft && phase === "idle" ? "调试中" : phases[phase]}</strong>
            <button type="button" disabled={locked} onClick={inspect}>
              <ScanLine size={16} /> 读取设备
            </button>
          </div>
          <p role="status">
            {detail || (calibrated ? "标定已载入" : "点击「读取设备」检查六轴和本机标定。")}
          </p>
          {!draft && positions && <Readings positions={positions} />}
          {!locked && <DetachedHome key={`${mode}-${preview}-${p.hand.canHome}`} p={p} />}
          {draft && <Capture p={p} locked={locked} />}
          {phase === "fault" && (
            <button type="button" className="secondary" onClick={reset}>
              已断电并检查，清除故障
            </button>
          )}
          <p>单指往返和曲谱联动仅限无人佩戴的固定台架，须核对 TPF 装配、标定起点和独立断电开关。</p>
          <a href="?check">打开模拟通信自检</a>
        </div>
      ) : (
        <p>静态站点仅支持模拟。请使用本地服务连接台架。</p>
      )}
      {!bench && (
        <>
          <h3>单指模拟</h3>
          <Channels p={p} preview={preview} />
          <div className="hand-fingers">
            {["食指", "中指", "无名指", "小指", "拇指"].map((name, i) => (
              <button
                type="button"
                key={name}
                aria-pressed={preview === i + 1}
                onClick={() => setPreview(preview === i + 1 ? 0 : i + 1)}
              >
                {name}
              </button>
            ))}
          </div>
          <p>点选手指抬起，再点放下。仅在本页模拟。</p>
          <ThumbTrace lifted={preview === 5} />
        </>
      )}
      <p>
        <a href="https://playocarina.com/fingering-chart/6-hole/" target="_blank" rel="noreferrer">
          C 调挂坠笛指法参考
        </a>
        。演奏时 3、4 号保持托持。抬拇指时，上方 5 号做内收补偿，下方 6
        号反向转动。落指时两轴原路返回。
      </p>
    </div>
  );
}
