import { useCallback, useEffect, useRef, useState } from "react";

export type Scope = "right" | "both";
export const scopeNames = { right: "右手", both: "双手" } as const;
export type Side = "L" | "R";
const activeSides: Record<Scope, readonly Side[]> = { right: ["R"], both: ["L", "R"] };
export type Hands<T> = { R: T; L?: T };
export type Pose = "up" | "down";
export type Finger = "I" | "M" | "T";
// Practice and scoring identify the right thumb with R5. R6 is a separate rig endpoint.
export const axisNames: Record<Side, readonly string[]> = {
  L: ["食指", "中指", "无名指", "小指", "拇指上", "拇指下"],
  R: ["食指", "中指", "无名指", "小指", "拇指"],
};
export const groups: Record<Side, Record<Finger | "all", readonly number[]>> = {
  L: { I: [0], M: [1], T: [4, 5], all: [0, 1, 4, 5] },
  R: { I: [0], M: [1], T: [4], all: [0, 1, 4] },
};
export type Positions = Hands<(number | null)[]>;
export type Profile = Hands<(Record<Pose, number | null> | null)[]> & {
  layout?: "standard" | "BM4R2";
  rightSix?: Record<Pose, number | null> | null;
  revision: string;
  poseRevision?: string;
  ready: boolean;
  reason: string;
  driveReady: boolean;
  driveReason: string;
};
export type Selection = { song: string; bpm: number; start: number; end: number };
export type Action = { tMs: number; finger: `${Side}${Finger}`; action: Pose };
export type Posture = Partial<Record<Action["finger"], Pose | "unknown">>;
export const fingerIds = (side: Side) => [`${side}I`, `${side}M`, `${side}T`] as const;
type Window = { index: number; bar: number; startMs: number; durationMs: number };
export type Plan = {
  durationMs: number;
  segmented?: boolean;
  segmentCount?: number;
  notes: (Window & {
    mask: string;
    rest: boolean;
    rightTargets?: { R1: number; R2: number; R5: number; R6?: number | null };
  })[];
  actions: Action[];
  driveReady: boolean;
  driveReason: string;
};

export const requiresSegments = (rightFour: boolean, song: string) => rightFour && song === "star";

export function hasSegments(plan?: Plan) {
  return (
    plan?.segmented === true &&
    Number.isSafeInteger(plan.segmentCount) &&
    (plan.segmentCount ?? 0) > 0
  );
}

export const previewAxes = [
  { id: "R1", maskIndex: 2, name: "食指" },
  { id: "R2", maskIndex: 3, name: "中指" },
  { id: "R5", maskIndex: 5, name: "拇指" },
] as const;

export const rightLinkageAxes = [
  { ...previewAxes[0], index: 0 },
  { ...previewAxes[1], index: 1 },
  { ...previewAxes[2], index: 4, name: "拇指关节 5" },
  { id: "R6", index: 5, maskIndex: 5, name: "拇指关节 6" },
] as const;

export function driveSlots(side: Side, rightFour: boolean): readonly number[] {
  return side === "R" && rightFour ? rightLinkageAxes.map((axis) => axis.index) : groups[side].all;
}

export function driveName(side: Side, i: number, rightFour: boolean) {
  return side === "R" && rightFour && i >= 4 ? `拇指关节 ${i + 1}` : axisNames[side][i];
}

export function driveEndpoint(profile: Profile, side: Side, i: number) {
  return side === "R" && i === 5 ? profile.rightSix : profile[side]?.[i];
}

export function sixReady(profile?: Profile) {
  const axis = profile?.rightSix;
  return (
    axis != null &&
    axis.up !== axis.down &&
    [axis.up, axis.down].every((v) => v != null && Number.isInteger(v) && v >= 0 && v <= 4095)
  );
}

