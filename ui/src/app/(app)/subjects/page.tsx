import { cookies } from "next/headers";

import { COURSE_COOKIE } from "@/shared/shell/course";
import { SubjectsView } from "@/features/subjects/components/subjects-view";
import { PageHeader } from "@/shared/components/common";
import { getT } from "@/shared/i18n/server";

export const metadata = { title: "My Subjects · MindNest AI" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function SubjectsPage({
  searchParams,
}: {
  searchParams: Promise<{ new?: string }>;
}) {
  const { t } = await getT();
  const openNew = (await searchParams).new === "1";
  const chosen = (await cookies()).get(COURSE_COOKIE)?.value ?? null;
  return (
    <>
      <PageHeader title={t("subjects.title")} description={t("subjects.subtitle")} help="subjects" />
      <SubjectsView openNewOnLoad={openNew} currentId={chosen && UUID.test(chosen) ? chosen : null} />
    </>
  );
}
