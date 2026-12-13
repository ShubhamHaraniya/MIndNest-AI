import { MaterialsLibrary } from "@/features/library/components/materials-library";
import { fetchMe } from "@/shared/lib/api-server";
import { redirect } from "next/navigation";

export const metadata = { title: "Materials Library · MindNest AI" };

export default async function MaterialsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const user = await fetchMe();
  if (!user) redirect("/login?next=/materials");
  const params = await searchParams;
  const scope = typeof params.scope === "string" ? params.scope : undefined;
  return (
    <MaterialsLibrary user={user} initialScope={scope} />
  );
}
