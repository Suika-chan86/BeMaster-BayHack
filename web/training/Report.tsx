import { ArrowLeft, ChevronRight, Download, History, ListFilter } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { songs } from "../music";
import {
  type Action,
  fingerIds,
  type Report,
  read,
  recordUrl,
  type Summary,
  scopeNames,
  type TrainingState,
} from "./session";

export const labels = { L: "左手", R: "右手" } as const;
export const fingers = { I: "食指", M: "中指", T: "拇指" } as const;
export const names = {
  LI: "左食指",
  LM: "左中指",
  LT: "左拇指",
  RI: "右食指",
  RM: "右中指",
  RT: "右拇指",
};
export const formatTime = (ms: number) => `${Number((ms / 1000).toFixed(2))} 秒`;
export const actionName = (event: Action) =>
  names[event.finger] + (event.action === "down" ? "落" : "抬");
const value = (n: number | null, unit = "") =>
  n === null ? "—" : `${Number(n.toFixed(1))}${unit}`;

function Title({ item }: { item: Summary }) {
  const song = songs.find((s) => s.id === item.song);
  return (
    <div className="tw-title">
      <strong>
        {song?.title ?? item.song} · {scopeNames[item.scope]}
      </strong>
      <small>
        {new Date(item.created).toLocaleString("zh-CN", { hour12: false })} ·{" "}
        {Number(item.bpm.toFixed(2))} BPM · 第 {Math.floor(item.start / 4) + 1}–
        {Math.ceil(item.end / 4)} 小节
      </small>
    </div>
  );
}

function DownloadLink({ item }: { item: Summary }) {
  return (
    <a
      className="tw-link"
      href={recordUrl(item.id)}
      download={`BeMaster-${item.scope}-${item.source}-${item.id}.json`}
    >
      <Download size={16} />
      下载数据
    </a>
  );
}
function EvaluateButton({
  item,
  session,
  disabled,
}: {
  item: Summary;
  session: TrainingState;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      className="tw-btn"
      onClick={() => void session.evaluate(item)}
      disabled={disabled || !session.profile?.ready || !!session.evaluating}
    >
      {session.evaluating === item.id ? "正在补评…" : "按当前标定补评"}
    </button>
  );
}
type Monitor = { id: string; created: string };
type MonitorResult = Monitor & {
  durationMs: number;
  sampleCount: number;
  actions: Action[] | null;
};

function MonitorRecords({ session }: { session: TrainingState }) {
  const [items, setItems] = useState<Monitor[]>([]);
  const [chosen, pick] = useState("");
  const [data, show] = useState<MonitorResult>();
  const [fault, fail] = useState("");
  const query = `?scope=${session.scope}`;
  useEffect(() => {
    const ctrl = new AbortController();
    read<Monitor[]>(`/api/training/monitors${query}`, ctrl.signal)
      .then((list) => {
        if (!ctrl.signal.aborted) {
          setItems(list);
          pick(list[0]?.id ?? "");
        }
      })
      .catch((ex) => {
        if (!ctrl.signal.aborted) fail(ex.message);
      });
    return () => ctrl.abort();
  }, [query]);
  const url = `/api/training/monitors/${encodeURIComponent(chosen)}${query}`;
  useEffect(() => {
    if (!chosen) return;
    const ctrl = new AbortController();
    show(undefined);
    fail("");
    read<MonitorResult>(url, ctrl.signal)
      .then((row) => {
        if (!ctrl.signal.aborted) show(row);
      })
      .catch((ex) => {
        if (!ctrl.signal.aborted) fail(ex.message);
      });
    return () => ctrl.abort();
  }, [url, chosen]);
  if (!items.length && !fault) return null;
  return (
    <div className="tw-motion">
      <div className="tw-line">
        <h3>自由监测 · {session.label}</h3>
        {!!items.length && (
          <select
            aria-label="选择监测时间"
            value={chosen}
            onChange={(e) => {
              show(undefined);
              pick(e.target.value);
            }}
          >
            {items.map((m) => (
              <option value={m.id} key={m.id}>
                {new Date(m.created).toLocaleString("zh-CN", { hour12: false })}
              </option>
            ))}
          </select>
        )}
      </div>
      {fault && <p role="alert">{fault}</p>}
      {data && data.id === chosen && (
        <>
          <p>
            {formatTime(data.durationMs)} · {data.sampleCount} 帧 ·
            按当时的端点和当前通道识别。未选择曲谱，不计分。
          </p>
          {data.actions ? (
            <>
              <div className="tw-line">
                <strong>识别到 {data.actions.length} 次抬落</strong>
                <a className="tw-link" href={`${url}&export=true`} download>
                  <Download size={15} />
                  导出动作 CSV
                </a>
              </div>
              <details className="tw-version">
                <summary>查看监测动作</summary>
                <Events items={data.actions} empty="没有识别到抬落动作" />
              </details>
            </>
          ) : (
            <p>当时没有完整的指位标定，仅保留原始读数。</p>
          )}
          <a className="tw-link" href={recordUrl(data.id)} download>
            <Download size={15} />
            下载原始数据
          </a>
        </>
      )}
    </div>
  );
}

