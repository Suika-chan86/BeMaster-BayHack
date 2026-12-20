export function ThemeArt({ theme }: { theme: string }) {
  if (theme === "入门")
    return (
      <svg viewBox="0 0 200 136" aria-hidden="true">
        <circle cx="144" cy="48" r="32" fill="#fff4bc" />
        <path
          fill="#fff"
          d="M3 51q11-7 20-6c11-21 35-19 43-6q16-2 22 8l18 3Zm121-28q11-6 22-4c12-15 31-19 45-2l9-2v10Z"
        />
        <path fill="#96d5c7" d="M0 95Q33 83 61 89Q128 51 164 66L200 49V136H0" />
        <path fill="#6bb4a1" d="M0 102Q85 65 162 87L200 70V136H0" />
        <path fill="#fffce9" d="M97 96L105 45H126L136 96Z" />
        <path fill="#facb81" d="M118 49L124 96H136L126 47Z" />
        <path fill="#bd603e" d="M93 51L115 29L135 51Z" />
        <path fill="#276d68" d="M108 92V80a5 5 0 1 1 10 0v12ZM110 59h6v7h-6Z" />
        <g
          transform="translate(114 46) rotate(30)"
          fill="#fffcf0"
          stroke="#9f6345"
          strokeWidth="1.6"
        >
          {[0, 90, 180, 270].map((turn) => (
            <path key={turn} transform={`rotate(${turn})`} d="M0 0V-43H-8V-15L0-9" />
          ))}
          <circle r="4" fill="#f0a062" />
        </g>
        <path fill="#338d76" d="M163 109V72l-8 3 13-40 15 39-9-3v35Z" />
        <path fill="#94c670" d="M0 102Q132 73 200 97V136H0" />
        <path fill="#469d77" d="M0 105Q111 124 200 82V136H0" />
        <path fill="#287b69" d="M62 136Q146 128 201 96V136Z" />
        <path fill="#ffe486" d="M103 89Q86 95 106 99T78 110L94 111Q131 102 108 98T106 89Z" />
        <g fill="#fff1ab">
          {[27, 46, 71, 89, 136, 147, 161, 176, 184, 192].map((x) => (
            <circle key={x} cx={x} cy={106 + (x % 23)} r={(x % 2) + 1.4} />
          ))}
        </g>
      </svg>
    );
  if (theme === "气息")
    return (
      <svg viewBox="0 0 200 136" aria-hidden="true">
        <circle fill="#ffbf6a" cx="132" cy="62" r="42" />
        <path
          stroke="#bf7148"
          strokeWidth="2"
          fill="none"
          d="M60 45q5-1 9 4 3-6 10-6M39 32q5 0 8 4 3-5 8-5M167 30q5-1 9 4 5-6 10-5"
        />
        <path fill="#fff9e2" d="M77 55l68-4 44 5ZM38 63l53-4 75 3Z" />
        <path fill="#f7b89a" d="M0 86L47 68 95 88 166 67 200 69V136H0Z" />
        <path fill="#e08468" d="M0 87L20 83 115 90 199 65V136H0Z" />
        <path fill="#ffcc8c" d="M0 87H200V136H0Z" />
        <path
          fill="#fff1bf"
          d="M82 88H162L131 93 161 97 112 99 155 101 90 106 100 111 47 115 90 108 62 105 100 102 85 97 123 93Z"
        />
        <path fill="#fffcf3" d="M123 39V93H84Q111 78 123 39M127 55L149 93H127Z" />
        <path fill="#bb6047" d="M82 96H156L146 104H92Z" />
        <path fill="#d77862" d="M0 119Q27 109 107 125T200 108V136H0Z" />
        <path fill="#ae5446" d="M37 136Q118 136 200 110V136Z" />
      </svg>
    );
  return (
    <svg viewBox="0 0 200 136" aria-hidden="true">
      <circle cx="126" cy="60" r="46" fill="#ffeed2" />
      <circle cx="142" cy="42" r="39" fill="#c0c4eb" />
      <path
        fill="#fff"
        d="M62 23l3 9 8 2-8 2-3 9-2-9-9-2 9-2ZM169 45l2 7 6 2-6 2-2 7-2-7-7-2 7-2Z"
      />
      <g fill="white">
        {[27, 42, 68, 85, 123, 157, 177, 192].map((x) => (
          <circle key={x} cx={x} cy={12 + (x % 53)} r="1.7" />
        ))}
      </g>
      <path fill="#939ed4" d="M0 94L45 69 65 78 105 61 145 83 200 57V136H0Z" />
      <path fill="#7387bf" d="M0 86Q95 78 138 106L200 75V136H0Z" />
      <path fill="#f8f1de" d="M88 109V75H125V109H106V58H136V109H149V76H166V109Z" />
      <path
        fill="#435284"
        d="M81 77L98 51 110 77ZM101 60L122 29 142 60ZM143 77L157 48 172 77ZM119 99V84a5 5 0 1 1 10 0v15ZM115 65h4v8h-4ZM126 65h4v8h-4Z"
      />
      <path fill="#45588d" d="M0 104Q86 122 200 87V136H0Z" />
      <path
        fill="#324772"
        d="M0 114Q68 114 200 133V136H0ZM167 103L178 83 172 85 182 59 193 85 187 83 200 106Z"
      />
    </svg>
  );
}
