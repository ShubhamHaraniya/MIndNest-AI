import { redirect } from "next/navigation";

import { Brand } from "@/shared/components/common";
import { LocaleSwitcher } from "@/shared/components/interactive";
import { Reveal } from "@/shared/motion/motion";
import { OnboardingWizard } from "@/features/onboarding/components/onboarding-wizard";
import { getT } from "@/shared/i18n/server";
import { fetchMe } from "@/shared/lib/api-server";

export default async function OnboardingPage() {
  const user = await fetchMe();
  if (!user) redirect("/login?next=/onboarding");
  if (user.onboarding_completed) redirect("/dashboard");
  const { t } = await getT();

  return (
    <div className="min-h-screen">
      <header className="px-3 pt-3 sm:px-6">
        <div className="clay mx-auto flex h-16 max-w-4xl items-center justify-between gap-3 rounded-[28px] px-5">
          <Brand href="/onboarding" />
          <LocaleSwitcher persist />
        </div>
      </header>
      <main id="main" className="mx-auto max-w-4xl px-4 pb-16 pt-12 sm:px-6">
        <Reveal>
          <h1 className="font-display mb-9 text-balance text-4xl sm:text-5xl">
            <span className="text-gradient">{t("onboarding.title")}</span>
          </h1>
        </Reveal>
        <OnboardingWizard user={user} />
      </main>
    </div>
  );
}
