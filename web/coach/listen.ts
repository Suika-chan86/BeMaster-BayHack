import { z } from "zod";
import { type Intent, interpret } from "./intents";
import processor from "./pcm.js?url&no-inline";
import { Turn } from "./realtime";

const local =
  import.meta.env.MODE !== "pages" &&
  ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
const result = /* @__PURE__ */ createResultSchema();
function createResultSchema() {
  return z.object({ intent: z.string(), text: z.string().max(64) });
}
const limit = 16000 * 6;

export async function readiness(signal: AbortSignal) {
  if (!local) throw new Error("请在本机练习室使用语音输入。");
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode)
    throw new Error("浏览器不支持本机录音。");
  const response = await fetch("/api/coach/status", {
    signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]),
  });
  if (!response.ok) throw new Error("无法连接本机服务");
  return z.object({ available: z.boolean(), mapReady: z.boolean() }).parse(await response.json());
}

type Hooks = {
  connecting: () => void;
  permission: () => void;
  recording: (finish: () => void) => void;
  waiting: () => void;
  volume: (energy: number) => void;
};

export async function listen(
  signal: AbortSignal,
  cloud: boolean,
  hooks: Hooks,
): Promise<{ intent: Intent; text: string }> {
  if (!local) throw new Error("请在本机练习室使用语音输入。");
  const ctx = new AudioContext({ sampleRate: 16000 });
  let turn: Turn | undefined;
  let stream: MediaStream | undefined;
  let node: AudioWorkletNode | undefined;
  let timer = 0;
  let finish: (() => void) | undefined;
  const samples = new Int16Array(limit);
  let used = 0;
  let loud = 0;
  let quiet = 0;
  const release = () => {
    window.clearTimeout(timer);
    for (const track of stream?.getTracks() ?? []) track.stop();
    node?.disconnect();
    if (ctx.state !== "closed") void ctx.close();
    finish?.();
  };
  try {
    signal.addEventListener("abort", release, { once: true });
    try {
      await ctx.resume();
      await ctx.audioWorklet.addModule(processor);
      signal.throwIfAborted();
      if (cloud) {
        hooks.connecting();
        turn = new Turn(signal, release);
        await turn.ready();
        signal.throwIfAborted();
      }
      hooks.permission();
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
        video: false,
      });
      signal.throwIfAborted();
      node = new AudioWorkletNode(ctx, "coach-pcm");
      const input = ctx.createMediaStreamSource(stream);
      input.connect(node).connect(ctx.destination);
      const port = node.port;
      await new Promise<void>((resolve) => {
        finish = resolve;
        timer = window.setTimeout(resolve, 6000);
        hooks.recording(resolve);
        port.onmessage = ({ data: block }: MessageEvent<Int16Array>) => {
          const part = block.subarray(0, limit - used);
          samples.set(part, used);
          used += part.length;
          const rms =
            Math.sqrt(part.reduce((sum, value) => sum + value * value, 0) / part.length) / 32768;
          hooks.volume(Math.min(1, rms * 10));
          if (rms > 0.012) {
            loud += part.length;
            quiet = 0;
          } else quiet += part.length;
          if (loud >= 1024) turn?.push(samples, used);
          if (used >= limit || (loud >= 2400 && quiet >= 14400)) resolve();
        };
      });
      port.onmessage = null;
    } finally {
      signal.removeEventListener("abort", release);
      release();
    }
    signal.throwIfAborted();
    if (used < 1600 || loud < 1024) return { intent: "clarify", text: "" };
    hooks.waiting();
    if (turn) {
      const data = result.parse(await turn.result(samples, used));
      return verified(data);
    }
    const response = await fetch("/api/coach/recognize", {
      method: "POST",
      body: samples.buffer.slice(0, used * 2),
      headers: { "Content-Type": "audio/pcm" },
      signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]),
      redirect: "error",
    });
    if (!response.ok) throw new Error("识别暂时不可用");
    const data = result.parse(await response.json());
    return verified(data);
  } finally {
    turn?.close();
  }
}

function verified(data: z.infer<typeof result>): { intent: Intent; text: string } {
  const intent = interpret(data.text);
  return data.intent === intent ? { intent, text: data.text } : { intent: "clarify", text: "" };
}
