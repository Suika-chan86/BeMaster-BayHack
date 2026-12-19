import { memo, useId } from "react";
import { fingers, shapes } from "./music";
import { ThemeArt } from "./ThemeArt";

export function Brand() {
  return (
    <svg width="44" height="42" viewBox="0 0 48 44" fill="none" aria-hidden="true">
      <path
        d="M37 4c1-1 3-1 4 0l3 4c1 1 1 2 0 3l-8 7c4 13-8 24-19 23C7 40 1 33 3 25 5 14 17 7 29 11Z"
        fill="currentColor"
      />
      <g fill="white">
        <circle cx="14" cy="24" r="3.05" />
        <circle cx="23" cy="19" r="3.05" />
        <circle cx="20" cy="32" r="3.05" />
        <circle cx="29" cy="26" r="3.05" />
      </g>
      <path d="M8 2Q9 7 14 8Q9 9 8 14Q7 9 2 8Q7 7 8 2Z" fill="#eab358" />
    </svg>
  );
}

const covers: Record<string, string[]> = {
  star: ["#143b4c", "#487c81", "#a6d2bc"],
  spring: ["#da7498", "#fac2bd", "#ffedce"],
  river: ["#5078c8", "#86c9ee", "#fbf9dc"],
  dance: ["#53498f", "#b794cd", "#edc99e"],
  tiger: ["#ce583b", "#ff9d51", "#ffe39c"],
  sunset: ["#9b567d", "#e6856f", "#ffd890"],
};
const illustrations: Record<string, string> = { joy: "气息", bridge: "换指", scales: "入门" };

export function Cover({ song }: { song: string }) {
  const id = useId();
  const theme = illustrations[song];
  if (theme)
    return (
      <svg viewBox="0 0 136 136" className="cover" aria-hidden="true">
        <rect
          width="136"
          height="136"
          fill={theme === "入门" ? "#b4e7d7" : theme === "气息" ? "#ffd7a9" : "#c0c4eb"}
        />
        <g transform="translate(-52 0)">
          <svg width="200" height="136" aria-hidden="true">
            <ThemeArt theme={theme} />
          </svg>
        </g>
      </svg>
    );
  if (song === "mary" || song === "bee")
    return (
      <svg viewBox="0 0 100 100" className="cover" aria-hidden="true">
        <rect width="100" height="100" fill={song === "mary" ? "#acd9c2" : "#ffe19a"} />
        <path d="M0 65Q50 45 100 73V100H0Z" fill={song === "mary" ? "#6ab18e" : "#ecae52"} />
        <path d="M0 90Q50 68 100 67V100H0Z" fill={song === "mary" ? "#3d8e7a" : "#e78b3b"} />
        {song === "mary" ? (
          <g>
            <path d="M38 77V89M55 77V89" stroke="#403f3a" strokeWidth="7" strokeLinecap="round" />
            <path
              fill="#fffcef"
              d="M17 48Q10 26 32 25Q43 6 60 22Q85 19 79 45Q94 65 70 72Q55 93 39 78Q12 86 16 65Q2 57 17 48"
            />
            <path
              fill="#494840"
              d="M50 37Q32 28 31 44Q32 55 46 48Q41 71 61 70Q81 70 77 48Q89 53 91 45Q91 32 73 38Q63 48 50 37"
            />
            <circle cx="54" cy="53" r="2.5" fill="white" />
            <circle cx="69" cy="53" r="2.5" fill="white" />
          </g>
        ) : (
          <g transform="rotate(-18 50 50)">
            <ellipse cx="41" cy="31" rx="14" ry="20" fill="#fffdf4" />
            <ellipse cx="60" cy="33" rx="12" ry="18" fill="#fffae2" />
            <rect x="16" y="34" width="70" height="45" rx="23" fill="#69402d" />
            <path d="M34 35Q25 58 34 78H45Q36 57 45 34" fill="#ffc344" />
            <ellipse cx="68" cy="56" rx="21" ry="22" fill="#ffc344" />
            <circle cx="65" cy="53" r="3.5" fill="#583828" />
            <circle cx="82" cy="53" r="3.5" fill="#583828" />
            <path stroke="#69402d" strokeWidth="2" fill="none" d="M69 61q5 6 9 0" />
          </g>
        )}
      </svg>
    );
  const colors = covers[song] ?? ["#566f86", "#9ab7ae", "#f7dfac"];
  return (
    <svg viewBox="0 0 100 100" className="cover" aria-hidden="true">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2=".3" y2="1">
          {colors.map((color, i) => (
            <stop key={color} offset={i / 2} stopColor={color} />
          ))}
        </linearGradient>
      </defs>
      <path fill={`url(#${id})`} d="M0 0h100v100H0z" />
      <g fill="#fff2c1">
        {[
          [12, 15],
          [33, 23],
          [81, 36],
          [43, 8],
          [47, 46],
          [89, 18],
          [66, 11],
          [10, 40],
          [26, 52],
          [38, 41],
          [77, 56],
          [93, 47],
          [51, 25],
        ].map(([x, y]) => (
          <circle key={x} cx={x} cy={y} r="1.05" />
        ))}
        <path d="M25 25Q25 32 32 33Q25 34 25 42Q24 34 17 33Q24 32 25 25M78 9Q78 15 83 16Q78 17 78 22Q77 17 72 16Q77 15 78 9" />
        {song === "star" ? (
          <path d="M59 15a17 17 0 1 0 19 25 18 18 0 0 1-19-25" fill="#ffdd91" />
        ) : (
          <circle cx="63" cy="33" r="16" />
        )}
      </g>
      <path d="M0 52Q20 48 49 67Q70 47 100 49V100H0" fill="#a7d1bb" />
      <path d="M0 56Q23 54 58 76L100 62v38H0" fill="#609d8b" />
      <path d="M0 94Q63 52 100 56V100H0" fill="#306d68" />
      <path d="M0 66Q47 82 100 97V100H0" fill="#194e4c" />
      <path d="M85 49l-5 18h3l-6 9h16l-6-9h3ZM12 59 5 79h14ZM24 57 16 83h16Z" fill="#183f43" />
      <path d="M0 93q56 7 100-21v28H0" fill="#113e42" />
    </svg>
  );
}