export function fourTargetsReady(plan: Plan | undefined, profile?: Profile) {
  if (!hasTargets(plan) || !profile?.ready || !sixReady(profile)) return false;
  return plan.notes.every(
    (n) =>
      n.rest ||
      rightLinkageAxes.every(({ id, index, maskIndex }) => {
        const pose = n.mask[maskIndex] === "1" ? "down" : "up";
        const target = n.rightTargets?.[id];
        return target != null && target === driveEndpoint(profile, "R", index)?.[pose];
      }),
  );
}

export function hasTargets(plan?: Plan): plan is Plan {
  return (
    !!plan &&
    Number.isFinite(plan.durationMs) &&
    plan.durationMs > 0 &&
    plan.notes.some((n) => !n.rest) &&
    plan.notes.every(
      (n) =>
        n.rest ||
        previewAxes.every(({ id, maskIndex }) => {
          const value = n.rightTargets?.[id];
          return (
            value != null &&
            Number.isInteger(value) &&
            value >= 0 &&
            value <= 4095 &&
            (n.mask[maskIndex] === "0" || n.mask[maskIndex] === "1")
          );
        }),
    )
  );
}

// A silent, browser-only fingering preview does not require complete motor targets.
// Keep this separate from fourTargetsReady, which is required to start hardware.
export function canShowFingering(plan?: Plan): plan is Plan {
  return (
    !!plan &&
    Number.isFinite(plan.durationMs) &&
    plan.durationMs > 0 &&
    plan.notes.some((n) => !n.rest) &&
    plan.notes.every((n) => /^[01]{6}$/.test(n.mask))
  );
}
export type Summary = Selection & {
  id: string;
  scope: Scope;
  source: "demo" | "wifi";
  created: string;
  pending?: boolean;
  score: number | null;
  accuracy: number | null;
  timing: number | null;
  hold: number | null;
  coverage: number;
  reason: string;
  missed: number;
  extra: number;
};
export type Report = Summary & {
  reviewed?: boolean;
  perFinger?: Partial<
    Record<
      Action["finger"],
      Pick<Summary, "score" | "accuracy" | "timing" | "hold" | "coverage" | "missed" | "extra"> & {
        matched: number;
      }
    >
  >;
  fingerCoverage?: Partial<Record<Action["finger"], number>>;
  sampling?: Partial<
    Record<
      Side,
      {
        measuredHz?: number;
        received: number;
        dropped: number;
        maxIntervalMs?: number;
        clockUncertaintyMs: number;
      }
    >
  >;
  expected: Action[];
  actual: Action[];
  notes: (Window & {
    accuracy: number | null;
    feedback: string;
    rest: boolean;
    actualIndexes?: number[];
    offsetMs?: number;
    hold: number | null;
    coverage: number;
  })[];
};
type Request =
  | { op: "inspect" | "monitor" }
  | { op: "calibrate"; side: Side; pose: Pose; finger: Finger | "all" }
  | { op: "calibrate"; side: "R"; pose: Pose; finger: "T6" }
  | (Selection &
      (
        | { op: "record" | "collect" | "demo" }
        | { op: "drive"; layout?: never; confirm: "unworn-right-TPF" | "unworn-TPF" }
        | { op: "drive"; layout: "BM4R2"; confirm: "unworn-right-four-TPF" }
      ));
type SegmentFeedback = { confirmed: number; total: number; maxError: number };
export function feedbackText({ confirmed, total, maxError }: SegmentFeedback) {
  return `回读通过 ${confirmed}/${total} 轴段 · 已确认点最大偏差 ${confirmed ? `${maxError} 步` : "—"}`;
}
type Frame = {
  positions: Positions;
  posture?: Posture;
  count: number;
  elapsedMs: number;
  feedback?: SegmentFeedback;
};
type Firmware = Hands<{ version: string; required: string; compatible: boolean }>;
export type ServoDiagnostics = {
  locked: boolean;
  axes: {
    id: string;
    volts: number;
    temperature: number;
    minimumOutput: number;
    currentLimit: number;
    protection: boolean;
  }[];
};
type BenchCheck = {
  startReady: boolean;
  reason: string;
  diagnostics?: ServoDiagnostics;
  axes: {
    id: string;
    position: number;
    up: number | null;
    down: number | null;
    span: number | null;
    crossesZero: boolean;
    outside: number | null;
    home: number | null;
    tolerance: number | null;
    atHome: boolean | null;
  }[];
};
type Inspection = {
  scope: Scope;
  revision: string;
  layout?: Profile["layout"];
  firmware?: Firmware;
  benchCheck?: BenchCheck;
  rightDiagnostics?: ServoDiagnostics;
};