export function Records({ session }: { session: TrainingState }) {
  return (
    <>
      <PracticeRecords session={session} />
      <MonitorRecords session={session} />
    </>
  );
}
function PracticeRecords({ session }: { session: TrainingState }) {
  const [loading, setLoading] = useState<string>();
  const last = useRef<AbortController | undefined>(undefined);
  useEffect(() => () => last.current?.abort(), []);
  async function load(id: string) {
    const control = new AbortController();
    last.current?.abort();
    last.current = control;
    setLoading(id);
    try {
      const report = await read<Report>(`${recordUrl(id)}?review=true`, control.signal);
      if (!control.signal.aborted) {
        session.clear();
        session.setReport(report);
      }
    } catch (ex) {
      if (!control.signal.aborted) session.error((ex as Error).message);
    } finally {
      if (!control.signal.aborted) setLoading(undefined);
    }
  }
  if (!session.history.length)
    return (
      <div className="tw-empty">
        <History size={32} />
        <strong>暂无{session.label}跟谱成绩</strong>
        <p>完成一次{session.label}采集后，可在这里回看每个音的表现。模拟练习不计入记录。</p>
      </div>
    );
  return (
    <div className="tw-history">
      {session.history.map((item) => (
        <div className="tw-entry" key={item.id}>
          <button
            className="tw-open-report"
            type="button"
            disabled={!!loading || !!session.evaluating}
            onClick={() => void load(item.id)}
          >
            <span className="tw-mini-score">
              {item.pending
                ? "待标定"
                : item.score === null
                  ? "不计总分"
                  : value(item.score, " 分")}
            </span>
            <Title item={item} />
            {loading === item.id ? "读取中…" : <ChevronRight size={18} />}
          </button>
          <div className="tw-buttons">
            {item.pending && <EvaluateButton item={item} session={session} disabled={!!loading} />}
            <DownloadLink item={item} />
          </div>
        </div>
      ))}
    </div>
  );
}

function Events({ items, empty }: { items: Action[]; empty: string }) {
  if (!items.length) return <span className="tw-quiet">{empty}</span>;
  return (
    <div className="tw-events">
      {items.map((a) => (
        <span key={`${a.finger}-${a.tMs}-${a.action}`}>
          {actionName(a)} <small>{Number((a.tMs / 1000).toFixed(3))}s</small>
        </span>
      ))}
    </div>
  );
}

function holdLabel(hold: number | null) {
  if (hold == null) return "未能确认保持";
  if (hold === 100) return "已保持";
  return hold === 0 ? "未保持" : "部分保持";
}

