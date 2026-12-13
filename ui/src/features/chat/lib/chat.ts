import type { MessageKey, TFunction } from "@/shared/i18n/translate";
import { ApiError } from "@/shared/lib/api";
import { errorMessage } from "@/shared/lib/errors";
import type {
  Conversation,
  FeedbackReason,
  RetrievalInfo,
  AttemptEvent,
  CriticInfo,
  RunMetrics,
  TraceSpan,
  AgentRoute,
  AgentStep,
  AnswerFeedback,
  ChatCard,
  ConversationDetail,
  Source,
} from "@/shared/lib/types";

/** Small rules for the chat screens that need no React: what a conversation may search, the
 *  blocks hidden from a half-written answer, and the messages for chat-specific errors. */


export type ScopeKind = "all" | "subject" | "materials";

/** What the student chose the chat may search. */
export type ScopeValue = { kind: ScopeKind; subjectId: string; materialIds: string[] };

export const ALL_COURSES: ScopeValue = { kind: "all", subjectId: "", materialIds: [] };

export function scopeOf(conversation: Pick<Conversation, "scope" | "subject_id" | "material_ids">): ScopeValue {
  if (conversation.scope === "materials") {
    return { kind: "materials", subjectId: "", materialIds: conversation.material_ids ?? [] };
  }
  if (conversation.scope === "subject" || (conversation.scope === undefined && conversation.subject_id)) {
    return { kind: "subject", subjectId: conversation.subject_id ?? "", materialIds: [] };
  }
  return ALL_COURSES;
}

export function courseScope(subjectId: string | null): ScopeValue {
  return subjectId ? { kind: "subject", subjectId, materialIds: [] } : ALL_COURSES;
}

/** The request body that sets the scope (the server reads `subject_id` / `material_ids`). */
export function scopeBody(scope: ScopeValue): { scope: ScopeKind; subject_id?: string; material_ids?: string[] } {
  if (scope.kind === "subject") return { scope: "subject", subject_id: scope.subjectId };
  if (scope.kind === "materials") return { scope: "materials", material_ids: scope.materialIds };
  return { scope: "all" };
}

export const MAX_SCOPE_FILES = 50;
/** How many files one conversation can hold (the server enforces the same number). */
export const MAX_ATTACHMENTS = 5;

export const FEEDBACK_REASONS: { value: FeedbackReason; key: MessageKey }[] = [
  { value: "incorrect", key: "chx.reason.incorrect" },
  { value: "not_in_materials", key: "chx.reason.not_in_materials" },
  { value: "unclear", key: "chx.reason.unclear" },
  { value: "too_long", key: "chx.reason.too_long" },
  { value: "unsafe", key: "chx.reason.unsafe" },
  { value: "other", key: "chx.reason.other" },
];

const CHAT_ERRORS: Record<string, MessageKey> = {
  too_many_attachments: "chx.err.too_many_attachments",
  type_mismatch: "chx.err.type_mismatch",
  unsupported_type: "chx.err.unsupported_type",
  file_too_large: "chx.err.file_too_large",
  empty_file: "chx.err.empty_file",
  not_last_answer: "chx.err.not_last_answer",
  no_question: "chx.err.not_last_answer",
  invalid_scope: "chx.err.scope",
  scope_needs_subject: "chx.err.scope",
  scope_needs_materials: "chx.err.scope",
  too_many_materials: "chx.err.too_many_materials",
};

/** A message for a failed chat request, including the errors only the chat can raise. */
export function chatError(error: unknown, t: TFunction): string {
  if (error instanceof ApiError && CHAT_ERRORS[error.code]) return t(CHAT_ERRORS[error.code]);
  return errorMessage(error, t);
}

/** Why an attached file could not be read, in the student's language. */
export function attachmentFailure(code: string | null): MessageKey {
  switch (code) {
    case "encrypted_file":
      return "chx.fail.encrypted_file";
    case "no_text":
      return "chx.fail.no_text";
    case "ocr_unavailable":
      return "chx.fail.ocr_unavailable";
    case "too_many_scanned_pages":
      return "chx.fail.too_many_scanned_pages";
    case "unreadable_file":
      return "chx.fail.unreadable_file";
    case "queue_unavailable":
      return "chx.fail.queue_unavailable";
    default:
      return "chx.fail.generic";
  }
}

