import { GuideView } from "@/features/guide/components/guide-view";
import { PageHeader } from "@/shared/components/common";
import { getT } from "@/shared/i18n/server";
import { getGuide } from "@/features/guide/lib/guide";

export const metadata = { title: "Help & Guide · MindNest AI" };

export default async function GuidePage() {
  const { t, locale } = await getT();
  const guide = getGuide(locale);
  return (
    <>
      <div id="top" />
      <PageHeader title={guide.title} description={t("navdesc.guide")} />
      <GuideView guide={guide} />
    </>
  );
}
