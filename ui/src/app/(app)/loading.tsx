import { PageSkeleton } from "@/shared/ui/primitives";
import { getT } from "@/shared/i18n/server";

export default async function Loading() {
  const { t } = await getT();
  return <PageSkeleton label={t("state.loadingPage")} />;
}