export const fingeringDescriptions = shapes.map((holes) =>
  fingers.map((f, i) => f + (holes[i] === "1" ? "盖" : "开")).join("，"),
);

// Same player perspective and finger order as the large diagram, with thumbs below the body.
const noteHoles = [
  [12, 27],
  [15, 12],
  [29, 12],
  [32, 27],
  [8, 45],
  [36, 45],
] as const;

export const NoteDiagram = memo(function NoteDiagram({ pitch }: { pitch: number }) {
  return (
    <svg className="note-diagram" viewBox="0 0 44 54" aria-hidden="true">
      <path
        d="M22 1.5C10 1.5 2 10.6 2 22c0 8.5 4 14 11.3 17.8 1.7.9 2.1 2.2 2.5 4.3l1.2 6.3q.4 2 2.5 2h5q2.1 0 2.5-2l1.2-6.3c.4-2.1.8-3.4 2.5-4.3C38 36 42 30.5 42 22 42 10.6 34 1.5 22 1.5Z"
        fill="#b7e6d8"
        stroke="#548e81"
        strokeWidth="1.3"
      />
      {noteHoles.map(([x, y], i) => (
        <circle
          key={x}
          cx={x}
          cy={y}
          r="5.25"
          fill={shapes[pitch]?.[i] === "1" ? "#103f38" : "#fff"}
          stroke="#164c43"
          strokeWidth="1.4"
        />
      ))}
    </svg>
  );
});