const FOLLOWUPS_FENCE = "mindnest-followups";
const CHOICES_FENCE = "mindnest-choices";
const TAIL_BLOCK = new RegExp(`\\n*\`\`\`(?:${FOLLOWUPS_FENCE}|${CHOICES_FENCE})[ \\t]*\\n[\\s\\S]*?\\n?\`\`\`[ \\t]*`, "g");
const TAIL_OPEN = new RegExp(`\\n*\`\`\`(?:${FOLLOWUPS_FENCE}|${CHOICES_FENCE})[ \\t]*(?:\\n[\\s\\S]*)?$`);

/** The text of an answer that is still being written, without the follow-up / choice block at its
 *  end (also when only the first characters of the opening fence have arrived). The server cuts
 *  the saved answer the same way. */
export function stripPartialTail(text: string): string {
  const cut = text.replace(TAIL_BLOCK, "").replace(TAIL_OPEN, "");
  const last = cut.slice(cut.lastIndexOf("\n") + 1);
  if (last.length > 3 && [FOLLOWUPS_FENCE, CHOICES_FENCE].some((name) => `\`\`\`${name}`.startsWith(last))) {
    return cut.slice(0, cut.length - last.length).trimEnd();
  }
  return cut;
}

/** Whether a stored size is shown as KB or MB. */
export function fileSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export const ATTACH_ACCEPT = ".pdf,.docx,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg";

// ---- turns.ts ----

export type Turn = {
  key: string;
  /** The saved message's id (null while an answer is still being written). */
  messageId: string | null;
  role: "user" | "assistant";
  text: string;
  /** Questions the answer suggests asking next, and a clarifying question with its options. */
  followups: string[];
  choices: { question: string; options: string[] } | null;
  /** The student's own thumbs up/down on this answer. */
  feedback: AnswerFeedback | null;
  /** True when this answer replaced an earlier one (the student asked again). */
  replaced: boolean;
  sources: Source[];
  error: string | null;
  stopped: boolean;
  streaming: boolean;
  degraded: boolean;
  /** True once the search of the student's materials has finished. */
  searched: boolean;
  /** True when the server removed something unsafe (an image, a script, a tracking link). */
  cleaned?: boolean;
  /** The text of each model turn, by turn number. A turn that ended in tool calls is retracted
   *  (`discarded`), so the visible answer is only the turns that were not. */
  parts: Record<number, string>;
  discarded: number[];
  route: AgentRoute | null;
  steps: AgentStep[];
  cards: ChatCard[];
  /** What each search of the materials did (confidence, retries, conflicts). */
  retrievals: RetrievalInfo[];
  /** The tries of the search as they happen (kept after the run for the timeline). */
  attempts: AttemptEvent[];
  /** What the critic decided about the answer. */
  critic: CriticInfo | null;
  /** The run's timings and, when detailed traces are on, its steps. */
  trace: TurnTrace | null;
};

export type TurnTrace = {
  runId: string | null;
  /** True when this run kept detailed spans (the student's setting at that time). */
  traced: boolean;
  metrics: RunMetrics | null;
  spans: TraceSpan[];
};

/** A span is sent when it opens and again when it closes: the later one replaces the earlier. */
export function upsertSpan(spans: TraceSpan[], span: TraceSpan): TraceSpan[] {
  const index = spans.findIndex((s) => s.id === span.id);
  if (index === -1) return [...spans, span];
  const next = spans.slice();
  next[index] = span;
  return next;
}

export function withTrace(turn: Turn, change: Partial<TurnTrace>): Turn {
  const base: TurnTrace = turn.trace ?? { runId: null, traced: false, metrics: null, spans: [] };
  return { ...turn, trace: { ...base, ...change } };
}

export function assemble(parts: Record<number, string>, discarded: number[]): string {
  return Object.keys(parts)
    .map(Number)
    .sort((a, b) => a - b)
    .filter((turn) => !discarded.includes(turn))
    .map((turn) => parts[turn])
    .join("");
}

