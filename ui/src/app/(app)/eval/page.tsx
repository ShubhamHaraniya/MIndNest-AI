import { EvalLab } from "@/features/evaluation/components/eval-lab";
import { PageHeader } from "@/shared/components/common";
import { getT } from "@/shared/i18n/server";

export default async function EvalPage() {
  const { t } = await getT();
  return (
    <>
      <PageHeader title={t("nav.eval")} description={t("navdesc.eval")} help="eval" />
      <EvalLab />
    </>
  );
}
