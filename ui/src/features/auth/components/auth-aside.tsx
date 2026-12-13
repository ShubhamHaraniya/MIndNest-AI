"use client";

import { Check } from "lucide-react";
import { usePathname } from "next/navigation";

import { Avatar } from "@/shared/fx/avatars";
import { Dots, Rings, Scallop, Sparkle, Squiggle } from "@/shared/fx/deco";
import { useT } from "@/shared/i18n/client";
import { Rich } from "@/shared/fx/vc";

/* The purple panel beside the forms (laptop only). Each page gets its own message, so it never repeats the landing page:
   sign in = "pick up where you left off", sign up = "ready in one minute", the password pages = reassurance.
   The panel is decorative. It shrinks gracefully on short screens: the picture goes first, the words stay. */
const STEPS = [
  ["auth.s1", "auth.s1d"],
  ["auth.s2", "auth.s2d"],
  ["auth.s3", "auth.s3d"],
] as const;
const PLAN = ["auth.plan1", "auth.plan2", "auth.plan3"] as const;
const SHORT = "[@media(max-height:700px)]:hidden";

export function AuthAside() {
  const t = useT();
  const path = usePathname() ?? "";
  const kind = path.startsWith("/login") ? "login" : path.startsWith("/signup") ? "signup" : "help";

  const head = {
    login: { h: t("auth.loginH"), sub: t("auth.loginSub") },
    signup: { h: t("auth.signupH"), sub: t("auth.signupSub") },
    help: { h: t("auth.helpH"), sub: t("auth.helpSub") },
  }[kind];

  return (
    <aside aria-hidden className="relative hidden min-h-0 min-w-0 flex-col overflow-hidden rounded-[40px] bg-[var(--vc-primary)] text-white lg:flex">
      <Dots className="absolute right-10 top-9 h-16 w-16 text-white/25" color="currentColor" />
      <Squiggle className="absolute -left-6 bottom-20 h-12 w-32 -rotate-12 text-white/15" width={20} />
      <Rings className="absolute -right-2 top-[46%] h-[110px] w-[110px] text-white/20" color="currentColor" />

      <div className="relative z-10 px-12 pt-12 xl:px-14">
        <h2 className="max-w-[16ch] text-[38px] leading-[1.25] [text-wrap:balance] xl:text-[46px]">
          <Rich text={head.h} tone="dark" />
        </h2>
        <p className="mt-4 max-w-[36ch] text-[15.5px] leading-relaxed text-white/80">{head.sub}</p>
      </div>

      {kind === "signup" ? (
        <div className="relative z-10 mt-8 grid gap-3 px-12 xl:px-14 [@media(max-height:700px)]:mt-5">
          {STEPS.map(([title, body], i) => {
            const n = i + 1;
            return (
            <div key={n} className="flex max-w-[400px] items-center gap-4 rounded-full bg-white/12 py-2.5 pl-2.5 pr-6 ring-1 ring-white/20" style={{ marginLeft: `${(n - 1) * 28}px` }}>
              <Scallop className="h-[52px] w-[52px] shrink-0">
                <b className="text-[18px] text-[var(--vc-primary)]">{n}</b>
              </Scallop>
              <span className="leading-tight">
                <b className="block text-[16px]">{t(title)}</b>
                <span className="text-[13px] text-white/75">{t(body)}</span>
              </span>
            </div>
            );
          })}
        </div>
      ) : null}

        <div className="relative mt-auto min-h-0 flex-1">
          <span className="absolute bottom-[-16%] left-1/2 aspect-square -translate-x-1/2 rounded-full bg-[var(--vc-sun2)]" style={{ height: "min(420px, 84%)" }} />
          <Avatar
            skin={kind === "login" ? "brown" : "tan"}
            hair="#2a2140"
            style={kind === "login" ? "bob" : "bun"}
            shirt="#ffffff"
            extra="glasses"
            crop={false}
            className="absolute bottom-0 left-1/2 h-[90%] w-auto -translate-x-1/2"
          />
          <Sparkle className="vc-twinkle absolute left-[14%] top-[16%]" size={28} color="#fff" />

          {kind === "login" ? (
            <>
              <div className={`vc-float absolute left-[6%] top-[14%] w-[240px] rounded-2xl bg-white px-4 py-3 text-[var(--vc-ink)] shadow-[0_20px_40px_-18px_rgba(10,14,50,.6)] ${SHORT}`}>
                <span className="text-[11px] font-bold uppercase tracking-wide text-[var(--vc-primary)]">{t("auth.continueLabel")}</span>
                <b className="mt-0.5 block text-[15px]">{t("landing.chip1T")}</b>
                <span className="text-[12px] text-[var(--vc-text)]">{t("landing.chip1D")}</span>
                <i className="mt-2.5 block h-2 rounded-full bg-[var(--vc-lav)]">
                  <b className="block h-full w-[62%] rounded-full bg-[var(--vc-primary)]" />
                </i>
              </div>
              <div className={`vc-float absolute bottom-[10%] right-[6%] w-[236px] rounded-2xl bg-white px-4 py-3.5 text-[var(--vc-ink)] shadow-[0_20px_40px_-18px_rgba(10,14,50,.6)] [animation-delay:1.6s] ${SHORT}`}>
                <b className="text-[14px]">{t("auth.planTitle")}</b>
                <ul className="mt-2 grid gap-1.5 text-[13px]">
                  {PLAN.map((key, i) => {
                    const n = i + 1;
                    return (
                    <li key={n} className="flex items-center gap-2.5">
                      <span className={`grid h-[18px] w-[18px] shrink-0 place-items-center rounded-full ${n < 3 ? "bg-[var(--vc-primary)] text-white" : "border-2 border-[var(--vc-lav2)]"}`}>
                        {n < 3 ? <Check className="h-3 w-3" strokeWidth={3.4} /> : null}
                      </span>
                      <span className={n < 3 ? "text-[var(--vc-text)] line-through decoration-[var(--vc-lav2)]" : "font-semibold"}>{t(key)}</span>
                    </li>
                    );
                  })}
                </ul>
              </div>
            </>
          ) : null}
        </div>
    </aside>
  );
}