export function Diagram({
  pitch,
  next,
  plain = false,
}: {
  pitch: number;
  next: number;
  plain?: boolean;
}) {
  const uid = useId();
  const holes = shapes[pitch] ?? "";
  const target = shapes[next] ?? "";
  const fill = (id: string) => `url(#${uid}-${id})`;
  const body =
    "M131 19Q131 13 139 13H181Q189 13 189 19L190 40C191 48 202 48 218 56C247 70 267 100 263 131C258 167 222 192 160 201C98 192 62 167 57 131C53 100 73 70 102 56C118 48 129 48 130 40Z";
  return (
    <svg
      className="instrument"
      viewBox="0 0 320 267"
      role="img"
      aria-label={plain ? "指法已隐藏" : fingeringDescriptions[pitch]}
    >
      <defs>
        <radialGradient id={`${uid}-body`} cx=".38" cy=".26" r=".78">
          <stop stopColor="#f1fff5" />
          <stop offset=".34" stopColor="#d4f1e5" />
          <stop offset=".74" stopColor="#9ad9c7" />
          <stop offset=".93" stopColor="#69b7a6" />
          <stop offset="1" stopColor="#469788" />
        </radialGradient>
        <linearGradient id={`${uid}-lip`} x2="1" y2="0">
          <stop stopColor="#82bfad" />
          <stop offset=".34" stopColor="#e4fff0" />
          <stop offset=".72" stopColor="#b7e9d7" />
          <stop offset="1" stopColor="#79beaa" />
        </linearGradient>
        <linearGradient id={`${uid}-hole`} x2=".3" y2="1">
          <stop stopColor="#226256" />
          <stop offset="1" stopColor="#0f403d" />
        </linearGradient>
        <filter id={`${uid}-shadow`} x="-40%" width="180%" y="-80%" height="260%">
          <feGaussianBlur stdDeviation="7" />
        </filter>
      </defs>
      <ellipse
        cx="162"
        cy="191"
        rx="71"
        ry="9"
        fill="#19614e"
        opacity=".19"
        filter={fill("shadow")}
      />
      <path d={body} fill={fill("body")} stroke="#76b7a5" strokeWidth="1.4" />
      <path d="M131 38V19Q131 13 140 13H180Q189 13 189 19V38Q160 41 131 38" fill={fill("lip")} />
      <path
        d="M134 17Q160 14 186 17M131 38Q160 42 189 38"
        fill="none"
        stroke="white"
        opacity=".72"
        strokeWidth="3"
      />
      <path d="M132 34Q160 38 188 34" fill="none" stroke="#d4aa5c" strokeWidth="3" />
      <path
        d="M69 103Q77 70 117 58"
        fill="none"
        stroke="#f6fff4"
        strokeWidth="6"
        opacity=".68"
        strokeLinecap="round"
      />
      <path
        d="M68 146Q86 181 160 192Q234 181 252 146"
        fill="none"
        stroke="#d9fff0"
        strokeWidth="1.8"
        opacity=".7"
      />
      <g fill="#318a77" opacity=".7">
        <path d="M160 132Q158 146 147 148Q158 150 160 164Q162 150 173 148Q162 146 160 132M141 139l3 4 3-4-3-4ZM179 139l-3 4-3-4 3-4Z" />
        <circle cx="160" cy="173" r="2" />
      </g>
      <g fill="#637f78" fontSize="13" fontWeight="500" textAnchor="middle">
        <text x="23" y="113">
          左手
        </text>
        <text x="297" y="113">
          右手
        </text>
        <text x="68" y="244">
          左拇指
        </text>
        <text x="252" y="244">
          右拇指
        </text>
      </g>
      <path d="M98 239h15m94 0h15" stroke="#abccc1" strokeDasharray="3 3" />
      {(
        [
          [97, 120],
          [134, 87],
          [186, 87],
          [223, 120],
          [132, 239],
          [188, 239],
        ] as const
      ).map(([x, y], i) => {
        const covered = holes[i] === "1";
        const change = target[i] !== holes[i];
        return (
          <g key={x} transform={`translate(${x} ${y})`}>
            <circle r="18.5" fill="#fff" opacity=".68" cy="1.6" />
            <circle r="18" fill={i < 4 ? "#64ae9e" : "#bee1d7"} />
            <circle
              r="15.7"
              fill={plain ? "#abd6ca" : covered ? fill("hole") : "#fff"}
              stroke={plain ? "none" : "#287c6e"}
              strokeWidth="1.6"
            />
            {change && !plain && (
              <circle r="21" fill="none" stroke="#e8ab40" strokeWidth="3" strokeDasharray="5 3" />
            )}
          </g>
        );
      })}
    </svg>
  );
}
