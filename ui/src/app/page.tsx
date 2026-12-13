import { BookOpen, CalendarCheck, FileText, KeyRound, Languages, LibraryBig, ListChecks, MessageSquareQuote, Plus, ShieldCheck, Users } from "lucide-react";
import Link from "next/link";

import { LandingNav } from "@/features/landing/components/landing-nav";
import { InView } from "@/features/landing/components/landing-stage";
import { LocaleSwitcher } from "@/shared/components/interactive";
import { Avatar, type AvatarProps } from "@/shared/fx/avatars";
import { Bubble, Burst, CurlArrow, Dots, Loops, Plus as PlusMark, Rings, Scallop, Sparkle, Spiral, Squiggle, Target, Zigzag } from "@/shared/fx/deco";
import { PillLink, Rich, VcBrand } from "@/shared/fx/vc";
import { getT } from "@/shared/i18n/server";
import { fetchMe } from "@/shared/lib/api-server";

const PEOPLE: Record<string, AvatarProps> = {
  cap: { skin: "tan", hair: "#2a2140", style: "short", shirt: "#ffb800", extra: "cap", extraColor: "#1f2f6b" },
  glasses: { skin: "brown", hair: "#2a2140", style: "bob", shirt: "#1f2f6b", extra: "glasses" },
  phones: { skin: "light", hair: "#3b2a20", style: "spiky", shirt: "#ffffff", extra: "headphones", extraColor: "#ff5d8f" },
  braids: { skin: "deep", hair: "#101731", style: "braids", shirt: "#ffb800" },
  curly: { skin: "tan", hair: "#3a2418", style: "curly", shirt: "#ff8fb1" },
  teacher: { skin: "light", hair: "#5a3a2a", style: "bun", shirt: "#1f2f6b", extra: "glasses" },
};

/* Every section but the footer fills the screen under the 64px bar, and keeps its content light. */
const FULL = "min-h-[calc(100dvh-4rem)]";
const WRAP = "mx-auto w-full max-w-[1400px] px-5 sm:px-8 lg:px-12";

