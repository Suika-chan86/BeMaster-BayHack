import { useCallback, useEffect, useRef, useState } from "react";
import { fingeringVersion, type Note, type Range, shapes } from "./music";

type Mode = "simulation" | "bench";
type Phase = "idle" | "checking" | "ready" | "preparing" | "playing" | "stopping" | "fault";
type Draft = {
  revision: string;
  joints: { id: number; home: number | null; down: number | null; up: number | null }[];
};
type State = {
  homing: boolean;
  draft: Draft | null;
  mode: Mode;
  phase: Phase;
  detail: string;
  positions: number[] | null;
  calibration: string | null;
};
const initial: State = {
  homing: false,
  draft: null,
  mode: "simulation",
  phase: "idle",
  detail: "",
  positions: null,
  calibration: null,
};

export function holeTimeline(notes: Note[], end: number) {
  const targets: string[] = [];
  for (const note of notes) {
    if (note.start >= end) break;
    const mask = shapes[note.fingering];
    if (!mask || note.start !== targets.length) throw new Error("指法缺失或谱面不连续");
    for (let i = 0; i < note.beats && targets.length < end; i++) targets.push(mask);
  }
  if (targets.length !== end) throw new Error("谱面时长不符");
  return targets;
}

type Sync = {
  start: (preroll: number) => () => number;
  abort: () => void;
};

