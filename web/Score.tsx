import {
  ArrowRight,
  Eye,
  EyeOff,
  Hand,
  Maximize2,
  Minimize2,
  Music2,
  Repeat,
  SlidersHorizontal,
} from "lucide-react";
import { useEffect, useRef } from "react";
import { Diagram } from "./Art";
import { fingers, shapes, solfege } from "./music";
import type { Practice } from "./usePractice";

export type Display = {
  follow: boolean;
  labels: boolean;
  numbers: boolean;
  size: number;
  hints: boolean;
};
export type Panel =
  "library" | "settings" | "history" | "device" | "loop" | "record" | "tempo" | "sound" | "display";
export type OpenPanel = (type: Panel) => void;

export function Score({
  p,
  display,
  full,
  onFull,
  open,
}: {
  p: Practice;
  display: Display;
  full: boolean;
  onFull: () => void;
  open: OpenPanel;
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const active = p.beat === p.length ? -1 : Math.floor(p.beat);
  useEffect(() => {
    const container = viewport.current;
    const current = container?.querySelector<HTMLElement>("[aria-current=true]");
    if (!container || !current || !display.follow || active < 0) return;
    const row = current.getBoundingClientRect(),
      bounds = container.getBoundingClientRect();
    if (row.bottom > bounds.bottom - 6 || row.top < bounds.top + 16) {
      container.scrollTo({
        top: container.scrollTop + row.top - bounds.top - 30,
        behavior: "smooth",
      });
    }
  }, [active, display.follow]);
  return (
    <section className="sheet card" aria-label="数字简谱">
      <div className="sheet-top">
        <div className="notation">
          <span>1 = C</span>
          <span className="meter" role="img" aria-label="四四拍">
            <b>4</b>4
          </span>
          <span>♩ = {p.bpm}</span>
        </div>
        <div className="sheet-tools">
          <button
            type="button"
            className={p.loop ? "tool on" : "tool"}
            onClick={() => open("loop")}
            title="选择 A/B 循环区间"
          >
            <Repeat size={17} />
            {p.loop ? `${p.loop.from / 4 + 1}–${p.loop.to / 4} 小节` : "选段循环"}
          </button>
          <button type="button" className="tool" onClick={() => open("display")} title="谱面显示">
            <SlidersHorizontal size={17} />
            <span>显示</span>
          </button>
          <button
            type="button"
            className="icon expand"
            title={full ? "退出专注" : "专注看谱"}
            onClick={onFull}
          >
            {full ? <Minimize2 /> : <Maximize2 />}
          </button>
        </div>
      </div>
      <div className={`bars size-${display.size}`} ref={viewport} key={p.song.id}>
        {p.song.bars.map((text, index) => {
          const start = index * 4;
          const inLoop = p.loop && start >= p.loop.from && start < p.loop.to;
          return (
            <div
              key={start}
              className={`measure${inLoop ? " in-loop" : ""}${p.bar === index + 1 ? " here" : ""}`}
            >
              <div className="bar-label">
                {display.numbers && <span>{String(index + 1).padStart(2, "0")}</span>}
                {inLoop && start === p.loop?.from && <b>A</b>}
                {inLoop && start + 4 === p.loop?.to && <b>B</b>}
              </div>
              <div className="beats">
                {[...text].map((n, i) => {
                  const tick = start + i;
                  const label = p.song.words?.[index]?.[i] ?? solfege[Number(n)];
                  return (
                    <button
                      key={tick}
                      type="button"
                      aria-label={`第${index + 1}小节第${i + 1}拍 ${n === "-" ? "延音" : n}`}
                      aria-current={active === tick}
                      className={n === "-" ? "beat hold" : "beat"}
                      onClick={() => p.seek(tick)}
                    >
                      <strong>{n === "-" ? "–" : n}</strong>
                      {display.labels && <span>{label || "\u00a0"}</span>}
                    </button>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>
      <div className="sheet-info">
        <span>
          <Music2 size={16} />第 <b>{p.bar}</b> / {p.song.bars.length} 小节
        </span>
        <div
          className="beat-indicator"
          role="img"
          aria-label={`当前第 ${(Math.floor(Math.min(p.beat, p.length - 1)) % 4) + 1} 拍`}
        >
          {[0, 1, 2, 3].map((i) => (
            <i
              key={i}
              className={Math.floor(Math.min(p.beat, p.length - 1)) % 4 === i ? "lit" : ""}
            />
          ))}
        </div>
        <button type="button" className="mark" onClick={() => open("record")}>
          标记本小节
        </button>
      </div>
    </section>
  );
}

export function Guide({
  p,
  visible,
  toggle,
}: {
  p: Practice;
  visible: boolean;
  toggle: () => void;
}) {
  const pitch = p.note.fingering;
  const next = p.next?.pitch ? p.next.fingering : pitch;
  const changes = fingers.flatMap((name, i) =>
    shapes[pitch]?.[i] !== shapes[next]?.[i]
      ? [name + (shapes[next]?.[i] === "1" ? "盖孔" : "抬起")]
      : [],
  );
  return (
    <aside className="guide card">
      <div className="guide-head">
        <h2>
          <Hand size={20} />
          指法提示
        </h2>
        <button
          type="button"
          className="icon"
          onClick={toggle}
          title={visible ? "隐藏指法" : "显示指法"}
        >
          {visible ? <Eye /> : <EyeOff />}
        </button>
      </div>
      {visible ? (
        <div className="guide-content">
          <div className="pitch">
            <div>
              <strong>{p.note.pitch}</strong>
              <b>{solfege[p.note.pitch]}</b>
            </div>
            <ArrowRight size={18} />
            <span>
              下一音 <b>{p.next ? `${p.next.pitch} ${solfege[p.next.pitch]}` : "结束"}</b>
            </span>
          </div>
          <Diagram pitch={pitch} next={next} />
          <div className="legend">
            <span>
              <i />
              盖孔
            </span>
            <span>
              <i />
              开孔
            </span>
            <span>
              <i />
              待切换
            </span>
          </div>
          <div className="tip">
            {!p.next
              ? "最后一个音"
              : changes.length
                ? changes.map((change) => <span key={change}>{change}</span>)
                : "下一音保持指法"}
          </div>
        </div>
      ) : (
        <div className="hidden-guide">
          <EyeOff size={32} />
          <h3>{p.independent ? "独立复练" : "指法已隐藏"}</h3>
          <p>{p.independent ? "凭记忆完成换指，练完后标记出错的小节。" : "跟着谱面与节拍练习。"}</p>
          <button type="button" className="tool" onClick={toggle}>
            {p.independent ? "返回跟练" : "显示指法"}
          </button>
        </div>
      )}
    </aside>
  );
}
