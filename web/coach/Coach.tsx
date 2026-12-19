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
  const [cloud, setCloud] = useState(false);
  const [status, setStatus] = useState<{ available: boolean; mapReady: boolean }>();
  const [notice, setNotice] = useState("正在检查本机语音组件…");
  const unavailable =
    notice ||
    (cloud
      ? status?.mapReady
        ? ""
        : "请先在本机配置 MAP_API_KEY"
      : status?.available
        ? ""
        : "本机中文识别未就绪。");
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
    readiness(controller.signal)
      .then((response) => {
        if (!controller.signal.aborted) {
          setNotice("");
          setStatus(response);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setNotice("请在本机服务中使用语音输入。");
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
    setPhase("permission");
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
      const denied = error instanceof DOMException && error.name === "NotAllowedError";
      setAnswer(
        denied
          ? "麦克风权限未开启。可在浏览器中允许录音，或用下方按钮。"
          : cloud
            ? "MiniCPM 暂时无法识别，请检查密钥和网络，或切回本机识别。"
            : "暂时无法识别。请检查麦克风和本机服务，或输入文字。",
      );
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
  const caption =
    phase === "connecting"
      ? "正在连接 MiniCPM"
      : phase === "permission"
        ? "等待麦克风授权"
        : phase === "waiting"
          ? cloud
            ? "MiniCPM 识别中"
            : "正在本机识别"
          : listening
            ? "正在听，点此结束"
            : unavailable
              ? "使用文字或快捷指令"
              : "点击说话";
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
      <div className="coach-provider">
        {["本机识别", "MiniCPM 云端"].map((name, index) => (
          <button
            type="button"
            key={name}
            aria-pressed={cloud === (index === 1)}
            disabled={phase !== "idle"}
            onClick={() => {
              setCloud(index === 1);
              setQuestion("");
              setAnswer("");
              window.speechSynthesis?.cancel();
            }}
          >
            {name}
          </button>
        ))}
      </div>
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
          disabled={!!unavailable}
          aria-pressed={listening}
        >
          {busy ? (
            <LoaderCircle />
          ) : listening ? (
            <Square fill="currentColor" />
          ) : unavailable ? (
            <MicOff />
          ) : (
            <Mic />
          )}
        </button>
        <strong aria-live="polite">
          {caption}
          {busy ? " · 点击取消" : ""}
        </strong>
        <small>
          <ShieldCheck size={14} />
          {unavailable ||
            (cloud
              ? "点击说话将向面壁智能发送最多 6 秒音频"
              : "每次最多 6 秒，音频只在本机识别，不保存")}
        </small>
      </div>
      <div className="coach-reply" role="status">
        <AudioLines size={19} />
        <div>
          {question && <small>指令「{question}」</small>}
          {answer ||
            (cloud && status && !status.mapReady ? (
              <>
                在项目根目录运行 <code>.\scripts\set-coach-key.ps1</code>，按提示输入
                <a href="https://platform.modelbest.cn/" target="_blank" rel="noreferrer">
                  面壁平台密钥
                </a>
                ，再重新打开教练。
              </>
            ) : phase === "idle" ? (
              "试试说「把这一小节再放慢一点」或「这个音怎么吹」。"
            ) : (
              "一次说一个指令，停顿后自动结束。"
            ))}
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
