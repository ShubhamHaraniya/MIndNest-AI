"use client";

import { BookOpen, FileText, Sparkles } from "lucide-react";
import { motion, useMotionValue, useReducedMotion, useSpring, useTransform } from "motion/react";
import type { PointerEvent } from "react";

import { Parallax } from "@/shared/motion/motion";

const EASE: [number, number, number, number] = [0.22, 1, 0.36, 1];

/** A plump clay ball: a light spot top-left, the tint deepening toward the far side, a soft shadow below.
 *  Pure decoration. */
export function ClayOrb({ className = "h-16 w-16", tone = "teal" }: { className?: string; tone?: "teal" | "coral" | "amber" | "sage" | "sky" }) {
  return (
    <span
      aria-hidden
      className={`block rounded-full ${className}`}
      style={{
        background: `radial-gradient(circle at 30% 26%, rgba(255,255,255,0.95) 0%, var(--clay-${tone}-a) 30%, var(--clay-${tone}-b) 100%)`,
        boxShadow: "var(--shadow-clay)",
      }}
    />
  );
}

/** The hero's showpiece: a labelled sample conversation drawn as three layers of clay that tilt a few
 *  degrees toward the pointer. It is a sample, not a real answer, and says so. */
export function HeroVisual({
  label,
  question,
  answer,
  source,
  noteTitle,
  chip,
}: {
  label: string;
  question: string;
  answer: string;
  source: string;
  noteTitle: string;
  chip: string;
}) {
  const reduce = useReducedMotion();
  const px = useMotionValue(0);
  const py = useMotionValue(0);
  const rx = useSpring(useTransform(py, [-0.5, 0.5], [5, -5]), { stiffness: 120, damping: 18 });
  const ry = useSpring(useTransform(px, [-0.5, 0.5], [-7, 7]), { stiffness: 120, damping: 18 });
  const backX = useTransform(px, [-0.5, 0.5], [14, -14]);
  const backY = useTransform(py, [-0.5, 0.5], [10, -10]);
  const frontX = useTransform(px, [-0.5, 0.5], [-12, 12]);
  const frontY = useTransform(py, [-0.5, 0.5], [-8, 8]);

  function onMove(event: PointerEvent<HTMLDivElement>) {
    if (reduce) return;
    const box = event.currentTarget.getBoundingClientRect();
    px.set((event.clientX - box.left) / box.width - 0.5);
    py.set((event.clientY - box.top) / box.height - 0.5);
  }
  function onLeave() {
    px.set(0);
    py.set(0);
  }

  return (
    <div className="relative mx-auto w-full max-w-[34rem] text-ink [perspective:1200px]" onPointerMove={onMove} onPointerLeave={onLeave}>
      {/* back layer: a note card */}
      <motion.div
        aria-hidden
        style={{ x: backX, y: backY }}
        initial={{ opacity: 0, scale: 0.94 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: 0.9, ease: EASE, delay: 0.35 }}
        className="clay-amber absolute -right-3 -top-8 hidden w-52 rounded-3xl p-4 sm:block"
      >
        <span className="clay-sm flex h-9 w-9 items-center justify-center rounded-xl text-accent">
          <FileText className="h-4 w-4" aria-hidden />
        </span>
        <p className="mt-3 text-xs font-medium text-ink">{noteTitle}</p>
        <div className="mt-2 space-y-1.5">
          <span className="clay-inset block h-2 w-full rounded-full" />
          <span className="clay-inset block h-2 w-4/5 rounded-full" />
          <span className="clay-inset block h-2 w-3/5 rounded-full" />
        </div>
      </motion.div>

      {/* middle layer: the conversation */}
      <motion.figure
        style={reduce ? undefined : { rotateX: rx, rotateY: ry, transformStyle: "preserve-3d" }}
        initial={{ opacity: 0, y: 28 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.9, ease: EASE, delay: 0.2 }}
        className="clay-pop relative overflow-hidden rounded-[36px]"
      >
        <figcaption className="flex items-center gap-2 border-b border-border px-6 py-3.5 text-xs text-muted">
          <span className="flex gap-1.5" aria-hidden>
            <ClayOrb tone="coral" className="h-3 w-3" />
            <ClayOrb tone="amber" className="h-3 w-3" />
            <ClayOrb tone="sage" className="h-3 w-3" />
          </span>
          <span className="ml-1">{label}</span>
        </figcaption>
        <div className="space-y-4 p-6 text-sm">
          <motion.p
            initial={{ opacity: 0, x: 16 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ duration: 0.6, ease: EASE, delay: 0.7 }}
            className="clay-primary ml-auto w-fit max-w-[85%] rounded-3xl rounded-br-lg px-5 py-3"
          >
            {question}
          </motion.p>
          <motion.p
            initial={{ opacity: 0, x: -16 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ duration: 0.6, ease: EASE, delay: 1.05 }}
            className="clay-flat max-w-[92%] rounded-3xl rounded-bl-lg px-5 py-3.5 leading-relaxed"
          >
            {answer}
          </motion.p>
          <motion.p
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, ease: EASE, delay: 1.4 }}
            className="clay-teal inline-flex items-center gap-1.5 rounded-full px-4 py-2 text-xs font-semibold text-brand"
          >
            <BookOpen className="h-3.5 w-3.5" aria-hidden />
            {source}
          </motion.p>
        </div>
      </motion.figure>

      {/* front layer: a small pulse chip */}
      <motion.div
        aria-hidden
        style={{ x: frontX, y: frontY }}
        initial={{ opacity: 0, scale: 0.9 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: 0.8, ease: EASE, delay: 1.2 }}
        className="clay-sm absolute -bottom-6 -left-4 hidden items-center gap-2 rounded-full px-4 py-2.5 text-xs sm:flex"
      >
        <span className="relative flex h-2.5 w-2.5">
          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-primary opacity-60" />
          <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-primary" />
        </span>
        <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
        <span className="text-muted">{chip}</span>
      </motion.div>
    </div>
  );
}