/** Proposals still waiting for an answer lapse when the student writes something else. */
export function expirePending(turns: Turn[]): Turn[] {
  const waiting = (turn: Turn) => turn.cards.some((c) => c.kind === "calendar_proposal" && c.data.status === "pending");
  if (!turns.some(waiting)) return turns;
  return turns.map((turn) =>
    waiting(turn)
      ? {
          ...turn,
          cards: turn.cards.map((c) =>
            c.kind === "calendar_proposal" && c.data.status === "pending"
              ? ({ kind: "calendar_proposal", data: { ...c.data, status: "expired" } } as ChatCard)
              : c,
          ),
        }
      : turn,
  );
}

export function newTurn(role: Turn["role"], text: string, streaming: boolean): Turn {
  return {
    key: nextKey(),
    messageId: null,
    role,
    text,
    followups: [],
    choices: null,
    feedback: null,
    replaced: false,
    sources: [],
    error: null,
    stopped: false,
    streaming,
    degraded: false,
    searched: !streaming,
    parts: {},
    discarded: [],
    route: null,
    steps: [],
    cards: [],
    retrievals: [],
    attempts: [],
    critic: null,
    trace: null,
  };
}

const PROVIDER_PREF = "mindnest.chat.provider";

export function readPreferredProvider(): string | null {
  try {
    return window.localStorage.getItem(PROVIDER_PREF);
  } catch {
    return null;
  }
}

export function rememberProvider(id: string): void {
  try {
    window.localStorage.setItem(PROVIDER_PREF, id);
  } catch {
    // Storage can be blocked; the choice then simply is not remembered.
  }
}

let counter = 0;
const nextKey = () => `turn-${++counter}`;

export function turnsFrom(detail: ConversationDetail): Turn[] {
  return detail.messages.map((message) => {
    let text = "";
    let sources: Source[] = [];
    let error: string | null = null;
    let stopped = false;
    let route: AgentRoute | null = null;
    let steps: AgentStep[] = [];
    let followups: string[] = [];
    let choices: Turn["choices"] = null;
    let trace: TurnTrace | null = null;
    const retrievals: RetrievalInfo[] = [];
    let critic: CriticInfo | null = null;
    const cards: ChatCard[] = [];
    for (const block of message.blocks) {
      if (block.type === "text") text += block.text;
      else if (block.type === "sources") sources = block.items;
      else if (block.type === "error") error = block.code;
      else if (block.type === "stopped") stopped = true;
      else if (block.type === "followups") followups = block.items;
      else if (block.type === "choices") choices = { question: block.question, options: block.options };
      else if (block.type === "steps") {
        steps = block.items;
        route = block.route;
      } else if (block.type === "retrieval") {
        const { type: _type, ...found } = block;
        retrievals.push(found);
      } else if (block.type === "critic") {
        const { type: _kind, ...verdict } = block;
        critic = verdict;
      } else if (block.type === "trace") {
        trace = { runId: block.run_id, traced: block.traced, metrics: block.metrics, spans: [] };
      } else if (block.type === "card") cards.push({ kind: block.kind, data: block.data } as ChatCard);
    }
    return {
      key: message.id,
      messageId: message.id,
      role: message.role,
      text,
      followups,
      choices,
      feedback: message.feedback ?? null,
      replaced: Boolean(message.replaces_id),
      sources,
      error,
      stopped,
      streaming: false,
      degraded: false,
      searched: true,
      parts: {},
      discarded: [],
      route,
      steps,
      cards,
      retrievals,
      attempts: retrievals.flatMap((r) => r.attempts.map((a, i) => ({ ...a, n: i + 1 }))),
      critic,
      trace,
    };
  });
}

export function citedNumbers(text: string, sources: Source[]): number[] {
  const valid = new Set(sources.map((source) => source.n));
  const found = new Set<number>();
  for (const match of text.matchAll(/\[(\d{1,2})\]/g)) {
    const n = Number(match[1]);
    if (valid.has(n)) found.add(n);
  }
  return [...found].sort((a, b) => a - b);
}