export function useHand() {
  const [state, set] = useState<State>(initial);
  const [inspection, remember] = useState<{ ticket: string; expires: number } | null>(null);
  useEffect(() => {
    if (!inspection) return;
    const timer = window.setTimeout(
      () => remember(null),
      Math.max(0, inspection.expires - performance.now()),
    );
    return () => window.clearTimeout(timer);
  }, [inspection]);
  const canHome = !!inspection && (state.phase === "idle" || state.phase === "ready");
  const link = useRef<{ stop: () => void } | null>(null);
  const stop = useCallback(() => link.current?.stop(), []);
  useEffect(() => () => stop(), [stop]);

  function connect(request: object, sync?: Sync) {
    const homing = "op" in request && request.op === "home600";
    if (link.current || import.meta.env.MODE === "pages") throw new Error("设备正忙或服务不可用");
    remember(null);
    const socket = new WebSocket("/ws/hand");
    let elapsed: (() => number) | undefined;
    let timer = 0;
    let stopped = false;
    let finished = false;
    let last = performance.now();
    set((s) => ({
      ...s,
      homing,
      phase: sync ? "preparing" : "checking",
      detail: homing ? "正在复核六轴位置和硬件限位" : sync ? "正在复核六轴起点" : "正在读取设备",
    }));
    const send = (msg: object) => socket.send(JSON.stringify(msg));
    function done() {
      finished = true;
      clearInterval(timer);
      link.current = null;
      socket.close();
    }
    function fail(detail: string) {
      if (finished) return;
      done();
      set((s) => ({
        ...s,
        phase: "fault",
        homing: false,
        detail: homing ? `${detail}。如未确认卸力，请立即切断动力。` : detail,
        calibration: null,
        positions: null,
      }));
      sync?.abort();
    }
    function pulse() {
      if (socket.readyState === WebSocket.OPEN && sync && !stopped)
        send({ op: "pulse", elapsed: elapsed?.() ?? null });
    }
    link.current = {
      stop() {
        if (!sync || stopped || finished) return;
        stopped = true;
        last = performance.now();
        set((s) => ({ ...s, phase: "stopping", detail: "正在确认六轴卸力" }));
        if (socket.readyState === WebSocket.OPEN) send({ op: "stop" });
        else if (socket.readyState === WebSocket.CONNECTING) {
          done();
          set((s) => ({
            ...s,
            phase: s.calibration ? "ready" : "idle",
            homing: false,
            detail: "已取消连接",
          }));
        }
      },
    };
    timer = window.setInterval(() => {
      if (performance.now() - last > (stopped ? 5000 : elapsed ? (homing ? 3000 : 1500) : 10000)) {
        fail("台架通信超时，请检查并切断动力");
        return;
      }
      pulse();
    }, 100);
    socket.onopen = () => {
      if (!finished) send(request);
    };
    socket.onclose = () => fail("本地台架连接中断，请检查设备和本地服务");
    socket.onmessage = (event) => {
      if (finished) return;
      last = performance.now();
      try {
        const msg = JSON.parse(event.data);
        switch (msg.op) {
          case "inspected": {
            done();
            if (msg.homeTicket && msg.homeSeconds > 0)
              remember({
                ticket: msg.homeTicket,
                expires: performance.now() + msg.homeSeconds * 1000,
              });
            const match = msg.fingering === fingeringVersion;
            const valid = match && msg.calibration;
            set((s) => ({
              ...s,
              phase: valid ? "ready" : "idle",
              mode: valid ? s.mode : "simulation",
              draft: msg.draft ?? null,
              positions: msg.positions,
              calibration: valid ? msg.calibration : null,
              detail: msg.calibration && !match ? "指法表不匹配，请核对台架标定" : msg.detail,
            }));
            return;
          }
          case "homeRejected":
            done();
            set((s) => ({
              ...s,
              homing: false,
              phase: "idle",
              mode: "simulation",
              calibration: null,
              detail: msg.detail,
            }));
            return;
          case "captureError":
            done();
            set((s) => ({ ...s, phase: "idle", detail: msg.detail, positions: null }));
            return;
          case "reset":
            done();
            set({ ...initial, detail: "已清除故障，请重新检查台架" });
            return;
          case "ready":
            if (stopped) return;
            if (!sync || elapsed) throw new Error("会话状态异常");
            elapsed = sync.start(msg.preroll);
            pulse();
            set((s) => ({
              ...s,
              phase: "playing",
              detail: homing
                ? "已通过起点复核，正在低速分段回位"
                : "正在联动，请保持台架可随时断电",
            }));
            return;
          case "feedback":
            if (!stopped) set((s) => ({ ...s, positions: msg.positions }));
            return;
          case "released":
            done();
            if (homing) {
              set((s) => ({
                ...s,
                mode: "simulation",
                phase: "idle",
                homing: false,
                calibration: null,
                positions: msg.positions ?? null,
                detail: msg.homed
                  ? "六轴已回到 600 步，已卸力并复核（容差 ±4 步）。未更改演奏标定。"
                  : "回位已停止，未确认到位。请重新读取设备。",
              }));
              return;
            }
            set((s) => ({ ...s, phase: "ready", detail: "已确认六轴卸力，重启前请核对初始位" }));
            return;
          default:
            fail(msg.detail ?? "设备回复无效");
        }
      } catch (error) {
        fail(error instanceof Error ? error.message : "联动失败");
      }
    };
  }

  function home600() {
    if (!canHome || !inspection || link.current || document.hidden) return;
    if (
      !window.confirm(
        "确认恢复初始位置？将真实驱动 1–6 号舵机到绝对 600 步。仅限六轴连杆及负载已完全拆除、台架固定、无人接触且可随时断电。",
      )
    )
      return;
    if (document.hidden || performance.now() >= inspection.expires) {
      remember(null);
      set((s) => ({ ...s, detail: "请重新读取设备后再确认回位" }));
      return;
    }
    connect(
      { op: "home600", confirm: "all-six-detached-unloaded", ticket: inspection.ticket },
      benchClock(),
    );
  }

  function benchClock(): Sync {
    return {
      start(preroll) {
        const origin = performance.now() / 1000 + preroll;
        return () => performance.now() / 1000 - origin;
      },
      abort: stop,
    };
  }

  function cycle(finger: string, name: string) {
    if (state.mode !== "bench" || state.phase !== "ready" || !state.calibration || link.current)
      return;
    if (
      !window.confirm(
        `单次测试右手${name}？六轴将上力，仅此指往返一次。确认无人佩戴，陶笛已另行固定，行程、限位和独立断电开关均已核对。`,
      )
    )
      return;
    if (document.hidden) return;
    connect(
      { op: "cycle", finger, confirm: "unworn-TPF-fixture", calibration: state.calibration },
      benchClock(),
    );
  }

  function prepare(
    song: string,
    notes: Note[],
    start: number,
    length: number,
    loop: Range | null,
    bpm: number,
    sync: Sync,
  ) {
    if (state.phase !== "ready" || !state.calibration || link.current)
      throw new Error("请先在设备状态中检查台架，等待停止完成");
    connect(
      {
        op: "prepare",
        song,
        confirm: "unworn-TPF",
        calibration: state.calibration,
        fingering: fingeringVersion,
        bpm,
        shapes: holeTimeline(notes, loop?.to ?? length),
        start,
        repeat: loop?.from ?? null,
      },
      sync,
    );
  }

  return {
    ...state,
    canHome,
    home600,
    calibrated: !!state.calibration,
    stop,
    prepare,
    cycle,
    choose: (mode: Mode) =>
      set((s) => (mode === "simulation" || s.calibration ? { ...s, mode } : s)),
    capture: (finger: string, action: "homeDown" | "homeUp" | "other") => {
      if (!state.draft || state.phase !== "idle" || link.current) return;
      connect({ op: "capture", revision: state.draft.revision, finger, action });
    },
    inspect: () => connect({ op: "inspect" }),
    reset: () => connect({ op: "reset", powerOff: true }),
  };
}
