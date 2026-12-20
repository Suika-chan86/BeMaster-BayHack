import {
  ArrowRight,
  ChevronDown,
  ChevronUp,
  Hand,
  Maximize2,
  Minimize2,
  Music2,
  PanelRightClose,
  PanelRightOpen,
  Repeat,
  SlidersHorizontal,
} from "lucide-react";
import { useEffect, useRef } from "react";
import { Diagram, fingeringDescriptions, NoteDiagram } from "./Art";
import { fingers, shapes, solfege } from "./music";
import type { Practice } from "./usePractice";

export type Display = {
  follow: boolean;
  labels: boolean;
  numbers: boolean;
  size: number;
  hints: boolean;
  inline: boolean;
};
export type Panel =
  | "coach"
  | "library"
  | "settings"
  | "history"
  | "device"
  | "loop"
  | "record"
  | "tempo"
  | "sound"
  | "display";
export type OpenPanel = (type: Panel) => void;

function HoleLegend({ changes = false }: { changes?: boolean }) {
  return (
    <div className="legend">
      <span>
        <i />
        盖孔
      </span>
      <span>
        <i />
        开孔
      </span>
      {changes && (
        <span>
          <i />
          待切换
        </span>
      )}
    </div>
  );
}

export function Score({
  p,
  display,
  illustrated,
  full,
  onFull,
  open,
}: {
  p: Practice;
  display: Display;
  illustrated: boolean;
  full: boolean;
  onFull: () => void;
  open: OpenPanel;
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const active = p.beat === p.length ? -1 : Math.floor(p.beat);
  useEffect(() => {
    const container = viewport.current;
    const current = container?.querySelector("[aria-current=true]")?.closest(".beats");
    if (!container || !current || !display.follow || active < 0) return;
    const reveal = (behavior: ScrollBehavior) => {
      const row = current.getBoundingClientRect(),
        bounds = container.getBoundingClientRect();
      if (row.bottom > bounds.bottom - 6 || row.top < bounds.top + 16) {
        const distance = row.top - bounds.top - 30;
        container.scrollTo({
          top: container.scrollTop + distance,
          behavior: Math.abs(distance) > bounds.height ? "instant" : behavior,
        });
      }
    };
    reveal(window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth");
    // Both the viewport and the row can resize when the fingering view or font changes.
    let initial = true;
    const observer = new ResizeObserver(() => {
      if (!initial) reveal("instant");
      initial = false;
    });
    observer.observe(container);
    observer.observe(current);
    return () => observer.disconnect();
  }, [active, display.follow]);
  return (
    <section className="sheet card" aria-label={illustrated ? "六孔陶笛图像谱" : "数字简谱"}>
      <div className="sheet-top">
        <div className="notation">
          <span>1 = C</span>
          <span className="meter" role="img" aria-label="四四拍">
            <b>4</b>4
          </span>
          <span>♩ = {p.bpm}</span>
          {illustrated && <HoleLegend />}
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
          <button
            type="button"
            className="tool"
            onClick={() => open("display")}
            title="谱面显示"
            aria-label="谱面显示"
          >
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
      <div className={`bars size-${display.size}`} ref={viewport}>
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
                  const pitch = Number(n);
                  const showDiagram = illustrated && pitch > 0 && !!shapes[pitch];
                  const label = p.song.words?.[index]?.[i] ?? solfege[pitch];
                  return (
                    <button
                      key={tick}
                      type="button"
                      aria-label={`第${index + 1}小节第${i + 1}拍 ${n === "-" ? "延音" : n}`}
                      aria-current={active === tick}
                      aria-description={showDiagram ? fingeringDescriptions[pitch] : undefined}
                      data-sustained={
                        (showDiagram && tick === p.note.start && active > tick) || undefined
                      }
                      className={n === "-" ? "beat hold" : "beat"}
                      onClick={() => p.seek(tick)}
                    >
                      {showDiagram && <NoteDiagram pitch={pitch} />}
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
  const action = visible
    ? "收起指法提示"
    : p.independent
      ? "返回跟练并展开指法提示"
      : "展开指法提示";
  const changes = fingers.flatMap((name, i) =>
    shapes[pitch]?.[i] !== shapes[next]?.[i]
      ? [name + (shapes[next]?.[i] === "1" ? "盖孔" : "抬起")]
      : [],
  );
  return (
    <aside className="guide card" aria-label="指法提示">
      <h2 className="guide-head">
        <button
          type="button"
          className="guide-toggle"
          onClick={toggle}
          title={action}
          aria-label={action}
          aria-controls="guide-details"
          aria-expanded={visible}
        >
          <span className="guide-name">
            <Hand size={20} />
            {p.independent ? "返回跟练" : "指法提示"}
          </span>
          <span className="guide-switch">
            {visible ? <PanelRightClose /> : <PanelRightOpen />}
            {visible ? <ChevronUp /> : <ChevronDown />}
          </span>
        </button>
      </h2>
      <div id="guide-details" className="guide-body" inert={!visible} aria-hidden={!visible}>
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
          <HoleLegend changes />
          <div className="tip">
            {!p.next
              ? "最后一个音"
              : changes.length
                ? changes.map((change) => <span key={change}>{change}</span>)
                : "下一音保持指法"}
          </div>
        </div>
      </div>
    </aside>
  );
}