// A read-only session can change positions without changing the paired boards or calibration.
function forgetStart(current?: Inspection) {
  return current?.benchCheck ? { ...current, benchCheck: undefined } : current;
}

function checkedAxes(sides: readonly Side[], rightFour: boolean, check?: BenchCheck) {
  if (!check || !Array.isArray(check.axes)) return undefined;
  const axes = sides.flatMap((side) =>
    driveSlots(side, rightFour).map((i) =>
      check.axes.find((axis) => axis.id === `${side}${i + 1}`),
    ),
  );
  const complete = axes.every(
    (axis) => axis?.atHome === true && axis.home != null && axis.tolerance != null,
  );
  return {
    ...check,
    startReady: check.startReady === true && complete,
    axes: axes.filter((axis) => axis != null),
  };
}
function firmwareFor(side: Side, firmware?: Firmware, rightFour = false) {
  const board = firmware?.[side];
  const version = typeof board?.version === "string" ? board.version.trim() : "";
  const required = typeof board?.required === "string" ? board.required.trim() : "";
  // BM6R uses the existing BM4R2 layout only for the regular right-hand rig.
  const fourAxis = side === "R" && (version === "BM4R2" || version === "BM6R");
  const compatible =
    (version !== "BM6L" || side === "L") &&
    (version !== "BM6R" || side === "R") &&
    (side !== "R" || fourAxis === rightFour) &&
    board?.compatible === true &&
    !!version &&
    version === required;
  return { side, version, required, compatible, fourAxis };
}
export type Motion = { finger: Action["finger"]; upMs: number[]; downMs: number[] };
type Message =
  | { op: "preparing" }
  | { op: "ready"; prerollMs: number; durationMs: number }
  | ({ op: "frame" } & Frame)
  | {
      op: "status";
      positions: Positions;
      profile: Profile;
      posture?: Posture;
      firmware?: Firmware;
      benchCheck?: BenchCheck;
    }
  | {
      op: "stopped" | "fault" | "complete";
      detail: string;
      report?: Report;
      rawId?: string;
      motion?: Motion[];
      actions?: Action[];
      poseRevision?: string;
    };
export type Snapshot = { profile: Profile; history: Summary[] };

export const recordUrl = (id: string) => `/api/training/records/${encodeURIComponent(id)}`;

export async function read<T>(url: string, signal: AbortSignal, data?: object | null): Promise<T> {
  const response = await fetch(url, {
    signal,
    cache: "no-store",
    method: data === undefined ? "GET" : "POST",
    ...(data
      ? {
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(data),
        }
      : {}),
  });
  const body = await response.json().catch(() => null);
  if (!response.ok || !body)
    throw new Error(
      typeof body?.detail === "string" ? body.detail : "无法读取 Wi-Fi 训练数据，请检查本机服务。",
    );
  return body;
}