function SignalQuality({ report, sides }: { report: Report; sides: TrainingState["sides"] }) {
  const soundingMs = report.notes.reduce((sum, n) => sum + (n.rest ? 0 : n.durationMs), 0);
  const rates =
    report.pending || (report.notes.length > 0 && !soundingMs)
      ? []
      : sides.flatMap(fingerIds).flatMap((id) => {
          const stats = report.perFinger?.[id];
          const percent = stats?.coverage ?? report.fingerCoverage?.[id];
          if (percent == null || !Number.isFinite(percent)) return [];
          // Rounded server percentages only permit an estimate. Rest time isn't assessed.
          const unknown = soundingMs * (1 - percent / 100);
          const holdOnly =
            stats?.score === null &&
            stats.timing === null &&
            !report.expected.some((event) => event.finger === id);
          return [{ id, percent, unknown, stats, holdOnly }];
        });
  const detailed = rates.some((r) => r.stats);
  const samples =
    report.source === "demo"
      ? []
      : sides.flatMap((side) => {
          const sample = report.sampling?.[side];
          return sample ? [{ side, sample }] : [];
        });
  if (!rates.length && !samples.length) return null;
  return (
    <section className="tw-signal" aria-label="指位与采样质量">
      {!!rates.length && (
        <>
          <h3>
            {report.source === "demo" && "模拟"}
            {detailed ? "逐指评估" : "各指覆盖率"}
          </h3>
          <div className={detailed ? "tw-by-finger" : "tw-finger-grid"} data-scope={report.scope}>
            {rates.map(({ id, percent, unknown, stats, holdOnly }) => (
              <div key={id}>
                {detailed ? (
                  <div className="tw-line">
                    <b>{names[id]}</b>
                    <strong>
                      {holdOnly && stats
                        ? holdLabel(stats.hold)
                        : stats?.score == null
                          ? "未计分"
                          : value(stats.score, " 分")}
                    </strong>
                  </div>
                ) : (
                  <span>{names[id]}</span>
                )}
                <span className="tw-finger-rate">
                  {detailed && "覆盖 "}
                  <strong>{value(percent, "%")}</strong>
                  {soundingMs > 0 && (
                    <small>
                      未判定
                      <span>
                        {unknown > 0 && unknown < 10 ? "不足 0.01 秒" : `约 ${formatTime(unknown)}`}
                      </span>
                    </small>
                  )}
                </span>
                {stats && (
                  <>
                    <div className="tw-finger-counts">
                      {!holdOnly && <span>匹配 {stats.matched} 次</span>}
                      {!holdOnly && (
                        <span data-issue={stats.missed > 0}>漏换 {stats.missed} 次</span>
                      )}
                      <span data-issue={stats.extra > 0}>多换 {stats.extra} 次</span>
                    </div>
                    <div className="tw-finger-metrics">
                      {stats.accuracy != null && <span>准确 {value(stats.accuracy, "%")}</span>}
                      {stats.timing != null && <span>时机 {value(stats.timing, "%")}</span>}
                      {stats.hold != null && <span>保持 {value(stats.hold, "%")}</span>}
                    </div>
                  </>
                )}
              </div>
            ))}
          </div>
          <p>
            {report.reviewed && "已按当时的标定只读复核，原始记录未变。"}
            {detailed && "各指独立估分，满分 100 分。整手总分另计，不取各指平均值。"}
            未判定时长按非休止音估算。换指途中的读数、指位不稳定或采样缺失均可能影响识别。
          </p>
        </>
      )}
      {!!samples.length && (
        <>
          <h3>设备采样质量</h3>
          {samples.map(({ side, sample }) => (
            <div key={side} className="tw-sample">
              <b>
                {labels[side]}
                {sample.measuredHz != null && ` · ${value(sample.measuredHz, " Hz")}`}
              </b>
              <span>收到 {sample.received} 帧</span>
              <span>丢失 {sample.dropped} 帧</span>
              {sample.maxIntervalMs != null && (
                <span>最长间隔 {value(sample.maxIntervalMs, " ms")}</span>
              )}
              {sample.clockUncertaintyMs != null && (
                <span>校时不确定度 {value(sample.clockUncertaintyMs, " ms")}</span>
              )}
            </div>
          ))}
          <p>丢帧只统计缺失的采样帧。即使没有丢帧，手指未到达稳定姿态时也可能无法判定。</p>
        </>
      )}
    </section>
  );
}

