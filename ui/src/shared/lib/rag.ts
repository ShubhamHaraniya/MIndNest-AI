import type { SearchMode } from "./types";

/** The four ways of searching the student's notes, from the simplest to the most careful. */
export const RAG_MODES: SearchMode[] = ["dense", "hybrid", "hybrid_rerank", "self_rag"];
