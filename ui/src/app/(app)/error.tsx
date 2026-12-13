"use client";

import { useEffect } from "react";

import { ButtonLink } from "@/shared/ui/interactive";
import { ErrorState } from "@/shared/ui/interactive";
import { useT } from "@/shared/i18n/client";

/** Any page that throws while rendering lands here instead of a blank screen. */
export default function AppError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  const t = useT();
  useEffect(() => {
    console.error(error);
  }, [error]);
  return (
    <ErrorState onRetry={reset}>
      <ButtonLink href="/dashboard" variant="secondary">
        {t("state.backToDashboard")}
      </ButtonLink>
    </ErrorState>
  );
}
