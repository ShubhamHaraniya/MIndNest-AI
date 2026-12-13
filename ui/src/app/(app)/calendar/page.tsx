import { CalendarWorkspace } from "@/features/calendar/components/workspace";
import { serverFetch } from "@/shared/lib/api-server";
import type { SubjectPage } from "@/shared/lib/types";

export const metadata = { title: "Calendar · MindNest AI" };

export default async function CalendarPage({
  searchParams,
}: {
  searchParams: Promise<{ gcal?: string | string[] }>;
}) {
  const { gcal } = await searchParams;
  const response = await serverFetch("/subjects?limit=100");
  const subjects = response.ok ? ((await response.json()) as SubjectPage).items : [];
  return (
    <>
      <CalendarWorkspace subjects={subjects} initialNotice={typeof gcal === "string" ? gcal : undefined} />
    </>
  );
}