type Run = ({ op: Request["op"] } | { op: "preview"; plan: Plan }) & {
  stopping: boolean;
  origin?: number;
  duration?: number;
  frame?: Frame;
  previousRight?: Positions["R"];
};
type Notice = { error: boolean; text: string };
export function useTraining(scope: Scope, initialLayout?: Profile["layout"]) {
  const label = scopeNames[scope];
  const sides = activeSides[scope];
  // Choose which saved calibration to read. Only a live status can establish an inspection.
  const profileLayout = useRef<Profile["layout"]>(scope === "right" ? initialLayout : undefined);
  const channels = sides.reduce((n, side) => n + axisNames[side].length, 0);
  const [run, setRun] = useState<Run | null>(null);
  const [positions, setPositions] = useState<Positions>();
  const [snapshot, setSnapshot] = useState<{ posture: Posture; revision: string }>();
  const [profile, setProfile] = useState<Profile>();
  const [history, setHistory] = useState<Summary[]>([]);
  const [notice, setNotice] = useState<Notice>();
  const [report, showReport] = useState<Report>();
  const [saving, setSaving] = useState(false);
  const [evaluating, setEvaluating] = useState<string>();
  const evaluation = useRef<AbortController | undefined>(undefined);
  // Legacy status responses permit read-only sessions but never authorize a drive.
  const [inspection, setInspection] = useState<Inspection>();
  const checked =
    inspection?.scope === scope &&
    inspection.revision === (profile?.poseRevision ?? profile?.revision);
  const rightFour = scope === "right" && profile?.layout === "BM4R2";
  const firmware = checked
    ? sides.map((side) => firmwareFor(side, inspection.firmware, rightFour))
    : [];
  const fourAxis = firmware.some((board) => board.fourAxis);
  const firmwareReady = checked && firmware.every((board) => board.compatible);
  const benchCheck = checked ? inspection.benchCheck : undefined;
  // A successful read of a locked board is not a successful drive check.
  // Keep that distinction when a passive recording invalidates the start pose.
  const controllerLocked = checked && inspection?.rightDiagnostics?.locked === true;
  const driveChecked =
    !controllerLocked &&
    firmwareReady &&
    benchCheck?.startReady === true &&
    inspection?.layout === profile?.layout &&
    (!rightFour || (fourAxis && sixReady(profile) && !!profile?.revision));
  const [rawId, setRawId] = useState<string>();
  const [monitor, setMonitor] = useState<{
    revision: string;
    motion?: Motion[];
    actions?: Action[];
  }>();
  const fetching = useRef<AbortController | undefined>(undefined);
  const live = useRef<{ stop: () => void; dispose: () => void } | null>(null);
  const stop = useCallback(() => live.current?.stop(), []);
  const clear = () => setNotice(undefined);
  const error = (text: string) => setNotice({ error: true, text });
  function setReport(value?: Report) {
    if (value && value.scope !== scope) {
      error("训练记录与所选设备不匹配，请刷新后重试。");
      return;
    }
    showReport(value);
  }

  const reload = useCallback(() => {
    fetching.current?.abort();
    const controller = new AbortController();
    fetching.current = controller;
    const layout = scope === "right" && profileLayout.current === "BM4R2" ? "&layout=BM4R2" : "";
    read<Snapshot>(`/api/training/profile?scope=${scope}${layout}`, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setProfile(data.profile);
          const revision = data.profile.poseRevision ?? data.profile.revision;
          setInspection((current) =>
            current?.scope === scope &&
            current.revision === revision &&
            current.layout === data.profile.layout
              ? forgetStart(current)
              : undefined,
          );
          setHistory(data.history.filter((item) => item.scope === scope));
        }
      })
      .catch((ex) => {
        if (!controller.signal.aborted) setNotice({ error: true, text: ex.message });
      });
  }, [scope]);

  useEffect(() => {
    reload();
    return () => fetching.current?.abort();
  }, [reload]);

  useEffect(() => {
    const leave = () => {
      setInspection(forgetStart);
      stop();
    };
    const hidden = () => {
      if (document.hidden) leave();
    };
    document.addEventListener("visibilitychange", hidden);
    window.addEventListener("pagehide", leave);
    return () => {
      document.removeEventListener("visibilitychange", hidden);
      window.removeEventListener("pagehide", leave);
      evaluation.current?.abort();
      live.current?.dispose();
    };
  }, [stop]);

  async function saveRig(body: object) {
    if (saving || live.current || evaluation.current) return false;
    fetching.current?.abort();
    setSaving(true);
    invalidate();
    try {
      const { profile } = await read<{ profile: Profile }>(
        "/api/training/rig",
        AbortSignal.timeout(15000),
        { ...body, scope, ...(rightFour ? { layout: "BM4R2" } : {}) },
      );
      setProfile(profile);
      setNotice({ error: false, text: `已保存${label}台架参数。请重新自检，保存不会启动助力。` });
      return true;
    } catch (ex) {
      error((ex as Error).message);
      return false;
    } finally {
      setSaving(false);
    }
  }
  function invalidate() {
    setInspection(undefined);
    setPositions(undefined);
    setSnapshot(undefined);
    clear();
  }
  async function evaluate(item: Summary) {
    if (
      !item.pending ||
      item.scope !== scope ||
      item.source !== "wifi" ||
      !profile?.ready ||
      evaluation.current ||
      live.current
    )
      return;
    if (
      !window.confirm(
        `请确认当前标定与本次采集使用相同的手型、连杆装配和${label}设备。确定保存本次补评分数？`,
      )
    )
      return;
    const control = new AbortController();
    evaluation.current = control;
    setEvaluating(item.id);
    clear();
    try {
      const scored = await read<Report>(
        `${recordUrl(item.id)}/evaluate`,
        AbortSignal.any([control.signal, AbortSignal.timeout(30000)]),
        null,
      );
      if (control.signal.aborted) return;
      if (scored.pending || scored.id !== item.id)
        throw new Error("补评结果异常，请刷新训练记录。");
      setReport(scored);
    } catch (ex) {
      if (!control.signal.aborted) error((ex as Error).message);
    } finally {
      if (!control.signal.aborted) {
        evaluation.current = undefined;
        setEvaluating(undefined);
        reload();
      }
    }
  }

  // Local preview owns the same exclusive slot as a live session, without creating a socket.
  function preview(plan: Plan) {
    if (
      scope !== "right" ||
      !canShowFingering(plan) ||
      saving ||
      live.current ||
      evaluation.current ||
      document.hidden
    )
      return;
    clear();
    const origin = performance.now();
    const timer = window.setTimeout(() => finish("预演结束"), plan.durationMs);
    function finish(message: string) {
      clearTimeout(timer);
      live.current = null;
      setRun(null);
      setNotice({ error: false, text: `${message}。本次仅预演目标动作，未连接设备，未评分。` });
    }
    live.current = {
      stop: () => finish("已停止预演"),
      dispose: () => clearTimeout(timer),
    };
    setRun({ op: "preview", plan, origin, duration: plan.durationMs, stopping: false });
  }

  // The selected plan stays local. Segment preparation and all commands belong to the server.
  function begin(request: Request, drivePlan?: Plan) {
    if (saving || live.current || evaluation.current || document.hidden) return;
    if (request.op !== "inspect" && request.op !== "demo" && !checked) return;
    if (request.op === "calibrate" && !sides.includes(request.side)) return;
    if (request.op === "calibrate" && request.finger === "T6" && (scope !== "right" || !fourAxis))
      return;
    const segmentedDrive = request.op === "drive" && requiresSegments(rightFour, request.song);
    if (
      request.op === "drive" &&
      (!driveChecked ||
        !drivePlan?.driveReady ||
        (rightFour && !fourTargetsReady(drivePlan, profile)) ||
        (segmentedDrive && !hasSegments(drivePlan)) ||
        !profile?.ready ||
        !profile?.driveReady ||
        request.layout !== (rightFour ? "BM4R2" : undefined) ||
        request.confirm !==
          (rightFour
            ? "unworn-right-four-TPF"
            : scope === "right"
              ? "unworn-right-TPF"
              : "unworn-TPF"))
    )
      return;
    if (request.op === "collect" && (!checked || !profile || profile.ready)) return;
    const op = request.op;
    const drive = op === "drive";
    const oneShot = op === "inspect" || op === "calibrate";
    const warn = drive ? " 无法确认卸力时，请立即物理断电。" : "";
    clear();
    if (oneShot || drive) setInspection(undefined);
    else if (op !== "demo") setInspection(forgetStart);
    if (op !== "demo") {
      setPositions(undefined);
      setSnapshot(undefined);
    }
    if (op === "monitor" || op === "record" || op === "collect" || op === "calibrate") {
      setRawId(undefined);
      setMonitor(undefined);
    }
    setReport(undefined);
    let socket: WebSocket;
    try {
      socket = new WebSocket("/ws/training");
    } catch {
      if (op !== "demo") invalidate();
      error("无法打开本机训练连接。");
      return;
    }
    let stopping = false,
      finished = false;
    let last = performance.now();
    let started = false;
    let lastFeedback: SegmentFeedback | undefined;
    function send(data: { op: "pulse" | "stop" } | Request) {
      socket.send(JSON.stringify({ ...data, scope }));
    }
    function release() {
      if (finished) return;
      finished = true;
      live.current = null;
      clearInterval(timer);
      socket.close();
    }
    function fail(detail: string) {
      if (finished) return;
      if (socket.readyState === WebSocket.OPEN) send({ op: "stop" });
      release();
      setRun(null);
      if (op !== "demo") invalidate();
      error(detail + warn);
    }
    function cancel() {
      if (finished || stopping) return;
      stopping = true;
      last = performance.now();
      if (socket.readyState === WebSocket.CONNECTING) {
        release();
        setRun(null);
        setNotice({ text: "已取消连接。", error: false });
        return;
      }
      setRun((s) => (s ? { ...s, stopping: true } : null));
      if (socket.readyState === WebSocket.OPEN) send({ op: "stop" });
    }
    const timer = window.setInterval(() => {
      if (finished) return;
      if (performance.now() - last > (stopping ? 6000 : started ? 4000 : 15000)) {
        fail(stopping ? "停止请求超时。" : "设备反馈超时，请重新自检。");
        return;
      }
      if (socket.readyState === WebSocket.OPEN && !stopping && !oneShot) send({ op: "pulse" });
    }, 200);
    live.current = {
      stop: cancel,
      dispose: () => {
        cancel();
        release();
      },
    };
    setRun({ op, stopping: false });
    socket.onopen = () => {
      if (stopping || finished || document.hidden) {
        cancel();
        return;
      }
      send(request);
    };
    socket.onerror = () => fail("无法连接本机训练服务。");
    socket.onclose = () => fail("训练连接意外中断。");
    socket.onmessage = (event) => {
      if (finished) return;
      if (!stopping) last = performance.now();
      try {
        const msg: Message = JSON.parse(event.data);
        switch (msg.op) {
          case "preparing":
            return;
          case "ready": {
            if (stopping) return;
            started = true;
            setRun({ op, stopping: false, origin: last + msg.prerollMs, duration: msg.durationMs });
            return;
          }
          case "frame": {
            if (stopping) return;
            const now = last;
            if (segmentedDrive && msg.feedback) lastFeedback = msg.feedback;
            const frame = lastFeedback ? { ...msg, feedback: lastFeedback } : msg;
            setRun((s) =>
              s
                ? {
                    ...s,
                    frame,
                    origin: Math.min(s.origin ?? Infinity, now - msg.elapsedMs),
                    previousRight: fourAxis && op === "monitor" ? s.frame?.positions.R : undefined,
                  }
                : null,
            );
            if (op !== "demo") setPositions(msg.positions);
            return;
          }
          case "fault":
            fail(msg.detail);
            return;
          case "status":
            if (stopping) break;
            if (
              !oneShot ||
              sides.some(
                (s) =>
                  (msg.positions[s]?.length ?? 0) < axisNames[s].length ||
                  (msg.profile[s]?.length ?? 0) < axisNames[s].length,
              ) ||
              (scope === "right" && (msg.positions.L || msg.profile.L))
            ) {
              fail("设备自检结果与所选范围不符，请确认固件和服务版本。");
              return;
            }
            fetching.current?.abort();
            profileLayout.current = msg.profile.layout;
            setProfile(msg.profile);
            setInspection({
              scope,
              revision: msg.profile.poseRevision ?? msg.profile.revision,
              layout: msg.profile.layout,
              firmware: msg.firmware,
              benchCheck: checkedAxes(
                sides,
                scope === "right" && msg.profile.layout === "BM4R2",
                msg.benchCheck,
              ),
              rightDiagnostics: msg.benchCheck?.diagnostics,
            });
            setPositions(msg.positions);
            if (msg.profile.ready && msg.posture) {
              setSnapshot({ posture: msg.posture, revision: msg.profile.revision });
            }
            if (op === "calibrate") {
              const { side, finger, pose } = request;
              if (finger === "T6") {
                const saved = msg.profile.rightSix?.[pose];
                if (saved == null || !Number.isInteger(saved) || saved < 0 || saved > 4095) {
                  error("未收到 6 号独立参考读数，请重新自检核对。");
                } else {
                  setNotice({
                    error: false,
                    text: `已保存右手 6 号独立${pose === "up" ? "抬起" : "放下"}位 · ${saved} 步。仅记录，未驱动。`,
                  });
                }
                break;
              }
              const name = { I: "食指", M: "中指", T: "拇指", all: "三指" }[finger];
              const saved = groups[side][finger]
                .map((i) => `${side}${i + 1} · ${msg.profile[side]?.[i]?.[pose] ?? "—"} 步`)
                .join("，");
              setNotice({
                error: false,
                text: `已保存端点 · ${side === "L" ? "左手" : "右手"}${name}${pose === "up" ? "抬起" : "放下"}位（${saved}）。仅记录，未驱动。`,
              });
            } else {
              setNotice({
                error: false,
                text: `${label}已读取 ${channels + Number(firmwareFor("R", msg.firmware).fourAxis)} 路卸力位置。`,
              });
            }
            break;
          case "stopped":
          case "complete":
            if (msg.rawId) setRawId(msg.rawId);
            if (
              op === "monitor" &&
              msg.poseRevision &&
              msg.poseRevision === profile?.poseRevision &&
              (msg.motion || msg.actions)
            ) {
              const actions = msg.actions
                ?.filter((a) => scope === "both" || a.finger.startsWith("R"))
                .sort((a, b) => a.tMs - b.tMs);
              setMonitor({ revision: msg.poseRevision, motion: msg.motion, actions });
            }
            if (msg.report) {
              setReport(msg.report);
              if (msg.report.source === "wifi") reload();
            }
            if (msg.detail && !msg.report) {
              const note = lastFeedback ? ` 末次${feedbackText(lastFeedback)}。` : "";
              setNotice({ text: msg.detail + note, error: false });
            }
            break;
          default:
            fail("训练服务响应无法识别。");
            return;
        }
        release();
        setRun(null);
      } catch {
        fail("训练数据格式异常。");
      }
    };
  }
  return {
    scope,
    label,
    sides,
    channels: channels + Number(fourAxis),
    fourAxis,
    rightFour,
    rightDiagnostics: fourAxis ? inspection?.rightDiagnostics : undefined,
    saving,
    saveRig,
    invalidate,
    evaluate,
    evaluating,
    begin,
    preview,
    run,
    stop,
    notice,
    clear,
    error,
    checked,
    firmware,
    firmwareReady,
    controllerLocked,
    benchCheck,
    driveChecked,
    profile,
    positions,
    posture: snapshot && snapshot.revision === profile?.revision ? snapshot.posture : undefined,
    history,
    report,
    setReport,
    rawId,
    monitor: monitor?.revision === profile?.poseRevision ? monitor : undefined,
    reload,
  };
}
export type TrainingState = ReturnType<typeof useTraining>;
