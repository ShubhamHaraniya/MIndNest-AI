"use client";

import { useState } from "react";

import { AgentTab } from "@/features/evaluation/components/agent-tab";
import { RagTab } from "@/features/evaluation/components/rag-tab";
import { Tabs } from "@/shared/ui/interactive";
import { useT } from "@/shared/i18n/client";

type Tab = "rag" | "agent";

/** The Evaluation Lab: how much each step of retrieval helps, and how well the agents do their jobs. */
export function EvalLab() {
  const t = useT();
  const [tab, setTab] = useState<Tab>("rag");
  return (
    <div className="space-y-4">
      <Tabs<Tab>
        label={t("nav.eval")}
        value={tab}
        onChange={setTab}
        items={[
          { id: "rag", label: t("abl.tab") },
          { id: "agent", label: t("ag.tab") },
        ]}
      />
      {tab === "rag" ? <RagTab /> : <AgentTab />}
    </div>
  );
}
