import profile from "../bemaster/score/pendant-c.json";
import catalog from "./catalog.json";

export const solfege = ["休", "Do", "Re", "Mi", "Fa", "Sol", "La", "Si"];
const frequencies = [0, 261.626, 293.665, 329.628, 349.228, 391.995, 440, 493.883];

// 演奏者视角，左中、左食、右食、右中、左拇、右拇。按 C 调挂坠笛指法参考，待核对实物。
export const fingeringVersion = profile.fingeringVersion;
export const fingers = ["左手中指", "左手食指", "右手食指", "右手中指", "左手拇指", "右手拇指"];
const order = ["LM", "LI", "RI", "RM", "LT", "RT"] as const;
const shape = (holes: typeof profile.initialHoles) => order.map((key) => holes[key]).join("");
export const shapes = [
  shape(profile.initialHoles),
  ...(["60", "62", "64", "65", "67", "69", "71"] as const).map((pitch) =>
    shape(profile.pitches[pitch]),
  ),
];

export type Song = {
  id: string;
  title: string;
  source: string;
  tempo: number;
  bars: string[];
  words?: string[];
  initials: string;
  category: string;
  level: number;
  focus: string;
};

if (!catalog.length) throw new Error("练习曲库为空");
export const songs = catalog as [Song, ...Song[]];

export type Note = {
  pitch: number;
  fingering: number;
  start: number;
  beats: number;
  lyric?: string;
};

export function readScore(song: Song): Note[] {
  const notes: Note[] = [];
  for (const [bar, text] of song.bars.entries()) {
    if (!/^[0-7-]{4}$/.test(text) || (!bar && text.startsWith("-")))
      throw new Error(`第 ${bar + 1} 小节的简谱无法识别`);
    for (const [beat, symbol] of [...text].entries()) {
      const previous = notes.at(-1);
      if (symbol === "-" && previous) previous.beats++;
      else
        notes.push({
          pitch: Number(symbol),
          fingering: Number(symbol) || previous?.fingering || 0,
          start: bar * 4 + beat,
          beats: 1,
          lyric: song.words?.[bar]?.[beat],
        });
    }
  }
  return notes;
}

export function clock(seconds: number) {
  const whole = Math.max(0, Math.floor(seconds));
  return [Math.floor(whole / 60), whole % 60].map((n) => String(n).padStart(2, "0")).join(":");
}

export type Range = { from: number; to: number };
export type Sound = { melody: boolean; click: boolean; volume: number; countIn: boolean };

// The UI and the optional bench session share this clock. One output bus lets pause,
// seek, tempo changes and A/B edits silence every queued sound together.
export function playScore(
  ctx: AudioContext,
  notes: Note[],
  start: number,
  last: number,
  loop: Range | null,
  bpm: number,
  options: Sound,
  onFrame: (position: number, count: number) => void,
  onEnd: () => void,
  preroll = 0.035,
) {
  const beat = 60 / bpm;
  const end = loop?.to ?? last;
  const count = options.countIn ? 4 : 0;
  const offset = start - Math.floor(start);
  const origin = ctx.currentTime + preroll + count * beat;
  const output = ctx.createGain();
  output.connect(ctx.destination);
  output.gain.value = options.volume;
  let frame = 0;
  let next = -count;
  const notesAt = new Map(notes.map((n) => [n.start, n]));

  function wrap(position: number) {
    if (loop && position >= end) return loop.from + ((position - end) % (end - loop.from));
    return position;
  }
  const due = (index: number) => (index <= 0 ? index : index - offset);
  function sound(hz: number, time: number, duration: number, level: number) {
    const oscillator = ctx.createOscillator();
    const gain = ctx.createGain();
    oscillator.frequency.value = hz;
    gain.gain.setValueAtTime(0, time);
    gain.gain.linearRampToValueAtTime(level, time + Math.min(0.025, duration / 3));
    gain.gain.exponentialRampToValueAtTime(level * 0.76, time + duration * 0.73);
    gain.gain.linearRampToValueAtTime(0, time + duration);
    oscillator.connect(gain).connect(output);
    oscillator.start(time);
    oscillator.stop(time + duration);
  }
  function tick() {
    const elapsed = (ctx.currentTime - origin) / beat;
    if (!loop && start + elapsed >= end) {
      output.disconnect();
      onEnd();
      return;
    }
    // Skip missed beats after a suspended tab. Never play an accumulated burst.
    if (elapsed > 0.08) next = Math.max(next, Math.ceil(elapsed + offset - 0.08));
    while (
      origin + due(next) * beat <= ctx.currentTime + 0.14 &&
      (loop || start + due(next) < end)
    ) {
      const at = origin + due(next) * beat;
      const noteAt = next <= 0 ? start : wrap(Math.floor(start) + next);
      if (next < 0 || (options.click && Number.isInteger(noteAt)))
        sound((next < 0 ? next : noteAt) % 4 === 0 ? 1400 : 950, at, 0.055, 0.14);
      const note = next === 0 ? notes.findLast((n) => n.start <= start) : notesAt.get(noteAt);
      if (next >= 0 && note && options.melody) {
        const hz = frequencies[note.pitch];
        if (hz) {
          const duration = (Math.min(note.start + note.beats, end) - noteAt) * beat * 0.94;
          sound(hz, at, duration, 0.34);
          sound(hz * 2, at, duration, 0.036);
        }
      }
      next++;
    }
    onFrame(wrap(start + Math.max(0, elapsed)), Math.min(count, Math.max(0, Math.ceil(-elapsed))));
    frame = requestAnimationFrame(tick);
  }
  tick();
  return {
    elapsed: () => ctx.currentTime - origin,
    stop() {
      cancelAnimationFrame(frame);
      output.disconnect();
    },
    update(changes: Partial<Sound>) {
      Object.assign(options, changes);
      output.gain.setTargetAtTime(options.volume, ctx.currentTime, 0.01);
    },
  };
}
