import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { playScore, type Range, readScore, type Sound, songs } from "./music";
import { useHand } from "./useHand";

export function useLocal<T>(key: string, initial: T) {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = localStorage.getItem(`bemaster.${key}`);
      return raw ? JSON.parse(raw) : initial;
    } catch {
      return initial;
    }
  });
  useEffect(() => {
    try {
      localStorage.setItem(`bemaster.${key}`, JSON.stringify(value));
    } catch {
      /* Private mode */
    }
  }, [key, value]);
  return [value, setValue] as const;
}

export type Entry = {
  time: number;
  song: string;
  bar: number;
  end: number;
  bpm: number;
  independent: boolean;
  result: string;
};

export function usePractice() {
  const hand = useHand();
  const stopHand = hand.stop;
  const [id, setId] = useLocal("song", "star");
  const song = songs.find((s) => s.id === id) ?? songs[0];
  const notes = useMemo(() => readScore(song), [song]);
  const length = song.bars.length * 4;
  const [bookmark, saveBookmark] = useLocal("bookmark", { id: "", beat: 0 });
  const [beat, setBeat] = useState(() =>
    bookmark.id === song.id && bookmark.beat > 0 && bookmark.beat < length ? bookmark.beat : 0,
  );
  const [bpm, setBpm] = useState(song.tempo);
  const [rate, setRate] = useState(1);
  const [running, setRunning] = useState(false);
  const [count, setCount] = useState(0);
  const [loop, setLoop] = useState<Range | null>(null);
  const [independent, setIndependent] = useState(false);
  const [sound, setSound] = useLocal<Sound>("sound", {
    volume: 0.65,
    click: false,
    melody: true,
    countIn: false,
  });
  const [history, setHistory] = useLocal<Entry[]>("history", []);
  const [message, setMessage] = useState("");
  const engine = useRef<ReturnType<typeof playScore> | null>(null);
  const audio = useRef<AudioContext | null>(null);
  const revision = useRef(0);
  const current = notes.findLastIndex((n) => n.start <= beat);
  const note = notes[current] ?? { start: 0, pitch: 0, fingering: 0, beats: 1 };
  const bar = Math.min(Math.floor(beat / 4) + 1, song.bars.length);
  const end = loop?.to ?? length;
  const begin = loop?.from ?? 0;
  const next =
    notes[current + 1]?.start === end || !notes[current + 1]
      ? loop
        ? notes.find((n) => n.start === begin)
        : undefined
      : notes[current + 1];
  const tempo = bpm * rate;
  // Save note boundaries only. Playback updates the cursor on every animation frame.
  const cursor = beat >= length ? 0 : note.start;
  useEffect(() => {
    saveBookmark({ id: song.id, beat: cursor });
  }, [cursor, song.id, saveBookmark]);

  // Consume a lesson link once. An ordinary visit still resumes the local bookmark.
  useEffect(() => {
    if (location.hash !== "#practice") return;
    const url = new URL(location.href);
    const selected = songs.find((item) => item.id === url.searchParams.get("song"));
    const bar = Number(url.searchParams.get("bar"));
    if (!selected || !Number.isInteger(bar) || bar < 1 || bar > selected.bars.length) return;
    const from = (bar - 1) * 4;
    setId(selected.id);
    setBpm(selected.tempo);
    const rate = Number(url.searchParams.get("rate"));
    setRate(rate === 0.75 || rate === 0.5 ? rate : 1);
    setBeat(from);
    setLoop({ from, to: from + 4 });
    url.searchParams.delete("song");
    url.searchParams.delete("bar");
    url.searchParams.delete("rate");
    window.history.replaceState(window.history.state, "", url);
  }, [setId]);

  const pause = useCallback(() => {
    revision.current++;
    stopHand();
    engine.current?.stop();
    engine.current = null;
    setRunning(false);
    setCount(0);
  }, [stopHand]);
  useEffect(() => {
    const hidden = () => {
      if (document.hidden) pause();
    };
    document.addEventListener("visibilitychange", hidden);
    window.addEventListener("pagehide", pause);
    return () => {
      document.removeEventListener("visibilitychange", hidden);
      window.removeEventListener("pagehide", pause);
      engine.current?.stop();
      void audio.current?.close();
    };
  }, [pause]);

  function record(result: string, at = bar, until = at) {
    setHistory((old) =>
      [
        {
          time: Date.now(),
          song: song.title,
          bar: at,
          end: until,
          bpm: tempo,
          independent,
          result,
        },
        ...old,
      ].slice(0, 200),
    );
  }
  function unlockAudio() {
    audio.current ??= new AudioContext();
    if (audio.current.state !== "running") void audio.current.resume().catch(() => {});
  }
  async function play(start = beat >= end ? begin : beat) {
    const linked = hand.mode === "bench" && !independent;
    if (linked) {
      if (hand.phase !== "ready") {
        setMessage("请先检查台架，等待停机完成");
        return;
      }
      if (
        !window.confirm(
          "启动右手 6 台舵机？仅限无人佩戴的固定台架。请确认 TPF 装配、各轴起点、指法表及独立断电开关均已核对。",
        )
      )
        return;
      start = Math.floor(start);
    }
    const token = ++revision.current;
    setMessage("");
    try {
      audio.current ??= new AudioContext();
      const ctx = audio.current;
      if (ctx.state !== "running") await ctx.resume();
      if (token !== revision.current || document.hidden) return;
      setRunning(true);
      const beginAudio = (preroll = 0.035) => {
        if (token !== revision.current || document.hidden || ctx.state !== "running")
          throw new Error("音频尚未就绪，已取消联动");
        engine.current = playScore(
          ctx,
          notes,
          start,
          length,
          loop,
          tempo,
          { ...sound, melody: sound.melody && !independent },
          (position, remaining) => {
            setBeat(position);
            setCount(remaining);
          },
          () => {
            engine.current = null;
            stopHand();
            setBeat(length);
            setRunning(false);
            record("播放完成", Math.floor(start / 4) + 1, song.bars.length);
          },
          preroll,
        );
        const elapsed = engine.current.elapsed;
        return () => (ctx.state === "running" ? elapsed() : Number.NaN);
      };
      if (linked)
        hand.prepare(song.id, notes, start, length, loop, tempo, {
          start: beginAudio,
          abort: pause,
        });
      else beginAudio();
    } catch (error) {
      pause();
      setMessage(error instanceof Error ? error.message : "无法启动播放，请检查声音权限");
    }
  }
  function seek(at: number) {
    pause();
    const position = Math.max(0, Math.min(at, length - 1));
    const snapped = notes.findLast((n) => n.start <= position)?.start ?? 0;
    if (snapped < begin || snapped >= end) setLoop(null);
    setBeat(snapped);
  }
  function range(value: Range | null) {
    pause();
    setLoop(value);
    if (value) setBeat(value.from);
  }
  function move(direction: number) {
    const dest = notes[current + direction]?.start;
    if (dest !== undefined && dest >= begin && dest < end) seek(dest);
    else if (loop) seek(direction === 1 ? begin : end - 1);
    else seek(direction === 1 ? length - 1 : 0);
  }
  function selectSong(songId: string) {
    const choice = songs.find((s) => s.id === songId);
    if (!choice) return;
    pause();
    setLoop(null);
    setId(choice.id);
    setBeat(0);
    setBpm(choice.tempo);
    setRate(1);
  }
  function changeTempo(value: number, speed = rate) {
    pause();
    setBeat(note.start);
    setBpm(Math.min(200, Math.max(40, Math.round(value))));
    setRate(speed);
  }
  function changeSound(options: Partial<Sound>) {
    engine.current?.update(options);
    setSound((s) => ({ ...s, ...options }));
  }
  function mode(solo: boolean) {
    pause();
    if (solo) hand.choose("simulation");
    setIndependent(solo);
    setBeat(begin);
  }
  return {
    hand,
    unlockAudio,
    play,
    song,
    notes,
    beat,
    note,
    bar,
    next,
    bpm,
    tempo,
    length,
    count,
    running,
    loop,
    independent,
    sound,
    rate,
    history,
    message,
    toggle: running ? pause : () => play(),
    restart: () => {
      pause();
      setBeat(begin);
      if (hand.mode === "bench" && running) return;
      return play(begin);
    },
    pause,
    seek,
    range,
    move,
    selectSong,
    changeTempo,
    changeSound,
    mode,
    record,
    stop: () => seek(begin),
    clearHistory: () => setHistory([]),
  };
}
export type Practice = ReturnType<typeof usePractice>;
