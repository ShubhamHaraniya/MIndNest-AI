import { ButtonLink } from "@/shared/ui/interactive";
import { NoResults } from "@/shared/ui/interactive";
import { getT } from "@/shared/i18n/server";

export default async function AppNotFound() {
  const { t } = await getT();
  return (
    <NoResults title={t("state.notFoundTitle")} description={t("state.notFoundBody")}>
      <ButtonLink href="/dashboard">{t("state.backToDashboard")}</ButtonLink>
    </NoResults>
  );
}