// ---- orbs.tsx ----

/** Clay balls behind the hero that drift at their own speed as the page scrolls. Decoration only. */
export function HeroOrbs() {
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden">
      <Parallax speed={0.2} className="absolute -left-10 top-24 hidden md:block">
        <ClayOrb tone="coral" className="h-24 w-24" />
      </Parallax>
      <Parallax speed={-0.16} className="absolute right-[8%] top-12 hidden md:block">
        <ClayOrb tone="amber" className="h-14 w-14" />
      </Parallax>
      <Parallax speed={0.12} className="absolute -right-8 top-[26rem] hidden lg:block">
        <ClayOrb tone="sage" className="h-32 w-32" />
      </Parallax>
      <Parallax speed={-0.1} className="absolute bottom-6 left-[42%] hidden lg:block">
        <ClayOrb tone="sky" className="h-10 w-10" />
      </Parallax>
    </div>
  );
}

// ---- steps.tsx ----

/** Three steps along a groove pressed into the page; a teal clay fill draws along it, left to right, as the
 *  section scrolls into view. */
export function Steps({ steps }: { steps: { title: string; body: string }[] }) {
  const tones = ["clay-teal", "clay-coral", "clay-amber"];
  return (
    <div className="relative mt-12">
      <div aria-hidden className="clay-inset absolute left-8 right-8 top-[26px] hidden h-3 rounded-full md:block">
        <motion.span
          className="clay-primary block h-full origin-left rounded-full"
          initial={{ scaleX: 0 }}
          whileInView={{ scaleX: 1 }}
          viewport={{ once: true, margin: "0px 0px -15% 0px" }}
          transition={{ duration: 1.4, ease: [0.22, 1, 0.36, 1] }}
        />
      </div>
      <ol className="grid gap-8 md:grid-cols-3 md:gap-6">
        {steps.map((step, index) => (
          <motion.li
            key={step.title}
            className="relative"
            initial={{ opacity: 0, y: 18 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, margin: "0px 0px -10% 0px" }}
            transition={{ duration: 0.6, delay: 0.15 + index * 0.18, ease: [0.22, 1, 0.36, 1] }}
          >
            <span
              className={`${tones[index % tones.length]} font-display relative z-10 flex h-14 w-14 items-center justify-center rounded-full text-xl`}
              aria-hidden
            >
              {index + 1}
            </span>
            <div className="clay mt-5 rounded-card p-6">
              <h3 className="font-display text-lg">{step.title}</h3>
              <p className="mt-2 text-sm text-muted">{step.body}</p>
            </div>
          </motion.li>
        ))}
      </ol>
    </div>
  );
}
