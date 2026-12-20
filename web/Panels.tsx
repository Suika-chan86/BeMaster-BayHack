import { Check, ChevronRight, EyeOff, Heart, Image, PanelRight, Wifi, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Cover } from "./Art";
import { Coach, coachLabel } from "./coach/Coach";
import { HandPanel } from "./Hand";
import { songs } from "./music";
import { type OpenPractice, PracticeActions } from "./PracticeActions";
import type { Display, Panel } from "./Score";
import type { Practice } from "./usePractice";

const names = {
  coach: coachLabel,
  library: "曲谱库",
  history: "练习记录",
  record: "标记小节",
  loop: "选段循环",
  sound: "声音与预备拍",
  device: "设备状态",
  tempo: "练习速度",
  display: "谱面显示",
  settings: "练习设置",
};

function Toggle({ label, on, change }: { label: string; on: boolean; change: () => void }) {
  return (
    <button type="button" className="setting" onClick={change} aria-pressed={on}>
      {label}
      <span className="switch" />
    </button>
  );
}
type Props = {
  panel: Panel;
  startSong: (id: string) => void;
  openPractice: OpenPractice;
  p: Practice;
  train: (tab: "devices" | "history") => void;
  close: () => void;
  display: Display;
  save: (change: Partial<Display>) => void;
  liked: string[];
};
export function Panels({
  panel,
  p,
  close,
  display,
  save,
  liked,
  startSong,
  train,
  openPractice,
}: Props) {
  const modal = useRef<HTMLDialogElement>(null);
  const [from, setFrom] = useState(p.loop ? p.loop.from / 4 + 1 : p.bar);
  const [to, setTo] = useState(p.loop ? p.loop.to / 4 : Math.min(p.song.bars.length, p.bar + 1));
  const [issue, setIssue] = useState("换指错误");
  const [bpm, setBpm] = useState(p.bpm);
  const [rate, speed] = useState(p.rate);
  const [confirm, ask] = useState(false);
  const [savedOnly, filter] = useState(false);
  const [bar, select] = useState(p.bar);
  useEffect(() => {
    modal.current?.showModal();
  }, []);
  const bars = p.song.bars.map((_, i) => i + 1);
  const library = songs.filter((item) => !savedOnly || liked.includes(item.id));
  return (
    <dialog
      ref={modal}
      className={panel === "coach" ? "coach-panel" : undefined}
      aria-labelledby="dialog-title"
      onCancel={close}
      onPointerDown={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div className="modal">
        <div className="dialog-head">
          <h2 id="dialog-title">{names[panel]}</h2>
          <button type="button" className="icon" onClick={close} aria-label="关闭">
            <X />
          </button>
        </div>
        {panel === "coach" && (
          <Coach
            p={p}
            hints={display.hints && !p.independent}
            setHints={(hints) => save({ hints })}
            close={close}
          />
        )}
        {panel === "library" && (
          <>
            <Toggle label="只看收藏" on={savedOnly} change={() => filter(!savedOnly)} />
            {library.map((item) => (
              <div key={item.id} className="library-option">
                <button
                  className="song-item"
                  type="button"
                  onClick={() => {
                    startSong(item.id);
                    close();
                  }}
                >
                  <Cover song={item.id} />
                  <span>
                    <b>
                      {item.title}{" "}
                      {liked.includes(item.id) && <Heart size={14} fill="currentColor" />}
                    </b>
                    <small>
                      {item.source} · {item.bars.length} 小节 · {item.tempo} BPM
                    </small>
                  </span>
                  {p.song === item ? <Check /> : <ChevronRight />}
                </button>
                <PracticeActions song={item} open={openPractice} />
              </div>
            ))}
            {!library.length && <p>点曲名旁的爱心，即可收藏这首曲子。</p>}
          </>
        )}
        {panel === "history" && (
          <>
            {import.meta.env.MODE !== "pages" && (
              <button type="button" className="wifi-shortcut" onClick={() => train("history")}>
                <Wifi size={19} />
                Wi-Fi 训练评估记录
                <ChevronRight size={16} />
              </button>
            )}
            {!p.history.length && (
              <p>完整播放到曲末，或在谱面下方标记小节，记录会保存在此浏览器。</p>
            )}
            {p.history.map((entry) => (
              <div className="entry" key={entry.time}>
                <div>
                  <b>
                    {entry.song} · 第 {entry.bar}
                    {entry.end === entry.bar ? "" : `–${entry.end}`} 小节
                  </b>
                  <span>{entry.result}</span>
                </div>
                <small>
                  {new Date(entry.time).toLocaleString("zh-CN")} · {entry.bpm} BPM ·{" "}
                  {entry.independent ? "独立复练" : "跟随练习"}
                </small>
              </div>
            ))}
            {!!p.history.length && (
              <button
                type="button"
                className="secondary"
                onClick={() => {
                  if (confirm) {
                    p.clearHistory();
                    close();
                  } else ask(true);
                }}
              >
                {confirm ? "确认清空本机记录" : "清空记录"}
              </button>
            )}
          </>
        )}
        {panel === "record" && (
          <>
            <label>
              《{p.song.title}》
              <select value={bar} onChange={(e) => select(Number(e.target.value))}>
                {bars.map((n) => (
                  <option key={n} value={n}>
                    第 {n} 小节
                  </option>
                ))}
              </select>
            </label>
            <div className="choices">
              {["换指错误", "节拍偏差", "漏孔", "需要提示", "独立完成"].map((text) => (
                <button
                  key={text}
                  type="button"
                  aria-pressed={issue === text}
                  onClick={() => setIssue(text)}
                >
                  {text}
                </button>
              ))}
            </div>
            <p>
              该小节已有{" "}
              {
                p.history.filter(
                  (e) => e.song === p.song.title && e.bar === bar && e.result !== "播放完成",
                ).length
              }{" "}
              次手动记录。
            </p>
            <button
              type="button"
              className="primary"
              onClick={() => {
                p.record(issue, bar);
                close();
              }}
            >
              保存记录
            </button>
          </>
        )}
        {panel === "loop" && (
          <>
            <label>
              A · 起始小节
              <select
                value={from}
                onChange={(e) => {
                  const n = Number(e.target.value);
                  setFrom(n);
                  setTo(Math.max(to, n));
                }}
              >
                {bars.map((n) => (
                  <option key={n} value={n}>
                    第 {n} 小节
                  </option>
                ))}
              </select>
            </label>
            <label>
              B · 结束小节
              <select value={to} onChange={(e) => setTo(Number(e.target.value))}>
                {bars
                  .filter((n) => n >= from)
                  .map((n) => (
                    <option key={n} value={n}>
                      第 {n} 小节
                    </option>
                  ))}
              </select>
            </label>
            <p>包含首尾小节。点击范围外的音符可退出循环。</p>
            <button
              className="primary"
              type="button"
              onClick={() => {
                p.range({ from: (from - 1) * 4, to: to * 4 });
                close();
              }}
            >
              循环第 {from}
              {to === from ? "" : `–${to}`} 小节
            </button>
            {p.loop && (
              <button
                className="secondary"
                type="button"
                onClick={() => {
                  p.range(null);
                  close();
                }}
              >
                取消循环
              </button>
            )}
          </>
        )}
        {panel === "tempo" && (
          <>
            <label>
              每分钟拍数
              <input
                type="number"
                min="40"
                max="200"
                value={bpm || ""}
                onChange={(e) => setBpm(Number(e.target.value))}
              />
            </label>
            <input
              aria-label="调整 BPM"
              type="range"
              min={40}
              max={200}
              value={bpm}
              onChange={(e) => setBpm(Number(e.target.value))}
            />
            <div className="choices">
              {[0.5, 0.75, 1].map((n) => (
                <button key={n} type="button" aria-pressed={rate === n} onClick={() => speed(n)}>
                  {n}×
                </button>
              ))}
            </div>
            <button
              type="button"
              className="primary"
              disabled={bpm < 40 || bpm > 200 || !Number.isInteger(bpm)}
              onClick={() => {
                p.changeTempo(bpm, rate);
                close();
              }}
            >
              应用 · {bpm * rate} BPM
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() => {
                setBpm(p.song.tempo);
                speed(1);
              }}
            >
              恢复原速
            </button>
          </>
        )}
        {(panel === "sound" || panel === "settings") && (
          <>
            <label htmlFor="volume">
              音量 <b>{Math.round(p.sound.volume * 100)}%</b>
            </label>
            <input
              id="volume"
              type="range"
              min="0"
              max="1"
              step="0.01"
              value={p.sound.volume}
              onChange={(e) => p.changeSound({ volume: Number(e.target.value) })}
            />
            <Toggle
              label="开始前预备四拍"
              on={p.sound.countIn}
              change={() => p.changeSound({ countIn: !p.sound.countIn })}
            />
            <Toggle
              label="节拍器"
              on={p.sound.click}
              change={() => p.changeSound({ click: !p.sound.click })}
            />
            {p.independent ? (
              <p>独立复练时关闭参考音与指法提示。</p>
            ) : (
              <Toggle
                label="参考音"
                on={p.sound.melody}
                change={() => p.changeSound({ melody: !p.sound.melody })}
              />
            )}
          </>
        )}
        {(panel === "display" || panel === "settings") && (
          <>
            <div className="setting fingering-setting">
              指法显示
              {p.independent ? (
                <small>独立复练中已隐藏</small>
              ) : (
                <fieldset className="fingering-options" aria-label="指法显示">
                  <button
                    type="button"
                    title="在侧栏查看当前音和下一音"
                    aria-pressed={display.hints && !display.inline}
                    onClick={() => save({ hints: true, inline: false })}
                  >
                    <PanelRight size={16} />
                    侧栏
                  </button>
                  <button
                    type="button"
                    title="在每个音符上方显示六孔指法图"
                    aria-pressed={display.hints && !!display.inline}
                    onClick={() => save({ hints: true, inline: true })}
                  >
                    <Image size={16} />
                    图像谱
                  </button>
                  <button
                    type="button"
                    aria-pressed={!display.hints}
                    onClick={() => save({ hints: false })}
                  >
                    <EyeOff size={16} />
                    隐藏
                  </button>
                </fieldset>
              )}
            </div>
            <Toggle
              label="跟随播放自动滚动"
              on={display.follow}
              change={() => save({ follow: !display.follow })}
            />
            <Toggle
              label="显示歌词或唱名"
              on={display.labels}
              change={() => save({ labels: !display.labels })}
            />
            <Toggle
              label="显示小节号"
              on={display.numbers}
              change={() => save({ numbers: !display.numbers })}
            />
            <div className="choices">
              {["小号", "标准", "大号"].map((text, n) => (
                <button
                  key={text}
                  type="button"
                  aria-pressed={display.size === n}
                  onClick={() => save({ size: n })}
                >
                  {text}
                </button>
              ))}
            </div>
          </>
        )}
        {panel === "settings" && <p>空格键播放或暂停，左右方向键切换音符，Esc 退出专注看谱。</p>}
        {panel === "device" && (
          <>
            {import.meta.env.MODE !== "pages" && (
              <button type="button" className="wifi-shortcut" onClick={() => train("devices")}>
                <Wifi size={19} />
                Wi-Fi 训练与标定
                <ChevronRight size={16} />
              </button>
            )}
            <HandPanel p={p} />
          </>
        )}
      </div>
    </dialog>
  );
}
