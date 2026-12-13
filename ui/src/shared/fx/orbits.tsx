"use client";

import { useEffect, useRef } from "react";

export type OrbitTone = "lime" | "lav" | "sun" | "mint";

/** A small solar system for dark panels: tilted ellipses with planets riding them, a glowing core and a few stars.
 *  Pure decoration (hidden from screen readers). The rings drift a little toward the pointer, and everything holds
 *  still when the visitor prefers reduced motion. Place it inside a `relative overflow-hidden` parent; set
 *  `--cx` / `--cy` on it (for example style={{ "--cx": "80%" }}) to move the core. */
export function Orbits({ tone = "lime", className = "", parallax = true }: { tone?: OrbitTone; className?: string; parallax?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    const host = el?.parentElement;
    if (!el || !host || !parallax || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let frame = 0;
    const move = (event: PointerEvent) => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const box = host.getBoundingClientRect();
        el.style.setProperty("--px", ((event.clientX - box.left) / box.width - 0.5).toFixed(3));
        el.style.setProperty("--py", ((event.clientY - box.top) / box.height - 0.5).toFixed(3));
      });
    };
    host.addEventListener("pointermove", move);
    return () => {
      host.removeEventListener("pointermove", move);
      cancelAnimationFrame(frame);
    };
  }, [parallax]);

  return (
    <div ref={ref} aria-hidden className={`orbits orbits-${tone} ${className}`}>
      <div className="orb-core" />
      {[1, 2, 3, 4].map((n) => (
        <div key={n} className={`orb-ring orb-r${n}`}>
          <i className="orb-planet" />
        </div>
      ))}
      {[1, 2, 3, 4, 5].map((n) => (
        <span key={n} className={`orb-star s${n}`} />
      ))}
    </div>
  );
}