export default async function LandingPage() {
  const { t, locale } = await getT();
  // The public landing page must still render if the API is briefly down.
  const user = await fetchMe().catch(() => null);
  const startHref = user ? "/dashboard" : "/signup";
  const startLabel = user ? t("landing.openApp") : t("landing.getStarted");
  const days = Array.from({ length: 7 }, (_, i) =>
    new Intl.DateTimeFormat(locale, { weekday: "short", timeZone: "UTC" }).format(new Date(Date.UTC(2026, 11, 14 + i))),
  );

  const links = [
    { id: "features", label: t("landing.navFeatures") },
    { id: "how", label: t("landing.howTitle") },
    { id: "community", label: t("landing.navCommunity") },
    { id: "who", label: t("landing.navWho") },
    { id: "faq", label: t("landing.navFaq") },
  ];
  const cards = [
    { icon: BookOpen, title: t("landing.c1T"), body: t("landing.f1Body"), box: "bg-[var(--vc-lav)]", text: "text-[var(--vc-ink)]", sub: "text-[var(--vc-text)]", deco: "rings", decoColor: "#1f2f6b" },
    { icon: MessageSquareQuote, title: t("landing.c2T"), body: t("landing.f2Body"), box: "bg-[var(--vc-primary)]", text: "text-white", sub: "text-white/80", deco: "squiggle", decoColor: "#bcc8ee" },
    { icon: ListChecks, title: t("landing.c3T"), body: t("landing.f3Body"), box: "bg-[var(--vc-sun2)]", text: "text-[var(--vc-ink)]", sub: "text-[#5f4a10]", deco: "dots", decoColor: "#ffffff" },
    { icon: FileText, title: t("landing.c4T"), body: t("landing.f4Body"), box: "bg-[var(--vc-sun2)]", text: "text-[var(--vc-ink)]", sub: "text-[#5f4a10]", deco: "squiggle", decoColor: "#ffffff" },
    { icon: CalendarCheck, title: t("landing.c5T"), body: t("landing.f5Body"), box: "bg-[var(--vc-lav)]", text: "text-[var(--vc-ink)]", sub: "text-[var(--vc-text)]", deco: "dots", decoColor: "#1f2f6b" },
    { icon: Languages, title: t("landing.c6T"), body: t("landing.f6Body"), box: "bg-[var(--vc-primary)]", text: "text-white", sub: "text-white/80", deco: "rings", decoColor: "#bcc8ee" },
  ];
  const stats = [
    { n: "3", label: t("landing.stat1L") },
    { n: "6", label: t("landing.stat2L") },
    { n: "1", label: t("landing.stat3L") },
  ];
  const faqs = [
    { q: t("landing.q1"), a: t("landing.a1") },
    { q: t("landing.q2"), a: t("landing.f6Body") },
    { q: t("landing.q3"), a: t("landing.privacyBody") },
    { q: t("landing.q4"), a: t("landing.f5Body") },
    { q: t("landing.q5"), a: t("landing.a5") },
  ];
  const comItems = [
    { icon: Users, title: t("landing.com1T"), body: t("landing.com1D") },
    { icon: FileText, title: t("landing.com2T"), body: t("landing.com2D") },
    { icon: CalendarCheck, title: t("landing.com3T"), body: t("landing.com3D") },
    { icon: LibraryBig, title: t("landing.com4T"), body: t("landing.com4D") },
  ];
  const learners = [
    { who: PEOPLE.cap, bg: "#ffd25a", title: t("landing.l1T"), sub: t("landing.l1D") },
    { who: PEOPLE.glasses, bg: "#e8ecf8", title: t("landing.l2T"), sub: t("landing.l2D") },
    { who: PEOPLE.curly, bg: "#ffc2d6", title: t("landing.l3T"), sub: t("landing.l3D") },
    { who: PEOPLE.phones, bg: "#bfe3ff", title: t("landing.l4T"), sub: t("landing.l4D") },
  ];
  const steps = [
    { n: 1, title: t("landing.step1Title"), body: t("landing.step1Body") },
    { n: 2, title: t("landing.step2Title"), body: t("landing.step2Body") },
    { n: 3, title: t("landing.step3Title"), body: t("landing.step3Body") },
  ];
  const planned = [1, 0, 1, 1, 0, 1, 0];

  return (
    <div className="vc min-h-dvh scroll-smooth overflow-x-clip bg-[#fbfcfe]">
      <LandingNav
        brand={<VcBrand />}
        compactBrand={<VcBrand compact />}
        links={links}
        signInHref={user ? null : "/login"}
        signInLabel={t("landing.signIn")}
        startHref={startHref}
        startLabel={startLabel}
        menuLabel={t("landing.menu")}
        closeLabel={t("landing.closeMenu")}
        language={<LocaleSwitcher />}
      />

      <main id="main">
        {/* ---------- 1. hero ---------- */}
        <section className={`relative flex ${FULL} flex-col items-center justify-center overflow-hidden px-5 pb-16 pt-14 text-center`}>
          {/* doodles: spirals, loops and zigzags scattered around the headline */}
          <Spiral tight width={2.6} className="vc-spin absolute left-[3%] top-[6%] hidden h-24 w-24 text-[var(--vc-primary)] lg:block" />
          <Spiral tight width={3.4} className="vc-spin absolute right-[11%] top-[7%] hidden h-14 w-14 text-[var(--vc-sun)] [animation-direction:reverse] lg:block" />
          <Spiral width={3} className="vc-spin absolute bottom-[8%] left-[7%] hidden h-20 w-20 text-[var(--vc-lav3)] lg:block" />
          <Spiral tight width={3} className="vc-spin absolute bottom-[10%] right-[8%] hidden h-24 w-24 text-[var(--vc-primary)] opacity-90 [animation-direction:reverse] lg:block" />
          <Target className="absolute right-[3%] top-[9%] hidden h-12 w-12 lg:block" />
          <Burst className="vc-twinkle absolute left-[26%] top-[11%] hidden h-14 w-14 lg:block" />
          <Zigzag className="absolute left-[15%] top-[62%] hidden h-9 w-24 -rotate-6 text-[var(--vc-sun)] lg:block" />
          <Loops className="absolute bottom-[5%] left-[28%] hidden h-12 w-44 text-[var(--vc-lav3)] lg:block" />
          <Squiggle className="absolute bottom-[14%] right-[24%] hidden h-8 w-24 rotate-6 text-[var(--vc-lav2)] lg:block" width={14} />
          <PlusMark className="vc-twinkle absolute left-[19%] top-[26%] hidden h-5 w-5 lg:block" />
          <PlusMark className="vc-twinkle absolute right-[21%] top-[22%] hidden h-4 w-4 [animation-delay:1.2s] lg:block" color="#ffb800" />
          <PlusMark className="vc-twinkle absolute bottom-[26%] left-[34%] hidden h-4 w-4 [animation-delay:.6s] lg:block" color="#8497d6" />
          <Bubble className="absolute right-[30%] top-[6%] hidden h-10 w-10 lg:block" />
          <CurlArrow className="absolute left-[17%] top-[46%] hidden h-14 w-20 rotate-[8deg] text-[var(--vc-primary)] xl:block" />
          <Sparkle className="vc-twinkle absolute right-[24%] top-[40%] hidden [animation-delay:1s] lg:block" size={20} color="#1f2f6b" />

          {/* left: a student and her question */}
          <div className="vc-float absolute left-[3%] top-[30%] hidden w-[250px] text-left xl:block">
            <div className="flex items-end gap-3">
              <Avatar {...PEOPLE.cap} bg="#dfe5f7" className="h-[84px] w-[84px] shrink-0 rounded-full bg-white p-1 ring-2 ring-[var(--vc-sun)]" />
              <div className="rounded-2xl rounded-bl-md bg-white px-4 py-3 shadow-[0_18px_36px_-16px_rgba(31,47,107,.45)]">
                <p className="text-[12px] font-bold leading-snug">{t("landing.sampleQuestion")}</p>
                <span className="mt-1.5 inline-flex items-center gap-1.5 rounded-full bg-[var(--vc-lav)] px-2.5 py-0.5 text-[11px] font-bold text-[var(--vc-primary)]">
                  <FileText className="h-3 w-3" /> {t("landing.noteHint")}
                </span>
              </div>
            </div>
          </div>
          {/* right: a quiz score and the week's plan */}
          <div className="absolute right-[3%] top-[27%] hidden w-[250px] text-left xl:block">
            <div className="vc-float flex items-center gap-3 rounded-2xl bg-white px-4 py-3 shadow-[0_18px_36px_-16px_rgba(31,47,107,.45)] [animation-delay:1.2s]">
              <svg viewBox="0 0 40 40" className="h-12 w-12 -rotate-90" focusable="false">
                <circle cx="20" cy="20" r="16" fill="none" stroke="#dfe5f7" strokeWidth="5" />
                <circle cx="20" cy="20" r="16" fill="none" stroke="#1f2f6b" strokeWidth="5" strokeLinecap="round" strokeDasharray="78 100" />
              </svg>
              <span className="leading-tight">
                <b className="block text-[14px]">{t("landing.chip3T")}</b>
                <span className="text-[12px] text-[var(--vc-text)]">{t("landing.chip3D")}</span>
              </span>
            </div>
            <div className="vc-float ml-8 mt-4 grid grid-cols-7 gap-1 rounded-2xl bg-[var(--vc-primary)] p-2.5 shadow-[0_18px_36px_-16px_rgba(31,47,107,.6)] [animation-delay:2.2s]">
              {days.map((d, i) => (
                <span key={d} className="grid justify-items-center gap-1">
                  <span className="text-[9px] font-bold text-white/80">{d.slice(0, 2)}</span>
                  <i className={`block h-7 w-[20px] rounded-md ${planned[i] ? (i === 2 ? "bg-[var(--vc-sun)]" : "bg-white") : "bg-white/25"}`} />
                </span>
              ))}
            </div>
          </div>

          <p className="rise relative mb-6 inline-flex items-center gap-2 rounded-full border border-[var(--vc-lav2)] bg-white px-4 py-1.5 text-[13px] font-bold text-[var(--vc-primary)]">
            <span className="h-2 w-2 rounded-full bg-[var(--vc-sun)]" /> {t("landing.eyebrow")}
          </p>
          <h1 className="rise relative mx-auto max-w-[17ch] text-[42px] leading-[1.14] [text-wrap:balance] sm:text-[62px] lg:text-[76px]">
            <Rich text={t("landing.h1")} underline />
          </h1>
          <p className="rise relative mx-auto mt-7 max-w-[46ch] text-[17px] leading-relaxed text-[var(--vc-text)] sm:text-[19px]">{t("landing.heroSub2")}</p>
          <div className="rise relative mt-9 flex flex-wrap items-center justify-center gap-3">
            <PillLink href={startHref}>{startLabel}</PillLink>
            {user ? null : (
              <Link href="/login" className="inline-flex h-[54px] items-center rounded-full border-[1.5px] border-[var(--vc-lav3)] bg-white px-8 text-[15.5px] font-bold transition-colors hover:border-[var(--vc-primary)]">
                {t("landing.signIn")}
              </Link>
            )}
          </div>
        </section>

        {/* ---------- 2. features: six cards ---------- */}
        <section id="features" className={`relative ${FULL} flex scroll-mt-16 items-center py-20`}>
          <Spiral tight width={2.6} className="vc-spin absolute right-[4%] top-[6%] hidden h-20 w-20 text-[var(--vc-lav3)] lg:block" />
          <Zigzag className="absolute bottom-[4%] left-[3%] hidden h-8 w-24 text-[var(--vc-sun)] lg:block" />
          <div className={WRAP}>
            <InView>
              <div className="flex flex-wrap items-end justify-between gap-6">
                <h2 className="max-w-[18ch] text-[34px] leading-[1.2] sm:text-[52px]">
                  <Rich text={t("landing.h2Features")} />
                </h2>
                <PillLink href={startHref} variant="outline">
                  {startLabel}
                </PillLink>
              </div>
            </InView>
            <div className="mt-12 grid gap-5 md:grid-cols-2 lg:grid-cols-3">
              {cards.map((c) => (
                <InView key={c.title}>
                  <article className={`group relative flex h-full min-h-[260px] flex-col justify-between overflow-hidden rounded-[32px] p-7 transition-transform duration-300 hover:-translate-y-1.5 sm:min-h-[300px] sm:p-8 ${c.box} ${c.text}`}>
                    {c.deco === "rings" ? <Rings className="absolute right-0 top-8 h-[120px] w-[120px]" color={c.decoColor} /> : null}
                    {c.deco === "dots" ? <Dots className="absolute right-6 top-8 h-[92px] w-[92px]" color={c.decoColor} /> : null}
                    {c.deco === "squiggle" ? <Squiggle className="absolute -right-6 top-10 h-[56px] w-[140px] rotate-[-24deg]" color={c.decoColor} width={20} /> : null}
                    <Scallop className="h-[72px] w-[72px]">
                      <c.icon className="h-7 w-7 text-[var(--vc-primary)]" strokeWidth={1.9} aria-hidden />
                    </Scallop>
                    <div>
                      <h3 className="text-[28px] leading-[1.12] sm:text-[30px]">
                        <Rich text={c.title} tone="inherit" />
                      </h3>
                      <p className={`mt-3 max-w-[34ch] text-[14.5px] leading-relaxed ${c.sub}`}>{c.body}</p>
                    </div>
                  </article>
                </InView>
              ))}
            </div>
          </div>
        </section>

        {/* ---------- 3. how it works: picture and three steps ---------- */}
        <section id="how" className={`relative ${FULL} flex scroll-mt-16 items-center py-20`}>
          <Loops className="absolute right-[5%] top-[7%] hidden h-12 w-44 text-[var(--vc-lav3)] lg:block" />
          <Spiral width={3} className="vc-spin absolute bottom-[6%] right-[8%] hidden h-16 w-16 text-[var(--vc-sun)] lg:block" />
          <div className={`${WRAP} grid items-center gap-16 lg:grid-cols-2 lg:gap-24`}>
            <InView>
              <h2 className="max-w-[14ch] text-[34px] leading-[1.2] sm:text-[52px]">
                <Rich text={t("landing.h2How")} underline />
              </h2>
              <ol className="mt-12 grid gap-9">
                {steps.map((s) => (
                  <li key={s.n} className="flex items-start gap-5">
                    <Scallop className="h-[58px] w-[58px] shrink-0" fill="#dfe5f7">
                      <b className="text-[20px] text-[var(--vc-primary)]">{s.n}</b>
                    </Scallop>
                    <div className="pt-1">
                      <h3 className="text-[21px] leading-snug">{s.title}</h3>
                      <p className="mt-1.5 max-w-[38ch] text-[15.5px] leading-relaxed text-[var(--vc-text)]">{s.body}</p>
                    </div>
                  </li>
                ))}
              </ol>
              <div className="mt-12">
                <PillLink href={startHref} variant="outline">
                  {startLabel}
                </PillLink>
              </div>
            </InView>

            <InView className="lg:order-first">
              <div aria-hidden className="relative mx-auto h-[400px] w-full max-w-[600px] sm:h-[520px]">
                <Squiggle className="absolute -left-4 bottom-[6%] h-14 w-32 -rotate-12 text-[var(--vc-lav2)]" width={20} />
                <Target className="absolute bottom-0 right-0 h-24 w-24 opacity-90" />
                <div className="absolute right-0 top-0 flex h-[112px] w-[90%] items-center justify-end rounded-full bg-[var(--vc-sun2)] pl-[92px] pr-4 sm:h-[136px] sm:w-[88%] sm:pl-[118px] sm:pr-6">
                  <Avatar {...PEOPLE.glasses} bg="#fff3cf" className="absolute -left-3 top-1/2 h-[116px] w-[116px] -translate-y-1/2 rounded-full ring-[5px] ring-[#fbfcfe] sm:h-[148px] sm:w-[148px] sm:ring-[6px]" />
                  <div className="rounded-2xl rounded-bl-md bg-white px-4 py-3 text-left shadow-sm">
                    <p className="text-[11px] font-bold leading-snug sm:text-[12.5px]">{t("landing.sampleQuestion")}</p>
                    <span className="mt-1.5 inline-flex items-center gap-1.5 rounded-full bg-[var(--vc-lav)] px-2.5 py-0.5 text-[11px] font-bold text-[var(--vc-primary)]">
                      <FileText className="h-3 w-3" /> {t("landing.noteHint")}
                    </span>
                  </div>
                </div>
                <div className="absolute left-0 top-[132px] flex h-[112px] w-[90%] items-center rounded-full bg-[var(--vc-lav)] pl-4 pr-[92px] sm:top-[170px] sm:h-[136px] sm:w-[88%] sm:pl-7 sm:pr-[118px]">
                  <Avatar {...PEOPLE.phones} bg="#bfe3ff" className="absolute -right-3 top-1/2 h-[116px] w-[116px] -translate-y-1/2 rounded-full ring-[5px] ring-[#fbfcfe] sm:h-[148px] sm:w-[148px] sm:ring-[6px]" />
                  <div className="flex items-center gap-3 rounded-2xl bg-white px-3 py-2.5 shadow-sm sm:px-4 sm:py-3">
                    <svg viewBox="0 0 40 40" className="h-9 w-9 -rotate-90 sm:h-11 sm:w-11" focusable="false">
                      <circle cx="20" cy="20" r="16" fill="none" stroke="#dfe5f7" strokeWidth="5" />
                      <circle cx="20" cy="20" r="16" fill="none" stroke="#1f2f6b" strokeWidth="5" strokeLinecap="round" strokeDasharray="78 100" />
                    </svg>
                    <span className="text-left leading-tight">
                      <b className="block text-[13.5px]">{t("landing.chip3T")}</b>
                      <span className="text-[11.5px] text-[var(--vc-text)]">{t("landing.chip3D")}</span>
                    </span>
                  </div>
                </div>
                <div className="absolute right-[2%] top-[264px] flex h-[112px] w-[90%] items-center justify-end rounded-full bg-[var(--vc-primary)] pl-[92px] pr-4 sm:top-[340px] sm:h-[136px] sm:w-[86%] sm:pl-[118px] sm:pr-6">
                  <Avatar {...PEOPLE.braids} bg="#ffd25a" className="absolute -left-3 top-1/2 h-[116px] w-[116px] -translate-y-1/2 rounded-full ring-[5px] ring-[#fbfcfe] sm:h-[148px] sm:w-[148px] sm:ring-[6px]" />
                  <div className="grid grid-cols-7 gap-1 rounded-2xl bg-white p-2 shadow-sm sm:p-2.5">
                    {days.map((d, i) => (
                      <span key={d} className="grid justify-items-center gap-1">
                        <span className="hidden text-[9.5px] font-bold text-[var(--vc-text)] sm:block">{d.slice(0, 3)}</span>
                        <i className={`block h-8 w-[13px] rounded-md sm:w-[22px] ${planned[i] ? (i === 2 ? "bg-[var(--vc-primary)]" : "bg-[var(--vc-lav2)]") : "bg-[var(--vc-soft)]"}`} />
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            </InView>
          </div>
        </section>

        {/* ---------- 4. community: study groups and the materials library ---------- */}
        <section id="community" className={`relative ${FULL} flex scroll-mt-16 items-center py-20`}>
          <Zigzag className="absolute right-[4%] top-[8%] hidden h-8 w-24 text-[var(--vc-sun)] lg:block" />
          <Spiral tight width={2.8} className="vc-spin absolute bottom-[6%] left-[3%] hidden h-20 w-20 text-[var(--vc-lav3)] lg:block" />
          <div className={`${WRAP} grid items-center gap-16 lg:grid-cols-2 lg:gap-24`}>
            <InView>
              <h2 className="max-w-[14ch] text-[34px] leading-[1.2] sm:text-[52px]">
                <Rich text={t("landing.h2Community")} underline />
              </h2>
              <p className="mt-6 max-w-[48ch] text-[17px] leading-relaxed text-[var(--vc-text)]">{t("landing.communityBody")}</p>
              <ul className="mt-10 grid gap-x-8 gap-y-7 sm:grid-cols-2">
                {comItems.map((c) => (
                  <li key={c.title} className="flex items-start gap-4">
                    <Scallop className="h-[54px] w-[54px] shrink-0" fill="#dfe5f7">
                      <c.icon className="h-[22px] w-[22px] text-[var(--vc-primary)]" strokeWidth={2} aria-hidden />
                    </Scallop>
                    <span className="pt-0.5 leading-snug">
                      <b className="block text-[17px]">{c.title}</b>
                      <span className="mt-1 block text-[14.5px] text-[var(--vc-text)]">{c.body}</span>
                    </span>
                  </li>
                ))}
              </ul>
              <div className="mt-10">
                <PillLink href={startHref}>{startLabel}</PillLink>
              </div>
            </InView>

            <InView>
              <div aria-hidden className="relative mx-auto w-full max-w-[560px] rounded-[44px] bg-[var(--vc-sun2)] p-5 pb-24 sm:p-9 sm:pb-28">
                <Dots className="absolute -left-3 top-8 h-16 w-16 text-white" color="currentColor" />
                {/* a study group */}
                <div className="relative rounded-[28px] bg-white p-5 shadow-[0_30px_60px_-34px_rgba(31,47,107,.6)] sm:p-6">
                  <div className="flex items-start justify-between gap-3">
                    <div className="leading-snug">
                      <b className="block text-[16.5px]">{t("landing.grpName")}</b>
                      <span className="text-[12.5px] text-[var(--vc-text)]">{t("landing.grpMembers")}</span>
                    </div>
                    <div className="flex -space-x-2.5">
                      {[PEOPLE.cap, PEOPLE.glasses, PEOPLE.braids, PEOPLE.curly].map((p, i) => (
                        <Avatar key={i} {...p} bg={["#dfe5f7", "#ffd25a", "#ffc2d6", "#bfe3ff"][i]} className="h-10 w-10 rounded-full ring-[3px] ring-white" />
                      ))}
                    </div>
                  </div>
                  <div className="mt-4 flex items-center justify-between rounded-2xl bg-[var(--vc-soft)] px-4 py-2.5 text-[13px]">
                    <span className="font-bold text-[var(--vc-text)]">{t("landing.grpCode")}</span>
                    <b className="font-mono text-[14.5px] tracking-widest text-[var(--vc-primary)]">K7M2P-XQ4R3</b>
                  </div>
                  <div className="mt-4 grid gap-2.5">
                    {[["Unit 3 notes.pdf", "#dfe5f7"], ["Unit 4 slides.pdf", "#ffd25a"]].map(([n, c]) => (
                      <div key={n} className="flex items-center gap-3 rounded-2xl border border-[var(--vc-line)] px-3.5 py-2.5">
                        <span className="grid h-9 w-9 place-items-center rounded-xl" style={{ background: c }}><FileText className="h-4 w-4 text-[var(--vc-primary)]" /></span>
                        <span className="text-[13.5px] font-bold">{n}</span>
                      </div>
                    ))}
                  </div>
                  <div className="mt-4 flex items-center gap-3 rounded-2xl bg-[var(--vc-primary)] px-4 py-3 text-white">
                    <CalendarCheck className="h-5 w-5 shrink-0 text-[var(--vc-sun)]" aria-hidden />
                    <span className="leading-tight">
                      <b className="block text-[14px]">{t("landing.grpSession")}</b>
                      <span className="text-[12px] text-white/75">{t("landing.grpWhen")}</span>
                    </span>
                    <span className="ml-auto rounded-full bg-white px-3 py-1 text-[12px] font-bold text-[var(--vc-primary)]">{t("landing.grpGoing")}</span>
                  </div>
                </div>
                {/* a shared past paper from the library */}
                <div className="absolute -bottom-0 right-4 flex items-center gap-3 rounded-2xl bg-white px-4 py-3 shadow-[0_24px_44px_-22px_rgba(31,47,107,.65)] sm:right-8 [@media(min-width:640px)]:bottom-6">
                  <span className="grid h-11 w-11 place-items-center rounded-xl bg-[var(--vc-lav)] text-[var(--vc-primary)]"><LibraryBig className="h-5 w-5" /></span>
                  <span className="leading-tight">
                    <b className="block text-[14px]">{t("landing.libItem")}</b>
                    <span className="text-[12px] text-[var(--vc-text)]">{t("landing.libFrom")}</span>
                  </span>
                </div>
              </div>
            </InView>
          </div>
        </section>

        {/* ---------- 4. see it in action ---------- */}
        <section className={`relative ${FULL} flex items-center py-20`}>
          <Spiral tight width={2.8} className="vc-spin absolute left-[3%] top-[8%] hidden h-20 w-20 text-[var(--vc-primary)] lg:block" />
          <Burst className="vc-twinkle absolute right-[6%] top-[9%] hidden h-14 w-14 lg:block" />
          <div className={WRAP}>
            <InView>
              <div className="text-center">
                <h2 className="mx-auto max-w-[20ch] text-[34px] leading-[1.2] sm:text-[52px]">
                  <Rich text={t("landing.h2Flow")} underline />
                </h2>
                <p className="mx-auto mt-6 max-w-[52ch] text-[17px] leading-relaxed text-[var(--vc-text)]">{t("landing.heroSubtitle")}</p>
              </div>
            </InView>
            <InView>
              <div aria-hidden className="relative mt-14 grid gap-6 overflow-hidden rounded-[44px] bg-[var(--vc-lav)] p-5 sm:p-10 lg:grid-cols-[1.45fr_1fr]">
                <Rings className="absolute -right-4 top-6 h-[150px] w-[150px] text-[var(--vc-lav2)]" color="currentColor" />
                {/* an app window with one question and one cited answer */}
                <div className="relative overflow-hidden rounded-[28px] bg-white shadow-[0_30px_60px_-34px_rgba(31,47,107,.55)]">
                  <div className="flex items-center gap-2 border-b border-[var(--vc-line)] px-5 py-3.5">
                    <i className="h-3 w-3 rounded-full bg-[#ff8fb1]" />
                    <i className="h-3 w-3 rounded-full bg-[var(--vc-sun)]" />
                    <i className="h-3 w-3 rounded-full bg-[var(--vc-lav3)]" />
                    <span className="ml-3 text-[12.5px] font-bold text-[var(--vc-text)]">{t("landing.chip1T")} · {t("landing.chip1D")}</span>
                  </div>
                  <div className="grid gap-5 p-5 sm:p-8">
                    <p className="ml-auto max-w-[80%] rounded-2xl rounded-br-md bg-[var(--vc-primary)] px-5 py-3.5 text-[14.5px] font-bold leading-snug text-white">{t("landing.sampleQuestion")}</p>
                    <div className="flex items-end gap-3">
                      <Avatar {...PEOPLE.teacher} bg="#fff3cf" className="h-11 w-11 shrink-0 rounded-full" />
                      <div className="max-w-[82%] rounded-2xl rounded-bl-md bg-[var(--vc-soft)] px-5 py-4">
                        <p className="text-[14.5px] leading-relaxed">{t("landing.sampleAnswer")}</p>
                        <span className="mt-3 inline-flex items-center gap-1.5 rounded-full bg-white px-3 py-1 text-[12px] font-bold text-[var(--vc-primary)]">
                          <FileText className="h-3.5 w-3.5" /> {t("landing.sampleSource")}
                        </span>
                      </div>
                    </div>
                    <p className="text-[12px] text-[var(--vc-text)]">{t("landing.sampleLabel")}</p>
                  </div>
                </div>
                {/* a quiz score and a week plan */}
                <div className="relative grid content-center gap-5">
                  <div className="flex items-center gap-4 rounded-[28px] bg-white p-5 shadow-[0_24px_48px_-32px_rgba(31,47,107,.5)]">
                    <svg viewBox="0 0 40 40" className="h-16 w-16 -rotate-90" focusable="false">
                      <circle cx="20" cy="20" r="16" fill="none" stroke="#dfe5f7" strokeWidth="5" />
                      <circle cx="20" cy="20" r="16" fill="none" stroke="#1f2f6b" strokeWidth="5" strokeLinecap="round" strokeDasharray="78 100" />
                    </svg>
                    <span className="leading-snug">
                      <b className="block text-[16px]">{t("landing.chip3T")}</b>
                      <span className="text-[13px] text-[var(--vc-text)]">{t("landing.chip3D")}</span>
                    </span>
                  </div>
                  <div className="rounded-[28px] bg-[var(--vc-primary)] p-5 text-white shadow-[0_24px_48px_-32px_rgba(31,47,107,.7)]">
                    <b className="text-[16px]">{t("landing.c5T").replace(/\{\/?[ab]\}/g, "")}</b>
                    <div className="mt-4 grid grid-cols-7 gap-1.5">
                      {days.map((d, i) => (
                        <span key={d} className="grid justify-items-center gap-1.5">
                          <span className="text-[10px] font-bold text-white/80">{d.slice(0, 3)}</span>
                          <i className={`block h-10 w-full rounded-lg ${planned[i] ? (i === 2 ? "bg-[var(--vc-sun)]" : "bg-white") : "bg-white/25"}`} />
                        </span>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            </InView>
          </div>
        </section>

        {/* ---------- 4. who it is for: the purple band ---------- */}
        <section id="who" className={`relative flex ${FULL} scroll-mt-16 items-center overflow-hidden bg-[var(--vc-primary)] py-24 text-center text-white`}>
          <Dots className="absolute left-8 top-10 hidden h-20 w-20 text-white/25 sm:block" color="currentColor" />
          <Squiggle className="absolute -right-8 bottom-12 h-16 w-44 text-white/15" width={22} />
          <Spiral tight width={2.6} className="vc-spin absolute right-[7%] top-[9%] hidden h-24 w-24 text-white/30 lg:block" />
          <Spiral width={3} className="vc-spin absolute bottom-[8%] left-[6%] hidden h-16 w-16 text-[var(--vc-sun)] opacity-80 lg:block" />
          <div className={`${WRAP} relative`}>
            <InView>
              <h2 className="mx-auto max-w-[22ch] text-[30px] leading-[1.35] sm:text-[46px]">
                <Rich text={t("landing.h2Band")} tone="dark" />
              </h2>
            </InView>
            <ul className="mx-auto mt-16 grid max-w-[1000px] grid-cols-2 gap-x-6 gap-y-12 md:grid-cols-4">
              {learners.map((l) => (
                <li key={l.title} className="flex flex-col items-center">
                  <span className="rounded-full p-1.5 ring-2 ring-white/40">
                    <Avatar {...l.who} bg={l.bg} className="h-[128px] w-[128px] rounded-full sm:h-[140px] sm:w-[140px]" />
                  </span>
                  <b className="mt-5 text-[18px]">{l.title}</b>
                  <span className="mt-1 text-[14px] text-white/75">{l.sub}</span>
                </li>
              ))}
            </ul>
            <dl className="mx-auto mt-16 grid max-w-[760px] grid-cols-3 divide-x divide-white/25 rounded-[28px] bg-white/10 py-6">
              {stats.map((x) => (
                <div key={x.label} className="px-3">
                  <dt className="vc-script text-[40px] leading-none text-[var(--vc-sun)] sm:text-[52px]">{x.n}</dt>
                  <dd className="mt-2 text-[13px] font-bold text-white/85 sm:text-[15px]">{x.label}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>

        {/* ---------- 5. FAQ ---------- */}
        <section id="faq" className={`relative ${FULL} flex scroll-mt-16 items-center py-20`}>
          <Spiral tight width={2.6} className="vc-spin absolute left-[4%] bottom-[8%] hidden h-20 w-20 text-[var(--vc-lav3)] lg:block" />
          <Burst className="vc-twinkle absolute right-[5%] top-[8%] hidden h-12 w-12 lg:block" />
          <div className={`${WRAP} grid gap-12 lg:grid-cols-[0.8fr_1.2fr] lg:gap-20`}>
            <InView>
              <h2 className="max-w-[12ch] text-[34px] leading-[1.2] sm:text-[52px]">
                <Rich text={t("landing.h2Faq")} />
              </h2>
              <Squiggle className="mt-10 hidden h-14 w-40 text-[var(--vc-lav2)] lg:block" width={20} />
            </InView>
            <InView>
              <div className="grid gap-4">
                {faqs.map((f, i) => (
                  <details key={f.q} open={i === 0} className="vc-faq group rounded-[28px] border border-[var(--vc-line)] bg-white px-7 py-6 shadow-[0_14px_36px_-30px_rgba(31,47,107,.6)]">
                    <summary className="flex cursor-pointer items-center justify-between gap-4 text-[17px] font-bold">
                      {f.q}
                      <span className="vc-plus grid h-10 w-10 shrink-0 place-items-center rounded-full bg-[var(--vc-lav)] text-[var(--vc-primary)] transition-all duration-200">
                        <Plus className="h-[18px] w-[18px]" strokeWidth={2.4} aria-hidden />
                      </span>
                    </summary>
                    <p className="mt-3 max-w-[60ch] text-[15px] leading-relaxed text-[var(--vc-text)]">{f.a}</p>
                  </details>
                ))}
              </div>
            </InView>
          </div>
        </section>

        {/* ---------- 6. closing card ---------- */}
        <section className="px-3 py-20 sm:px-6 lg:py-28">
          <div className="relative mx-auto grid max-w-[1400px] overflow-hidden rounded-[44px] bg-[var(--vc-lav)] lg:grid-cols-[1.1fr_0.9fr]">
            <Rings className="absolute -left-10 -top-10 h-[200px] w-[200px] text-[var(--vc-lav2)]" color="currentColor" />
            <div className="relative z-10 px-8 py-16 sm:px-16 sm:py-24">
              <h2 className="max-w-[14ch] text-[36px] leading-[1.2] sm:text-[56px]">
                <Rich text={t("landing.h2Cta")} />
              </h2>
              <p className="mt-6 max-w-[40ch] text-[17px] leading-relaxed text-[var(--vc-text)]">{t("landing.ctaBody")}</p>
              <div className="mt-10">
                <PillLink href={startHref}>{startLabel}</PillLink>
              </div>
              <p className="mt-8 flex max-w-md items-start gap-2.5 text-[13.5px] leading-relaxed text-[var(--vc-text)]">
                <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-[var(--vc-primary)]" strokeWidth={2.4} aria-hidden />
                <span><b className="font-bold text-[var(--vc-ink)]">{t("landing.privacyTitle")}.</b> {t("landing.privacyBody")}</span>
              </p>
            </div>
            <div aria-hidden className="relative min-h-[300px] lg:min-h-0">
              <span className="absolute bottom-[-18%] left-1/2 h-[360px] w-[360px] -translate-x-1/2 rounded-full bg-[var(--vc-sun2)] sm:h-[460px] sm:w-[460px]" />
              <Sparkle className="vc-twinkle absolute left-[16%] top-[16%]" size={28} color="#1f2f6b" />
              <Sparkle className="vc-twinkle absolute right-[14%] top-[30%] [animation-delay:1s]" size={20} color="#ffb800" />
              <Avatar {...PEOPLE.teacher} crop={false} className="absolute bottom-0 left-1/2 h-[96%] w-auto -translate-x-1/2" />
            </div>
          </div>
        </section>
      </main>

      {/* ---------- footer ---------- */}
      <footer className={`${WRAP} pb-10`}>
        <div className="grid gap-10 border-t border-[var(--vc-line)] pt-12 md:grid-cols-[1.4fr_1fr_1fr]">
          <div className="max-w-xs">
            <VcBrand />
            <p className="mt-4 text-[14px] leading-relaxed text-[var(--vc-text)]">{t("landing.heroSub2")}</p>
            <div aria-hidden className="mt-6 flex items-center gap-3">
              <span className="h-9 w-9 rounded-full bg-[var(--vc-sun)]" />
              <span className="grid h-9 w-9 place-items-center rounded-full bg-[var(--vc-primary)] text-white"><Sparkle size={16} color="#fff" /></span>
              <Squiggle className="h-7 w-16 text-[var(--vc-lav2)]" width={16} />
            </div>
          </div>
          <div className="grid content-start gap-3 text-[14px] font-semibold">
            <b className="font-bold">{t("landing.colProduct")}</b>
            {links.map((l) => (
              <a key={l.id} href={`#${l.id}`} className="text-[var(--vc-text)] transition-colors hover:text-[var(--vc-primary)]">{l.label}</a>
            ))}
          </div>
          <div className="grid content-start gap-3 text-[14px] font-semibold">
            <b className="font-bold">{t("landing.colAccount")}</b>
            <Link href="/login" className="text-[var(--vc-text)] transition-colors hover:text-[var(--vc-primary)]">{t("landing.signIn")}</Link>
            <Link href="/signup" className="text-[var(--vc-text)] transition-colors hover:text-[var(--vc-primary)]">{t("landing.getStarted")}</Link>
          </div>
        </div>
        <p className="mt-10 border-t border-[var(--vc-line)] pt-6 text-center text-[12.5px] text-[var(--vc-text)]">© 2026 {t("landing.footer")}</p>
      </footer>
    </div>
  );
}
