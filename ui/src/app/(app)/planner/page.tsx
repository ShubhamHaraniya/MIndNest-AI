import { PlannerView } from "@/features/planner/components/planner-view";
import { serverFetch } from "@/shared/lib/api-server";
import type { SubjectPage } from "@/shared/lib/types";

export const metadata = { title: "Study Planner · MindNest AI" };

export default async function PlannerPage() {
  const response = await serverFetch("/subjects?limit=100");
  const subjects = response.ok ? ((await response.json()) as SubjectPage).items : [];
  return (
    <>
      <PlannerView subjects={subjects} />
    </>
  );
}
