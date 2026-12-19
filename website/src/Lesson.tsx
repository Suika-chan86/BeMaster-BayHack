import { Play, Square } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { fingeringDescriptions, NoteDiagram } from "../../web/Art";
import { playScore, readScore, solfege, songs } from "../../web/music";

const song = songs.find((item) => item.id === "star");
if (song?.bars[1] !== "665-") throw new Error("请核对《小星星》第 2 小节及换指提示。");
const notes = readScore(song);
const tempo = song.tempo;
const prompts = [
  "按图摆好手指，吹第一个「拉」。",
  "再吹一次「拉」，手指保持原位。",
  "右手食指盖孔，其余手指保持。",
  "「嗦」再延长一拍，不用重新起音。",
];
const beats = Array.from(song.bars[1], (symbol, index) => ({
  beat: index + 1,
  pitch: Number(symbol) || 0,
  tip: prompts[index],
}));

function Lesson() {
  const [active, setActive] = useState(0);
  const [bpm, setBpm] = useState(tempo);
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);
  const context = useRef<AudioContext | null>(null);
  const playback = useRef<ReturnType<typeof playScore> | null>(null);

  useEffect(() => {
    const link = document.querySelector<HTMLAnchorElement>("#repeat");
    if (!link) return;
    const url = new URL(link.href);
    url.searchParams.set("rate", String(bpm / tempo));
    link.href = url.href;
  }, [bpm]);

  const stop = useCallback(() => {
    playback.current?.stop();
    playback.current = null;
    setPlaying(false);
  }, []);

  useEffect(() => {
    window.addEventListener("bemaster:demo", stop);
    window.addEventListener("pagehide", stop);
    document.addEventListener("visibilitychange", stop);
    return () => {
      window.removeEventListener("bemaster:demo", stop);
      window.removeEventListener("pagehide", stop);
      document.removeEventListener("visibilitychange", stop);
      stop();
      void context.current?.close();
    };
  }, [stop]);

  function toggle() {
    if (playing) return stop();
    setFailed(false);
    function fail() {
      stop();
      setFailed(true);
    }
    try {
      context.current ??= new AudioContext();
      const ctx = context.current;
      void ctx.resume().catch(fail);
      setPlaying(true);
      playback.current = playScore(
        ctx,
        notes,
        4,
        8,
        null,
        bpm,
        { melody: true, click: false, countIn: false, volume: 0.45 },
        (beat) => setActive(Math.floor(beat) - 4),
        () => {
          playback.current = null;
          setPlaying(false);
        },
      );
    } catch {
      fail();
    }
  }

  return (
    <>
      <div className="lesson-bar">
        <strong>
          小星星 <span>第 2 小节</span>
        </strong>
        <div className="tempo">
          {[tempo * 0.75, tempo].map((value) => (
            <button
              type="button"
              key={value}
              aria-pressed={bpm === value}
              onClick={() => {
                stop();
                setBpm(value);
              }}
            >
              {value} BPM
            </button>
          ))}
        </div>
      </div>
      <div className="beats">
        {beats.map(({ beat, pitch, tip }) => (
          <button
            type="button"
            key={beat}
            aria-pressed={active === beat - 1}
            aria-label={`第 ${beat} 拍，${pitch ? `${solfege[pitch]}，${fingeringDescriptions[pitch]}` : "延音"}。${tip}`}
            onClick={() => {
              stop();
              setActive(beat - 1);
            }}
          >
            {pitch ? <NoteDiagram pitch={pitch} /> : <span className="note-diagram" />}
            <b>{pitch || "–"}</b>
            <span>{pitch ? solfege[pitch] : "延音"}</span>
          </button>
        ))}
      </div>
      <div className="lesson-bar">
        <button className="listen" type="button" onClick={toggle}>
          {playing ? (
            <Square size={14} fill="currentColor" />
          ) : (
            <Play size={14} fill="currentColor" />
          )}
          {playing ? "停止" : "听四拍"}
        </button>
        <p>{failed ? "无法播放，可点选音符查看指法。" : beats[active]?.tip}</p>
      </div>
    </>
  );
}

export function mountLesson(target: HTMLElement) {
  createRoot(target).render(<Lesson />);
}