export function Assessment({
  report,
  back,
  calibrate,
  session,
}: {
  report: Report;
  back: () => void;
  calibrate: () => void;
  session: TrainingState;
}) {
  const [issues, setIssues] = useState(false);
  const included = (a: Action) => session.scope === "both" || a.finger.startsWith("R");
  const expected = report.expected.filter(included);
  const actual = report.actual.filter(included);
  const metrics = [
    ["指法准确度", report.accuracy],
    ["换指时机", report.timing],
    ["保持时长", report.hold],
    ["指位覆盖率", report.coverage],
  ] as const;
  const notes = report.notes.filter(
    (note) => !issues || (!note.rest && (note.accuracy !== 100 || !!note.feedback)),
  );
  return (
    <div className="tw-review">
      <div className="tw-line">
        <button type="button" className="tw-link" disabled={!!session.evaluating} onClick={back}>
          <ArrowLeft size={16} />
          返回
        </button>
        <b className="tw-badge" data-sim={report.source === "demo"}>
          {report.pending
            ? "待标定"
            : report.source === "demo"
              ? "模拟报告 · 不计入记录"
              : `${session.label}训练报告`}
        </b>
        <DownloadLink item={report} />
      </div>
      {report.pending ? (
        <section className="tw-calibration">
          <Title item={report} />
          <h3>已保存{session.label}采样，等待标定</h3>
          <p>
            当前选段包含 {expected.length}{" "}
            次目标动作。尚未识别实际指法，不计分。请保留本次手型和装配，标定后可在训练记录中补评。
          </p>
          <SignalQuality report={report} sides={session.sides} />
          <div className="tw-buttons">
            {!session.profile?.ready && (
              <button type="button" className="tw-btn tw-solid" onClick={calibrate}>
                去标定手指
              </button>
            )}
            <EvaluateButton item={report} session={session} />
          </div>
        </section>
      ) : (
        <>
          <section className="tw-results">
            <div
              className="tw-score"
              style={{
                background: `conic-gradient(var(--primary) ${report.score ?? 0}%,#d8e7df 0)`,
              }}
            >
              <div>
                {report.score === null ? (
                  <strong className="tw-no-score">不计总分</strong>
                ) : (
                  <>
                    <strong>{value(report.score)}</strong>
                    <small>综合得分</small>
                  </>
                )}
              </div>
            </div>
            <div>
              <Title item={report} />
              <p>
                目标 {expected.length} 次 · {report.source === "demo" ? "模拟" : "实测"}{" "}
                {actual.length} 次
                {(report.score !== null || !report.perFinger) &&
                  ` · 漏换 ${report.missed} 次 · 多换 ${report.extra} 次`}
              </p>
            </div>
            <div className="tw-metrics">
              {metrics.map(([label, n]) => (
                <div key={label}>
                  <small>{label}</small>
                  <strong>{value(n, "%")}</strong>
                </div>
              ))}
            </div>
          </section>
          {report.reason && (
            <div className="tw-info" role="status">
              {report.reason}
            </div>
          )}
          <SignalQuality report={report} sides={session.sides} />
          <div className="tw-line">
            <h3>逐音复盘</h3>
            <button
              type="button"
              className="tw-link"
              onClick={() => setIssues(!issues)}
              aria-pressed={issues}
            >
              <ListFilter size={16} />
              只看待练习
            </button>
          </div>
          <p>
            百分比为该音指法保持率，展开可对比目标与采集动作。秒数从选段首拍算起，匹配到的提前或延迟换指都列在目标音下。
          </p>
          <div className="tw-rows">
            {notes.map((note) => {
              const inWindow = ({ tMs }: Action) =>
                tMs >= note.startMs && tMs < note.startMs + note.durationMs;
              return (
                <details key={note.index} data-issue={!note.rest && !!note.feedback}>
                  <summary>
                    <span>
                      <strong>
                        第 {note.bar} 小节 · 第{" "}
                        {1 + (Math.round((note.startMs * report.bpm) / 60000) % 4)} 拍
                      </strong>
                      <small>
                        持续 {formatTime(note.durationMs)} · 覆盖 {value(note.coverage, "%")}
                      </small>
                    </span>
                    <span className="tw-note-feedback">
                      {note.feedback || (note.accuracy === null ? "未计分" : "指位匹配")}
                    </span>
                    <b title="手指保持目标姿态的时间占比">{value(note.hold, "%")}</b>
                    <ChevronRight size={16} />
                  </summary>
                  <div className="tw-event-block">
                    <small>目标起点</small>
                    <span>
                      {formatTime(note.startMs)}
                      {note.offsetMs != null &&
                        ` · 最大换指偏差 ${note.offsetMs > 0 ? "+" : ""}${note.offsetMs} ms`}
                    </span>
                    <small>目标动作</small>
                    <Events items={expected.filter(inWindow)} empty="保持当前指位" />
                    <small>{report.source === "demo" ? "模拟动作" : "采集动作"}</small>
                    <Events
                      items={
                        note.actualIndexes
                          ?.flatMap((i) => report.actual[i] ?? [])
                          .filter(included) ?? actual.filter(inWindow)
                      }
                      empty="未识别到换指"
                    />
                  </div>
                </details>
              );
            })}
            {!notes.length && <p>没有符合条件的音符。</p>}
          </div>
          <p>
            {session.scope === "right"
              ? "仅评估右手食指、中指和拇指的指位与节奏。"
              : "仅评估双手六孔对应的指位与节奏。"}
            未检测气息、音准或实际封孔。
          </p>
        </>
      )}
    </div>
  );
}
