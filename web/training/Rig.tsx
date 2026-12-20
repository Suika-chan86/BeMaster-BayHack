import { ArrowLeft, Check, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { labels } from "./Report";
import {
  driveEndpoint,
  driveName,
  driveSlots,
  type Hands,
  type Profile,
  read,
  type Side,
  sixReady,
  type TrainingState,
} from "./session";

const limits = {
  home: ["起点", "步", 0, 4095],
  low: ["下限", "步", 0, 4095],
  high: ["上限", "步", 0, 4095],
  speed: ["速度", "步/秒", 50, 8000],
  acc: ["加速度", "档", 1, 254],
  cap: ["输出上限", "‰", 1, 100],
  tolerance: ["容差", "步", 1, 16],
  move_ms: ["到位时间", "毫秒", 50, 3000],
} as const;
type Field = keyof typeof limits;
type Motor = Record<Field, number>;
type Rig = Hands<(Motor | null)[]> & {
  revision: string;
  expires: string | null;
  layout?: Profile["layout"];
};
type Row = Partial<Motor>;
type Draft = Hands<(Row | null)[]>;
const fields = Object.keys(limits) as Field[];

function toLocal(iso: string | null) {
  if (!iso) return "";
  const date = new Date(iso);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
}
function named(side: Side, index: number, rightFour: boolean) {
  return `${labels[side]}${index + 1} 号${driveName(side, index, rightFour)}`;
}
function check(draft: Draft, profile: Profile, sides: readonly Side[], rightFour: boolean) {
  for (const s of sides) {
    const motors = draft[s];
    const endpoints = profile[s];
    if (!motors || !endpoints) return `${labels[s]}配置缺失，请重新自检`;
    for (const i of driveSlots(s, rightFour)) {
      const name = named(s, i, rightFour);
      const motor = motors[i];
      if (!motor) return `${name} · 请补齐实测参数`;
      for (const key of fields) {
        const [label, unit, min, max] = limits[key];
        const n = motor[key];
        if (n === undefined || !Number.isInteger(n) || n < min || n > max)
          return `${name} · ${label}须为 ${min}–${max} ${unit}的整数`;
      }
      const { home, low, high, tolerance, move_ms, speed } = motor as Motor;
      if (low >= high || home < low || home > high) return `${name} · 请核对起点和活动上下限`;
      const ceiling = i === 4 ? 204 : i === 5 ? 170 : 512;
      if (high - low > ceiling) return `${name} · R17 台架限位跨度超过 ${ceiling} 步，请复核装配`;
      const end = driveEndpoint(profile, s, i);
      if (end?.up == null || end.down == null || ![end.up, end.down].includes(home))
        return `${name} · 请核对标定姿态`;
      const span = Math.abs(end.up - end.down);
      if (
        Math.min(end.up, end.down) < low ||
        Math.max(end.up, end.down) > high ||
        2 * tolerance >= span
      )
        return `${name} · 两个端点均须在限位内，容差应小于行程的一半`;
      if (span * 1000 > speed * move_ms) return `${name} · 设定时间不足以到位，请重新测量`;
    }
    if (s === "R" && !rightFour) continue;
    const [a, b] = motors.slice(4);
    if ((a?.home === endpoints[4]?.up) !== (b?.home === driveEndpoint(profile, s, 5)?.up))
      return `${labels[s]}拇指关节 5、6 必须从同一姿态出发，请分别选择抬起或放下`;
    if (s === "L" && a?.move_ms !== b?.move_ms) return "左手拇指两轴须使用同一到位时间";
  }
  return "";
}

type Props = { session: TrainingState; profile: Profile; close: () => void };
export function RigEditor({ session, profile, close }: Props) {
  const { sides, scope, label, saving, rightFour } = session;
  const missingSix = rightFour && !sixReady(profile);
  const [side, choose] = useState<Side>(sides[0] ?? "R");
  const [draft, setDraft] = useState<Draft>();
  const [expires, setDate] = useState("");
  const [checked, agree] = useState(false);
  const [message, warn] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    read<Rig>(
      `/api/training/rig?scope=${scope}${rightFour ? "&layout=BM4R2" : ""}`,
      controller.signal,
    )
      .then((data) => {
        if (controller.signal.aborted) return;
        if (data.layout && data.layout !== (rightFour ? "BM4R2" : "standard"))
          throw Error("台架配置与本次自检不匹配，请重新自检。");
        if (data.revision && data.revision !== profile.revision)
          throw Error("姿态标定已变化，请重新自检。");
        // The API keeps six physical slots. Inactive channels stay null even in older saved data.
        const values = (s: Side) =>
          Array.from({ length: 6 }, (_, i) =>
            driveSlots(s, rightFour).includes(i) ? (data[s]?.[i] ?? {}) : null,
          );
        setDraft(scope === "right" ? { R: values("R") } : { L: values("L"), R: values("R") });
        setDate(toLocal(data.expires));
      })
      .catch((ex) => {
        if (!controller.signal.aborted) warn(ex.message);
      });
    return () => controller.abort();
  }, [profile.revision, scope, rightFour]);

  function change(index: number, key: Field, text: string) {
    const value = text === "" ? undefined : Number(text);
    if (!draft || saving || !sides.includes(side)) return;
    const copied = draft[side]?.map((row) => row && { ...row });
    if (!copied) return;
    const row = copied[index];
    if (!row) return;
    row[key] = value;
    if (side === "L" && index >= 4) {
      const other = index === 4 ? 5 : 4;
      const paired = copied[other];
      if (paired && key === "move_ms") paired.move_ms = value;
      if (paired && key === "home") {
        const pose = value === profile[side]?.[index]?.up ? "up" : "down";
        paired.home =
          value === undefined ? undefined : (profile[side]?.[other]?.[pose] ?? undefined);
      }
    }
    warn("");
    agree(false);
    setDraft({ ...draft, [side]: copied });
  }

  async function save() {
    if (!draft || !checked || saving || missingSix) return;
    const issue = check(draft, profile, sides, rightFour);
    if (issue) {
      warn(issue);
      return;
    }
    const end = new Date(expires);
    if (!Number.isFinite(+end) || +end <= Date.now()) {
      warn("请设置未来的标定有效期。");
      return;
    }
    agree(false);
    const ok = await session.saveRig({
      ...draft,
      revision: profile.revision,
      expires: end.toISOString(),
      confirm: "verified-unworn-rig",
    });
    if (ok) close();
  }

  return (
    <section className="tw-rig">
      <div className="tw-line">
        <h3>
          {label}台架参数 · {rightFour ? "常规四轴" : "R17 TPF"}
        </h3>
        <button className="tw-link" type="button" disabled={saving} onClick={close}>
          <ArrowLeft size={16} />
          收起参数
        </button>
      </div>
      <div className="tw-info" data-safety="true">
        限无人固定台架，严禁用于人体。仅填写实测参数，读取和保存都不会驱动舵机。保存后须重新自检。
      </div>
      {!draft && !message && <p>正在读取台架参数…</p>}
      {draft && (
        <>
          <div className="tw-line">
            <div className="tw-choice">
              {sides.map((s) => (
                <button
                  key={s}
                  type="button"
                  disabled={saving}
                  aria-pressed={s === side}
                  onClick={() => choose(s)}
                >
                  {labels[s]}{" "}
                  {draft[s]?.filter((row) => row && fields.every((key) => row[key] != null)).length}
                  /{driveSlots(s, rightFour).length}
                </button>
              ))}
            </div>
            <label>
              标定有效期（本地时间）
              <input
                type="datetime-local"
                step="1"
                disabled={saving}
                value={expires}
                onChange={(e) => {
                  setDate(e.target.value);
                  agree(false);
                  warn("");
                }}
              />
            </label>
          </div>
          <p>
            {rightFour
              ? "右手配置 1、2、5、6 号。关节 5、6 独立标定，起点必须对应同一拇指姿态，速度及到位时间分别实测。未核实实物对应关系时禁止启用。"
              : "右手仅配置 1、2、5 号。"}
            {scope === "both" && "左手配置 1、2、5、6 号，左拇指两轴的起点姿态和到位时间同步更新。"}
            3、4 号只读。起点从标定姿态中选取。输出上限使用千分比（1–100‰），不代表指尖受力。
          </p>
          {missingSix && <p role="alert">R6 待标定。请先到设备标定分别记录 6 号抬起、放下位。</p>}
          <div className="tw-rig-scroll">
            <table aria-label={`${labels[side]}${driveSlots(side, rightFour).length} 轴台架参数`}>
              <thead>
                <tr>
                  <th>通道</th>
                  {fields.map((key) => (
                    <th key={key}>
                      {limits[key][0]}
                      <small>{limits[key][1]}</small>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {draft[side]?.map(
                  (motor, i) =>
                    motor && (
                      <tr key={named(side, i, rightFour)}>
                        <th scope="row">
                          {i + 1} · {driveName(side, i, rightFour)}
                        </th>
                        {fields.map((key) => {
                          const [label, unit, min, max] = limits[key];
                          const props = {
                            "aria-label": `${named(side, i, rightFour)}${label}（${unit}）`,
                            disabled: saving,
                            value: motor[key] ?? "",
                            title: `${label} ${min}–${max} ${unit}`,
                          };
                          return (
                            <td key={key}>
                              {key === "home" ? (
                                <select {...props} onChange={(e) => change(i, key, e.target.value)}>
                                  <option value="">选择</option>
                                  {(["up", "down"] as const).map((pose) => {
                                    const val = driveEndpoint(profile, side, i)?.[pose];
                                    return val != null ? (
                                      <option key={pose} value={val}>
                                        {pose === "up" ? "抬" : "落"} · {val}
                                      </option>
                                    ) : null;
                                  })}
                                </select>
                              ) : (
                                <input
                                  type="number"
                                  step={1}
                                  min={min}
                                  max={max}
                                  {...props}
                                  onChange={(e) => change(i, key, e.target.value)}
                                />
                              )}
                            </td>
                          );
                        })}
                      </tr>
                    ),
                )}
              </tbody>
            </table>
          </div>
          <div className="tw-line">
            <label className="tw-ack">
              <input
                type="checkbox"
                disabled={saving}
                checked={checked}
                onChange={(e) => agree(e.target.checked)}
              />
              已在无人固定台架独立验证{label}限位与参数，确认急停有效。
              {rightFour && "已核实 5、6 号独立端点与同一拇指抬落姿态的实物对应关系。"}
            </label>
            <button
              type="button"
              className="tw-btn tw-solid"
              disabled={!checked || saving || missingSix}
              onClick={() => void save()}
            >
              {saving ? <Check size={16} /> : <Save size={16} />}
              {saving ? "保存中…" : `保存${label}参数`}
            </button>
          </div>
        </>
      )}
      {message && (
        <div className="tw-info" role="alert">
          {message}
        </div>
      )}
    </section>
  );
}
