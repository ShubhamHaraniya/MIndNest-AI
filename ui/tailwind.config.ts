import type { Config } from "tailwindcss";

// Colours, shadows and radii come from CSS variables in globals.css (the "clay" tokens), so the whole
// app shares one set of design tokens and a restyle needs no per-component work.
// Tailwind's "/60" opacity modifiers need a colour it can rewrite. The tokens are CSS variables, so
// the alpha is mixed in by the browser instead: bg-danger/60 is the danger colour at 60%.
const token = (name: string) => `color-mix(in srgb, var(${name}) calc(<alpha-value> * 100%), transparent)`;

const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        bg: token("--bg"),
        surface: { DEFAULT: token("--surface"), 2: token("--surface-2"), 3: token("--surface-3") },
        ink: token("--text"),
        muted: token("--text-muted"),
        faint: token("--text-faint"),
        border: { DEFAULT: token("--border"), strong: token("--border-strong") },
        primary: {
          DEFAULT: token("--primary"),
          hover: token("--primary-hover"),
          soft: token("--primary-soft"),
        },
        brand: token("--brand"),
        "on-primary": token("--on-primary"),
        accent: { DEFAULT: token("--accent"), soft: token("--accent-soft") },
        success: { DEFAULT: token("--success"), soft: token("--success-soft") },
        warning: { DEFAULT: token("--warning"), soft: token("--warning-soft") },
        danger: { DEFAULT: token("--danger"), soft: token("--danger-soft") },
        info: { DEFAULT: token("--info"), soft: token("--info-soft") },
      },
      // Clay is round: controls 18px, cards 28px. Older rounded-* classes map onto this scale.
      borderRadius: {
        none: "0",
        sm: "10px",
        DEFAULT: "12px",
        md: "12px",
        lg: "14px",
        xl: "18px",
        "2xl": "22px",
        "3xl": "28px",
        card: "var(--radius-card)",
        control: "var(--radius-control)",
      },
      // Raised clay (card), lifted clay (pop, lift), a smaller object (sm), pressed in (inset), and the
      // action colour raised or pushed down.
      boxShadow: {
        card: "var(--shadow-clay)",
        sm: "var(--shadow-clay-sm)",
        pop: "var(--shadow-clay-lg)",
        lift: "var(--shadow-clay-lg)",
        inset: "var(--shadow-clay-inset)",
        primary: "var(--shadow-clay-primary)",
        pressed: "var(--shadow-clay-pressed)",
        focus: "var(--shadow-focus)",
      },
      fontFamily: {
        display: ['"Bricolage Grotesque Variable"', '"Noto Sans Devanagari Variable"', '"Noto Sans Gujarati Variable"', "system-ui", "sans-serif"],
      },
      keyframes: {
        shimmer: { "100%": { transform: "translateX(100%)" } },
        "fade-in": { from: { opacity: "0" }, to: { opacity: "1" } },
        "slide-up": { from: { opacity: "0", transform: "translateY(10px)" }, to: { opacity: "1", transform: "translateY(0)" } },
        "pop-in": { from: { opacity: "0", transform: "scale(0.96) translateY(-4px)" }, to: { opacity: "1", transform: "scale(1) translateY(0)" } },
        "toast-in": { from: { opacity: "0", transform: "translateY(12px) scale(0.97)" }, to: { opacity: "1", transform: "translateY(0) scale(1)" } },
        float: { "0%,100%": { transform: "translateY(0)" }, "50%": { transform: "translateY(-8px)" } },
        breathe: { "0%,100%": { transform: "scale(1)" }, "50%": { transform: "scale(1.05)" } },
        squish: { "0%": { transform: "scale(1)" }, "40%": { transform: "scale(0.94, 1.04)" }, "100%": { transform: "scale(1)" } },
      },
      animation: {
        "fade-in": "fade-in 0.3s ease-out both",
        "slide-up": "slide-up 0.45s cubic-bezier(0.22, 1, 0.36, 1) both",
        "pop-in": "pop-in 0.26s cubic-bezier(0.34, 1.3, 0.5, 1) both",
        "toast-in": "toast-in 0.3s cubic-bezier(0.22, 1, 0.36, 1) both",
        float: "float 6s ease-in-out infinite",
        breathe: "breathe 3.2s ease-in-out infinite",
        squish: "squish 0.35s cubic-bezier(0.34, 1.4, 0.5, 1) both",
      },
    },
  },
  plugins: [],
};

export default config;
