import {
  ChevronDown,
  Metronome,
  Minus,
  Music2,
  Pause,
  Play,
  Plus,
  RotateCcw,
  SkipBack,
  SkipForward,
  Square,
  Volume2,
  VolumeX,
} from "lucide-react";
import { clock } from "./music";
import type { OpenPanel } from "./Score";
import type { Practice } from "./usePractice";

export function Player({ p, open }: { p: Practice; open: OpenPanel }) {
  const seconds = 60 / p.tempo;
  return (
    <footer className="player card">
      <div className="timeline">
        <time>{clock(p.beat * seconds)}</time>
        <input
          aria-label="播放位置"
          type="range"
          min="0"
          max={p.length}
          step="0.01"
          value={p.beat}
          onChange={(e) => p.seek(Number(e.target.value))}
          style={{
            background: `linear-gradient(to right, var(--primary) ${(100 * p.beat) / p.length}%,var(--rail) 0)`,
          }}
        />
        <time>{clock(p.length * seconds)}</time>
      </div>
      <div className="controls">
        <div className="tempos">
          <div className="bpm">
            <button
              type="button"
              title="减慢 5 BPM"
              disabled={p.bpm <= 40}
              onClick={() => p.changeTempo(p.bpm - 5)}
            >
              <Minus size={16} />
            </button>
            <button
              type="button"
              className="tempo-value"
              title="设置速度"
              onClick={() => open("tempo")}
            >
              {p.bpm} <small>BPM</small>
            </button>
            <button
              type="button"
              title="加快 5 BPM"
              disabled={p.bpm >= 200}
              onClick={() => p.changeTempo(p.bpm + 5)}
            >
              <Plus size={16} />
            </button>
          </div>
          <button type="button" className="speed" title="播放倍率" onClick={() => open("tempo")}>
            {p.rate === 1 ? "1.0" : p.rate}× <ChevronDown size={15} />
          </button>
        </div>
        <div className="transport">
          <button type="button" className="icon" title="从头重来" onClick={p.restart}>
            <RotateCcw />
          </button>
          <button type="button" className="icon" title="上一音" onClick={() => p.move(-1)}>
            <SkipBack fill="currentColor" />
          </button>
          <button
            type="button"
            className="play"
            title={p.running ? "暂停" : "播放"}
            aria-label={p.running ? "暂停" : "播放"}
            onClick={p.toggle}
          >
            {p.count || (p.running ? <Pause fill="currentColor" /> : <Play fill="currentColor" />)}
          </button>
          <button type="button" className="icon" title="下一音" onClick={() => p.move(1)}>
            <SkipForward fill="currentColor" />
          </button>
          <button type="button" className="icon stop" title="停止" onClick={p.stop}>
            <Square fill="currentColor" />
          </button>
        </div>
        <div className="audio-tools">
          <button
            type="button"
            className="tool"
            aria-pressed={p.sound.click}
            onClick={() => p.changeSound({ click: !p.sound.click })}
            title="节拍器"
          >
            <Metronome size={20} />
            <span>节拍器</span>
          </button>
          <button
            type="button"
            className="tool"
            aria-pressed={p.sound.melody && !p.independent}
            disabled={p.independent}
            title="参考音"
            onClick={() => p.changeSound({ melody: !p.sound.melody })}
          >
            <Music2 size={19} />
            <span>参考音</span>
          </button>
          <button type="button" className="icon" title="音量和预备拍" onClick={() => open("sound")}>
            {p.sound.volume === 0 ? <VolumeX /> : <Volume2 />}
          </button>
        </div>
      </div>
    </footer>
  );
}
