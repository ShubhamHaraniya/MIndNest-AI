/* Drawn faces for the landing and sign-in pages: one small, consistent family you can mix (skin, hair, shirt, extras).
   They stand for "every kind of learner"; they are not real people. */

const SKIN = {
  light: { f: "#f6cfae", s: "#e0a982" },
  tan: { f: "#e8aa84", s: "#cf8d63" },
  brown: { f: "#c98258", s: "#ae6a41" },
  deep: { f: "#8d5a3b", s: "#744628" },
} as const;

export type AvatarProps = {
  skin?: keyof typeof SKIN;
  hair?: string;
  style?: "bob" | "spiky" | "braids" | "curly" | "bun" | "short";
  shirt?: string;
  extra?: "glasses" | "headphones" | "cap" | "none";
  extraColor?: string;
  bg?: string;
  /** Close-up for round frames (default). Pass false for a bust that sits on the bottom edge of something. */
  crop?: boolean;
  className?: string;
};

export function Avatar({ skin = "tan", hair = "#2a2140", style = "bob", shirt = "#1f2f6b", extra = "none", extraColor = "#ffb800", bg = "transparent", crop = true, className = "" }: AvatarProps) {
  const sk = SKIN[skin];
  const dark = "#231b3a";
  return (
    <svg viewBox={crop ? "28 32 144 144" : "0 0 200 200"} aria-hidden focusable="false" className={className} style={{ background: bg }}>
      {/* hair behind */}
      {style === "bob" && <path d="M62 98C54 54 76 38 100 38s46 16 38 60l4 30c-14 8-70 8-84 0Z" fill={hair} />}
      {style === "braids" && (
        <g fill={hair}>
          <path d="M62 98C56 54 78 38 100 38s44 16 38 60l4 22H58Z" />
          {[130, 146, 162].map((y, i) => (
            <g key={y}>
              <ellipse cx={58 - i * 2} cy={y} rx={8 - i} ry={9} />
              <ellipse cx={142 + i * 2} cy={y} rx={8 - i} ry={9} />
            </g>
          ))}
        </g>
      )}
      {style === "curly" && (
        <g fill={hair}>
          {[
            [100, 44], [78, 50], [122, 50], [62, 68], [138, 68], [56, 92], [144, 92], [62, 114], [138, 114], [100, 40],
          ].map(([x, y], i) => (
            <circle key={i} cx={x} cy={y} r={i % 2 ? 17 : 19} />
          ))}
        </g>
      )}
      {style === "bun" && <circle cx="100" cy="38" r="17" fill={hair} />}

      {/* shoulders and neck */}
      <path d="M22 200c4-42 40-54 78-54s74 12 78 54Z" fill={shirt} />
      <path d="M82 150q18 20 36 0" fill="none" stroke="rgba(0,0,0,.14)" strokeWidth="3" strokeLinecap="round" />
      <rect x="88" y="120" width="24" height="34" rx="11" fill={sk.s} />

      {/* head */}
      <circle cx="66" cy="98" r="7.5" fill={sk.f} />
      <circle cx="134" cy="98" r="7.5" fill={sk.f} />
      <ellipse cx="100" cy="94" rx="34" ry="40" fill={sk.f} />

      {/* hair in front */}
      {style === "bob" && <path d="M64 86C64 58 88 48 110 54c16 4 26 16 26 34-12-18-38-22-72-2Z" fill={hair} />}
      {style === "spiky" && <path d="M64 84 60 60l15 7 5-22 14 15 10-21 9 20 15-13 3 22 12-6-4 25C126 70 82 66 64 84Z" fill={hair} />}
      {style === "braids" && <path d="M64 90c0-30 24-42 36-42s36 12 36 42c-12-22-28-30-36-32-8 2-24 10-36 32Z" fill={hair} />}
      {style === "curly" && (
        <g fill={hair}>
          {[74, 90, 106, 122].map((x, i) => (
            <circle key={x} cx={x} cy={62 + (i % 2) * 3} r="12" />
          ))}
        </g>
      )}
      {style === "bun" && <path d="M64 90c0-34 24-44 36-44s36 10 36 44c-12-22-28-30-36-30s-24 8-36 30Z" fill={hair} />}
      {style === "short" && <path d="M64 90c-4-36 20-46 40-44 20 2 34 16 32 44-8-16-24-22-38-20-14 2-26 8-34 20Z" fill={hair} />}

      {/* face */}
      <path d="M79 86q8-5 16 0M105 86q8-5 16 0" fill="none" stroke={style === "spiky" || style === "short" ? hair : dark} strokeWidth="3.4" strokeLinecap="round" />
      <ellipse cx="87" cy="98" rx="3" ry="3.8" fill={dark} />
      <ellipse cx="113" cy="98" rx="3" ry="3.8" fill={dark} />
      <path d="M100 102q-3 7 1 9" fill="none" stroke={sk.s} strokeWidth="2.6" strokeLinecap="round" />
      <path d="M90 116q10 9 20 0" fill="none" stroke="#a24b3c" strokeWidth="3.2" strokeLinecap="round" />
      <circle cx="78" cy="110" r="6" fill="#ff7a7a" opacity=".2" />
      <circle cx="122" cy="110" r="6" fill="#ff7a7a" opacity=".2" />

      {/* extras */}
      {extra === "glasses" && (
        <g fill="rgba(255,255,255,.22)" stroke={dark} strokeWidth="3.2">
          <circle cx="87" cy="98" r="13" />
          <circle cx="113" cy="98" r="13" />
          <path d="M99 97q1-2 2 0M74 96l-8-2M126 96l8-2" fill="none" strokeLinecap="round" />
        </g>
      )}
      {extra === "headphones" && (
        <g fill="none" stroke={extraColor} strokeWidth="7" strokeLinecap="round">
          <path d="M62 92C58 40 142 40 138 92" />
          <rect x="53" y="88" width="14" height="26" rx="7" fill={extraColor} stroke="none" />
          <rect x="133" y="88" width="14" height="26" rx="7" fill={extraColor} stroke="none" />
        </g>
      )}
      {extra === "cap" && (
        <g fill={extraColor}>
          <path d="M62 80C62 40 138 40 138 80Z" />
          <rect x="56" y="76" width="88" height="11" rx="5.5" />
        </g>
      )}
    </svg>
  );
}
