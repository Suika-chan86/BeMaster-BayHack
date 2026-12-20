import {
  ArrowUp,
  AudioLines,
  LoaderCircle,
  Mic,
  MicOff,
  ShieldCheck,
  Square,
  Volume2,
  VolumeX,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { type Practice, useLocal } from "../usePractice";
import { applyIntent, type Intent, interpret } from "./intents";
import { listen, readiness } from "./listen";

type Phase = "idle" | "connecting" | "permission" | "listening" | "waiting";

const textOnly = import.meta.env.MODE === "pages";
export const coachLabel = textOnly ? "练习教练" : "语音教练";

function localVoice() {
  return window.speechSynthesis
    ?.getVoices()
    .find((v) => v.localService && /^zh[-_](?:CN|Hans)/i.test(v.lang));
}

export function Coach({
  p,
  hints,
  setHints,
  close,
}: {
  p: Practice;
  hints: boolean;
  setHints: (visible: boolean) => void;
  close: () => void;
}) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [status, setStatus] = useState<Awaited<ReturnType<typeof readiness>>>();
  const cloud = status?.mapReady === true;
  const available = cloud || status?.available;
  const [value, setValue] = useState("");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [speak, readAloud] = useLocal("coach.speak", true);
  const [voice, setVoice] = useState(localVoice);
  const pending = useRef<AbortController | null>(null);
  const finish = useRef<(() => void) | null>(null);
  const energy = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    if (!textOnly)
      readiness(controller.signal)
        .then((response) => {
          if (!controller.signal.aborted) setStatus(response);
        })
        .catch(() => {
          if (!controller.signal.aborted) setStatus({ available: false, mapReady: false });
        });
    const refresh = () => setVoice(localVoice());
    const hidden = () => {
      if (!document.hidden) return;
      window.speechSynthesis?.cancel();
      if (pending.current) {
        pending.current.abort();
        pending.current = null;
        setPhase("idle");
        setAnswer("已取消本次识别。");
      }
    };
    window.speechSynthesis?.addEventListener("voiceschanged", refresh);
    document.addEventListener("visibilitychange", hidden);
    return () => {
      controller.abort();
      pending.current?.abort();
      window.speechSynthesis?.removeEventListener("voiceschanged", refresh);
      window.speechSynthesis?.cancel();
      document.removeEventListener("visibilitychange", hidden);
    };
  }, []);

  function say(text: string) {
    window.speechSynthesis?.cancel();
    if (!voice || !p.sound.volume) return;
    const message = new SpeechSynthesisUtterance(text);
    message.voice = voice;
    message.lang = voice.lang;
    message.volume = p.sound.volume;
    window.speechSynthesis.speak(message);
  }
  function cancel() {
    pending.current?.abort();
    pending.current = null;
    finish.current = null;
    setPhase("idle");
  }
  function submit(text: string, intent: Intent = interpret(text)) {
    cancel();
    const response = applyIntent(intent, p, setHints);
    setQuestion(text);
    setAnswer(response);
    setValue("");
    if (speak) say(response);
  }
  async function mic() {
    if (phase === "listening") {
      finish.current?.();
      return;
    }
    if (phase !== "idle") {
      cancel();
      return;
    }
    window.speechSynthesis?.cancel();
    const token = new AbortController();
    pending.current = token;
    setQuestion("");
    setAnswer("");
    setPhase(cloud ? "connecting" : "permission");
    try {
      const result = await listen(token.signal, cloud, {
        connecting: () => setPhase("connecting"),
        permission: () => setPhase("permission"),
        recording: (stop) => {
          finish.current = stop;
          setPhase("listening");
        },
        waiting: () => setPhase("waiting"),
        volume: (level) => energy.current?.style.setProperty("--energy", level.toFixed(2)),
      });
      if (!token.signal.aborted && !document.hidden) submit(result.text, result.intent);
    } catch (error) {
      if (token.signal.aborted) return;
      if (error instanceof DOMException && error.name === "NotAllowedError") {
        setAnswer("请在浏览器中允许使用麦克风，或在下方打字。");
      } else if (error instanceof DOMException && error.name === "NotFoundError") {
        setAnswer("没有找到麦克风。请连接麦克风后再试，或在下方打字。");
      } else if (error instanceof DOMException && error.name === "NotReadableError") {
        setAnswer("麦克风暂时无法使用，请检查是否有其他应用正在占用。");
      } else if (cloud && status?.available) {
        // Only the next explicit tap may start a fresh recording. Never replay the failed turn.
        setStatus({ available: true, mapReady: false });
        setAnswer("刚才没能连上。请再点一次麦克风，这次会在本机识别。");
      } else {
        setAnswer("这次没能识别，请再试一次，或在下方打字。");
      }
    } finally {
      if (pending.current === token) cancel();
    }
  }
  const listening = phase === "listening";
  const busy = phase === "waiting" || phase === "permission" || phase === "connecting";
  const suggestions = [
    "暂停",
    "放慢一点",
    p.loop ? "取消循环" : "重复本小节",
    "解释指法",
    hints ? "收起指法" : "打开指法",
    "推荐复练",
  ];
  const caption = {
    idle: status ? "点击说话" : "正在准备语音…",
    connecting: "正在连接教练",
    permission: "等待麦克风授权",
    listening: "正在听，点此结束",
    waiting: "正在识别",
  }[phase];
  return (
    <section className="coach" aria-label="练习指令">
      <div className="coach-context">
        <span>
          {p.song.title} · 第 {p.bar} 小节
        </span>
        <button
          type="button"
          className="read-answer"
          title={!voice ? "未找到本地中文语音" : "朗读教练回复"}
          disabled={!voice}
          aria-pressed={speak && !!voice}
          onClick={() => {
            if (speak) window.speechSynthesis?.cancel();
            else if (answer) say(answer);
            readAloud(!speak);
          }}
        >
          {speak && voice ? <Volume2 size={17} /> : <VolumeX size={17} />}朗读
        </button>
      </div>
      {textOnly ? null : status && !available ? (
        <div className="coach-unavailable" role="status">
          <MicOff size={18} />
          暂时无法使用语音，可以打字或选择下方指令。
        </div>
      ) : (
        <div className="coach-stage">
          <span className="voice-waves" aria-hidden="true" ref={energy} data-on={listening}>
            {[7, 15, 25, 13, 34, 22, 12, 5, 16, 31, 10, 24, 14, 8].map((h) => (
              <i key={h} style={{ height: h }} />
            ))}
          </span>
          <button
            className="coach-mic"
            type="button"
            onClick={mic}
            aria-label={busy ? "取消识别" : caption}
            aria-describedby="coach-privacy"
            disabled={!available}
            aria-pressed={listening}
          >
            {busy || !status ? (
              <LoaderCircle />
            ) : listening ? (
              <Square fill="currentColor" />
            ) : (
              <Mic />
            )}
          </button>
          <strong aria-live="polite">
            {caption}
            {busy ? " · 点击取消" : ""}
          </strong>
          <small id="coach-privacy">
            {status && <ShieldCheck size={14} />}
            {status &&
              (cloud ? "点击说话将向面壁智能发送最多 6 秒音频" : "每次最多 6 秒，音频仅在本机处理")}
          </small>
        </div>
      )}
      <div className="coach-reply" role="status">
        <AudioLines size={19} />
        <div>
          {question && <small>指令「{question}」</small>}
          {answer ||
            (phase === "idle"
              ? "试试「慢一点」或「这个音怎么吹」。"
              : "一次说一个指令，停顿后自动结束。")}
        </div>
      </div>
      <div className="coach-prompts">
        {suggestions.map((s) => (
          <button type="button" key={s} onClick={() => submit(s)}>
            {s}
          </button>
        ))}
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (value.trim()) submit(value.trim());
        }}
      >
        <input
          type="text"
          value={value}
          autoComplete="off"
          maxLength={64}
          onChange={(e) => setValue(e.target.value)}
          aria-label="输入教练指令"
          placeholder="输入练习指令…"
        />
        <button type="submit" title="发送指令" disabled={!value.trim()}>
          <ArrowUp size={18} />
        </button>
      </form>
      {answer && (
        <button type="button" className="coach-return" onClick={close}>
          回到练习室
        </button>
      )}
    </section>
  );
}
