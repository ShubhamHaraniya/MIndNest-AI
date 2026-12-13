import { cookies } from "next/headers";

import { Workbench } from "@/features/dashboard/components/workbench";
import { ButtonLink } from "@/shared/ui/interactive";
import { ErrorState } from "@/shared/ui/interactive";
import { COURSE_COOKIE } from "@/shared/shell/course";
import { getT } from "@/shared/i18n/server";
import { fetchMe, serverFetch } from "@/shared/lib/api-server";
import type { DashboardData } from "@/shared/lib/types";

export const metadata = { title: "Dashboard · MindNest AI" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function DashboardPage() {
  const { t, locale } = await getT();
  const chosen = (await cookies()).get(COURSE_COOKIE)?.value;
  const query = chosen && UUID.test(chosen) ? `?course=${chosen}` : "";
  const [user, response] = await Promise.all([fetchMe(), serverFetch(`/dashboard${query}`)]);

  if (!response.ok) {
    return (
      <ErrorState>
        <ButtonLink href="/dashboard">{t("common.retry")}</ButtonLink>
      </ErrorState>
    );
  }
  const data = (await response.json()) as DashboardData;
  const name = (user?.display_name ?? "").trim().split(/\s+/)[0] ?? "";
  return <Workbench data={data} name={name} t={t} locale={locale} />;
}
