import { Hand, UserRound } from "lucide-react";
import type { Song } from "./music";

export type OpenPractice = (mode: "assess" | "drive", song: Song) => void;

export function PracticeActions({ song, open }: { song: Song; open: OpenPractice }) {
  if (import.meta.env.MODE === "pages") return null;
  return (
    <div className="practice-actions">
      <button
        type="button"
        className="assess-song"
        aria-haspopup="dialog"
        title={`右手自主练习 · ${song.title}`}
        aria-label={`自主练习 · ${song.title}`}
        onClick={() => open("assess", song)}
      >
        <UserRound size={15} aria-hidden="true" />
        自主练习
      </button>
      <button
        type="button"
        className="drive-song"
        aria-haspopup="dialog"
        title={`查看右手目标和驱动条件 · ${song.title}`}
        aria-label={`舵机驱动练习 · ${song.title}`}
        onClick={() => open("drive", song)}
      >
        <Hand size={15} aria-hidden="true" />
        舵机驱动练习
      </button>
    </div>
  );
}
