# MindNest AI reference

Detailed reference for [MindNest AI](../../README.md): every setting, the agents and their tools, the safety layers, the API,
the evaluation labs, every script and common problems. For a first look, start with the README.

**Contents:** [Configuration](#configuration) · [Processes](#processes) · [Agents and tools](#agents-and-tools) ·
[AI safety](#ai-safety) · [The API](#the-api) · [Evaluation](#evaluation) · [Scripts](#scripts) · [Troubleshooting](#troubleshooting)

## Configuration

Settings are environment variables read by `backend/core.py`. [`config/.env.example`](../../config/.env.example) lists the ones you
are likely to change; [`config/.env.production.example`](../../config/.env.production.example) is the production template. The API refuses to start
with the default `SECRET_KEY` unless `ENVIRONMENT=development`, and `ops/scripts/prod.sh check` refuses weak or development values.

| Group | Settings (defaults) |
| --- | --- |
| **Core** | `ENVIRONMENT` (development), `APP_NAME`, `DATABASE_URL` (the app role, subject to RLS), `MIGRATION_DATABASE_URL` (the owner role), `REDIS_URL`, `CORS_ORIGINS`, `WEB_BASE_URL`, `SECRET_KEY` |
| **Storage** | `S3_ENDPOINT_URL`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET` (`mindnest-materials`) |
| **Email** | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_SECURITY` (none), `MAIL_FROM` |
| **Sessions** | `SESSION_COOKIE_NAME` (`mindnest_session`), `SESSION_TTL_DAYS` (14), `VERIFY_TOKEN_TTL_HOURS` (48), `RESET_TOKEN_TTL_MINUTES` (60) |
| **Uploads and OCR** | `MAX_UPLOAD_MB` (50), `MAX_OCR_PAGES` (100), `OCR_LANGUAGES` (`eng+hin+guj`), `CHUNK_MAX_CHARS` (800), `CHUNK_OVERLAP_CHARS` (120), `EMBED_BATCH_SIZE` (16) |
| **Models** | `MODEL_SERVICE_URL` (<http://localhost:8100>), `MODEL_BACKEND` (`sentence-transformers` or `fake`), `EMBED_MODEL` (`BAAI/bge-m3`), `RERANK_MODEL` (`BAAI/bge-reranker-v2-m3`), `EMBEDDING_DIM` (1024) |
| **Retrieval** | `RETRIEVAL_CANDIDATES` (30), `RETRIEVAL_TOP_K` (6), `RETRIEVAL_KEYWORD_RANKER` (`bm25` or `ts_rank_cd`), `RETRIEVAL_ADVANCED_CANDIDATES` (`vector` or `hybrid`) |
| **Adaptive retrieval** | `RAG_ADAPTIVE` (on), `RAG_MAX_RETRIES` (2), `RAG_CONFIDENCE_ACCEPT` (0.6), `RAG_CONFIDENCE_RETRY` (0.45), `RAG_CONFIDENCE_FLOOR` (0.25), `RAG_JUDGE_BORDERLINE`, `RAG_QUERY_REWRITE`, `RAG_MULTI_QUERY`, `RAG_HYDE`, `RAG_STEP_BACK`, `RAG_HELPER_TIMEOUT_SECONDS` (20) |
| **Post-processing** | `RAG_DEDUPE_THRESHOLD` (0.85), `RAG_MMR_LAMBDA` (0.75), `RAG_COMPRESS_CHARS` (900), `RAG_REORDER` (`none`), `RAG_CONFLICT_DETECTION`, `RAG_CONFLICT_JUDGE` |
| **Memory** | `MEMORY_RECENT_TURNS` (6), `MEMORY_SUMMARY` (on), `MEMORY_SUMMARY_TRIGGER` (4), `MEMORY_SUMMARY_MAX_CHARS` (1500) |
| **Chat and agents** | `CHAT_RATE_PER_MINUTE` (20), `LLM_TIMEOUT_SECONDS` (120), `AGENT_MAX_STEPS` (60), `AGENT_MAX_TOOL_CALLS` (8), `AGENT_MAX_OUTPUT_TOKENS` (4096), `AGENT_RUN_TIMEOUT_SECONDS` (180) |
| **Safety** | `GUARDRAILS_ENABLED` (on), `GUARDRAILS_JUDGE` (on), `GUARDRAILS_JUDGE_TIMEOUT_SECONDS` (8) |
| **Tracing** | `AGENT_TRACING` (false), `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`, `TRACE_MAX_SPANS` (400), `TRACE_TEXT_CHARS` (400), `TRACE_RETENTION_DAYS` (30). Leave the standard `LANGSMITH_TRACING` unset: the app forces it off so only masked traces can leave. |
| **Google** | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `GOOGLE_CALENDAR_REDIRECT_URI` |
| **Calendar MCP** | `CALENDAR_MCP_URL` (<http://calendar-mcp:8765/mcp>), `CALENDAR_MCP_TOKEN_TTL_SECONDS` (60), `CALENDAR_MCP_TIMEOUT_SECONDS` (45) |
| **Evaluation** | `AGENT_EVAL_API_URL`, `AGENT_EVAL_DIR` (`agentic/evals`), `RAG_EVAL_DIR` (`rag/evals`) |
| **Web** | `API_INTERNAL_URL` (<http://localhost:8000>): where the Next.js server finds the API |

Changing a retrieval setting needs a rebuild: `docker compose -f config/compose.yaml up -d --build api worker`.

## Processes

| Process | Development (`config/compose.yaml`) | Production (`config/compose.prod.yaml`) |
| --- | --- | --- |
| `postgres` | `pgvector/pgvector:pg16`, port 5432 | same image, no published port, init script creates the roles |
| `redis` | `redis:7-alpine` | same, with a persistence volume |
| `storage` | RustFS (S3-compatible), 9000 and console 9001 | RustFS, or any hosted S3 bucket |
| `mailpit` | catches every email at <http://localhost:8025> | not present: set real SMTP |
| `migrate` | runs `alembic upgrade head` once | same |
| `api` | FastAPI on 8000 | FastAPI behind Caddy, docs disabled |
| `worker` | Celery, concurrency 2 | same |
| `calendar-mcp` | Calendar MCP server on 8765 | internal only |
| `web` | Next.js on 3000 | Next.js behind Caddy |
| `caddy` | not present | the only public service: ports 80 and 443, automatic HTTPS |
| `models` | runs on the host with `ops/scripts/start-models.ps1` | CPU image from `ops/infra/docker/models.Dockerfile` |

Evaluation runs are tasks inside the API process, not Celery jobs.

## Agents and tools

What every agent can call, what each tool does, which ones change data, which ones wait for the
student's approval, and which card they show in the chat.

| Agent | Tool | What it does | Changes data? | Needs approval? | Card shown in chat |
| --- | --- | --- | --- | --- | --- |
| `study` | `search_materials` | Searches the student's own uploaded notes (vector search, then rerank) and returns numbered passages to cite. The first search runs automatically before the model answers; the model may call it once or twice more with a sharper query. | No | No | None (the numbered sources appear under the answer) |
| `quiz` | `create_quiz` | Creates a quiz on a subject or topic. If at least 3 passages of the notes mention the topic the quiz is built from them, otherwise from the AI's general knowledge (and labelled so). Returns at once; a background job writes the questions. | Yes (adds a quiz and queues a job) | No | `quiz` (title, basis label, Start button) |
| `quiz` | `start_quiz` | Opens an attempt at a quiz that is ready. | Yes (creates an attempt) | No | `quiz_attempt` (link to the open attempt) |
| `quiz` | `list_quizzes` | Lists the student's recent quizzes with their last scores. | No | No | None |
| `quiz` | `start_revision` | Makes a revision quiz from the flashcards that are due today, optionally for one subject. | Yes (creates a quiz) | No | `quiz` (basis "revision") |
| `materials` | `list_materials` | Lists the uploaded files (name, subject, status), optionally for one subject. | No | No | `materials` (file list with download links) |
| `materials` | `read_material` | Reads part of one file: its start, one page, or the parts that are about a question. The passages become numbered sources. | No | No | `material` |
| `materials` | `get_material_overview` | Returns passages spread evenly across a whole file so a summary covers all of it, not only the start. | No | No | `material` |
| `planner` | `list_exams` | Lists the saved exams with days left. | No | No | None |
| `planner` | `add_exam` | Saves an exam with its date and, if it belongs to one, its subject. | Yes | No | `exam` (date, days left) |
| `planner` | `list_tasks` | Lists planned study tasks in a date range (default: the next two weeks). | No | No | `plan` (tasks grouped by day) |
| `planner` | `add_task` | Adds one study task on a day (5 to 480 minutes). | Yes | No | `plan` |
| `planner` | `update_task` | Moves a task to another day, changes its minutes, or marks it done, skipped or cancelled. | Yes | No | None |
| `planner` | `generate_plan` | Runs the deterministic planner for the next days from exams, dated assignments, due flashcards and weak subjects, and saves the tasks. | Yes (creates tasks) | No | `plan` |
| `assignment` | `list_assignments` | Lists the student's assignments with status and due date. | No | No | None |
| `assignment` | `get_assignment` | Reads one assignment with its brief and draft. | No | No | `assignment` |
| `assignment` | `add_assignment` | Saves a new assignment (title, brief, subject, due date). | Yes | No | `assignment` |
| `assignment` | `update_assignment` | Changes an assignment's title, brief, due date or status, or saves the student's own draft exactly as pasted. | Yes | No | None |
| `assignment` | `get_help` | Starts a coaching breakdown, outline or feedback on the draft. It is written in the background and never writes the assignment itself. | Yes (creates a help run) | No | `assignment_run` (fills in when ready) |
| `calendar` | `calendar_status` | Checks whether Google Calendar is connected. | No | No | `calendar_connect` only when it is not connected or must be reconnected |
| `calendar` | `list_events` | Lists the events on the "MindNest AI" calendar in a date range (at most 93 days), through the MCP server. | No (reads Google) | No | `calendar_events` |
| `calendar` | `add_event` | Proposes adding an event. Nothing reaches Google until the student approves. | Yes, in Google Calendar, after approval | **Yes** | `calendar_proposal` (Approve, Edit, Cancel) |
| `calendar` | `move_event` | Proposes changing an event's day, time, length or title. | Yes, in Google Calendar, after approval | **Yes** | `calendar_proposal` ("Now / Will become") |
| `calendar` | `remove_event` | Proposes deleting an event. | Yes, in Google Calendar, after approval | **Yes** | `calendar_proposal` |
| `quiz`, `materials`, `planner`, `assignment` | `list_subjects` | Lists the student's subjects and how many processed files each has. | No | No | None |
| `direct` | none | Plain conversation: greetings, thanks, small talk, "what can you do?", general questions. | No | No | None |

How to read it: **only the three calendar change tools pause for approval**, because they are the only
tools that act outside MindNest. The other tools that change data (quizzes, exams, tasks, assignments)
act inside the student's own account through the same route functions the web pages use, so row-level
security and rate limits apply, and the `tool_call` rail stops any changing tool that carries a link,
an image URL or an order that is not in the student's own message. The planner agent has **no delete
tool** by design: a request to delete is declined in the answer. A **card** is a small interactive
block saved with the message, so it is still there when the chat is reopened; cards for background
work (a quiz, an assignment help) refresh themselves every 2.5 seconds for up to five minutes.

## AI safety

| Layer | What it does |
| --- | --- |
| Invisible characters | Strips zero-width and control characters used to hide instructions (keeps the joiners Hindi and Gujarati need). |
| PII masking | Replaces personal data with tokens (`[EMAIL]`, `[PHONE]`, `[AADHAAR]`, `[PAN]`, `[CARD]`, `[SECRET]`) before text leaves for a provider. Government IDs, card numbers and secret keys are always masked; email, phone and UPI ids unless the student turns that off. |
| Injection scan | Instruction-like text in English, Hindi and Gujarati, also on the Unicode-folded text. Matches are quoted so they read as content, and a student can still ask *about* prompt injection. |
| Canary | A per-run secret reference code in the private instructions; if it ever appears in an answer it is a leak and is removed. |
| NeMo Guardrails | Four rails: input, tool call, tool result, output. Fast rules decide first; only a "review" outcome asks the student's own model, once, with a short timeout. If NeMo fails, the plain rules run directly, so a rail is never silently skipped. Crisis messages get a support message with helpline numbers instead of a model reply. |
| Output sanitising | Removes images, HTML and links that were not in the sources, and strips citation numbers that are not real sources. |
| Logs | Logs are redacted; the safety log stores kinds and counts, never the text. |

No layer makes a model perfectly safe. The threat model and launch checklist are in [ops/docs/security.md](security.md).

## The API

All routes live under `/api/v1`; the web app reaches them through its own `/api` path.

| | |
| --- | --- |
| **Size** | 202 operations on 149 paths, described in `backend/contracts/openapi.json` |
| **Auth** | HttpOnly session cookie `mindnest_session`; every non-public route requires a signed-in user (`test_protected_routes.py` fails when a new route forgets to) |
| **Errors** | One error shape with stable codes; the web app maps codes to translated messages |
| **Rate limits** | Redis fixed windows, for example 10 sign-ups per hour per IP, 30 sign-in attempts per 15 minutes per IP and 10 per email, 20 chat messages per minute per user. The limiter fails open if Redis is down. |
| **Streaming** | `POST /conversations/{id}/messages` answers `text/event-stream` with `meta`, `route`, `step`, `token`, `sources`, `safety`, `final`, `done` (and `span` with detailed traces) |
| **Docs** | Interactive docs at `/api/docs` in development only |
| **Contract** | `python ops/scripts/export_openapi.py` regenerates it; CI fails when it is stale |

## Evaluation

### Retrieval ablation

The question: *which parts of the search pipeline are worth having?* The lab runs the same 200 questions through the pipeline the chat
uses and reports what each step adds and what it costs. It calls the same functions the chat uses (`retrieve`, `fuse`, `rerank_pool`,
`dedupe`, `mmr`, `compress`); each question is searched once per retriever and reranked once, and every setting is built from those
saved lists. It has two modes.

**Focused pipeline (the default).** 32 settings: meaning search or meaning + BM25 word search, with every on/off setting of reranker,
de-duplicate, MMR and compress. The page and the report show:

- *The ladder*: plain meaning search, then + reranker, + word search, + de-duplicate, + MMR, + compress, one step added at a time. Each
  row is compared with the row above on the same questions (paired bootstrap, 2,000 resamples, seed 7) and gets a verdict, *helps*,
  *no measurable effect* or *hurts*, with its change in quality, wins and losses, extra context and extra time. The reranker comes first
  because word search only matters when there is no reranker, so later rows are read against a pipeline that already has the biggest step.
- *Is each step still needed?* Each step taken out of the full pipeline, with the loss.
- *The simplest pipeline the data cannot tell from the best*: the fewest steps (then the fastest) whose quality the best of the 32 does
  not clearly beat. It is picked on the same questions it is scored on, so read it as "cannot be told apart here", not "proved equal".
- *Questions whose answer is not in the documents*: a sweep of the confidence threshold from 0.10 to 0.80 (refused, wrongly refused,
  confident with no evidence), the same at the app's own thresholds, by kind of question, and a threshold picked on a random half of the
  questions and scored on the other half (20 rounds). This is the search side only: would the app have refused, and the right questions.

**Your own AI key (optional, on a sample).** Two stages call the provider saved in Settings, so they cost tokens and vary from run to
run. The sample is stratified by kind of question (5 to 60 questions, default 20). A run without a saved key is refused up front
(`409 no_provider_key`); a provider that fails three questions in a row stops the stage and keeps what it finished.

- *Adaptive loop* (`adaptive`, about 3 calls per question): the app's real adaptive search (query rewriting, a hypothetical answer and
  paraphrases, a retry when confidence is low) against one plain pass of the same sample (`vector + rerank + de-duplicate + MMR`).
  Reports quality, how many searches needed a retry, attempts used, refusals, wrong refusals and tokens.
- *Answer quality* (`answers`, about 5 calls per question, implies the adaptive loop): writes the answer the chat would write from the
  sources, then the same model splits it into claims and marks each as stated by the sources or not (groundedness). Also citation
  numbers that name a real source, cited passages that hold the evidence, answers with no citation, answers that cite something when
  the notes have no answer, and answers that decline (rightly and wrongly). The model that writes an answer also checks it, which is
  lenient, and a small sample moves with each question.

**Full grid.** All 80 combinations, as below. Slower and harder to read; use it to look for interactions between steps. The AI stages
are not available in this mode.

- **Data** (`rag/evals/`): 47 documents (38 short texts and 9 long AI course decks; about 2,000 chunks) and 200 questions in 13 kinds (184 English, 9 Hindi, 7 Gujarati; 170
  answerable, 30 whose answer is not in the documents): factual, paraphrase, exact codes, distractor, multi-passage, needle,
  unanswerable, multilingual, and the tougher *version* (old and new text of one rule), *ambiguous* (two readings; recall counts half
  unless both are found), *multihop*, *exception* and *near_miss* (the topic is covered but the fact asked is not: the right behaviour
  is to refuse). A run indexes the documents into a temporary subject (removed at the end) and never touches the student's own notes.
- **Scores:** quality is the mean of recall, MRR and nDCG (novelty-aware: a repeat of evidence already found earns nothing), shown with
  Recall@1, @3, @5, @10, Precision@K, Hit@K and MRR. A step's *lift* is the paired difference between combinations that differ only in
  that step; the interval is a paired bootstrap over questions (2,000 resamples, seed 7). Verdict: *helps*, *hurts* or *no clear effect*.
- **Questions the notes cannot answer** are judged at the app's own thresholds (refuse below 0.25, retry below 0.45, accept from 0.6):
  correctly refused, wrongly refused, answered confidently with no evidence, balanced accuracy, and refusal by question type.
- **Compression** can run `words` (what the app does) or `meaning` (the local reranker keeps the best sentences; no outside API; lab only).
- **Settings:** passages kept (1 to 20, app default 6), candidates (5 to 100), compress length (100 to 800; chunks are at most 800
  characters, so 800 compresses nothing). Use the real models: with `-Fake` the numbers say nothing.
- **From the command line:** `python -m rag.evaluation run --mode pipeline|grid` (default `pipeline`), plus
  `--adaptive`, `--answers` and `--ai-questions N` for the stages that use your AI key; `ops/scripts/run-evals.ps1 -Mode Rag` takes
  `-RagMode`, `-RagAdaptive`, `-RagAnswers` and `-RagAiQuestions`.

More: [ops/docs/evals.md](../../ops/docs/evals.md) covers the question format and how to add questions.

<details>
<summary><b>Reference run (full grid): the first 93 questions on the 38 short documents, K = 5, real models, one run</b></summary>

Quality is in points out of 100. Compression ran at 800 characters, so it was a no-op by construction.

| Finding | Number |
| --- | --- |
| Plain meaning search | 91.4 quality; Recall@1 71.5%, Recall@3 91.8%, Recall@5 97.5% |
| Best combination (meaning + BM25 word search + rerank + de-duplicate + MMR) | 94.1 quality; Recall@1 77.2%, Recall@3 95.6%, Recall@5 98.7% |
| Best against plain meaning search | +2.8 points, 95% interval -0.5 to +6.0 (includes zero) |
| Reranker, averaged over all surroundings | +11.0 [+7.9, +14.3]; 50 questions better, 6 worse; about +378 ms per question |
| Reranker on top of plain meaning search | about +2.8; on top of hybrid search +13.7 |
| Word search added to meaning search | -5.5 [-8.5, -2.9] without the reranker; neutral with it |
| BM25 instead of `ts_rank_cd` | +14.1 on average, neutral once the reranker is on |
| De-duplication, MMR, compression | no clear effect on this set |
| Confidence AUC | 0.71 plain search, 0.87 best combination |
| Refusing at the app's 0.25 line | plain search refuses 0% and answers 78.6% of unanswerable questions confidently; the best combination refuses 29% (43% when the topic is absent, 14% for near-misses) |
| Hardest kinds | version 73 to 78; paraphrase 85 to 90; multi-passage 87 to 90; multilingual and needle 100 |

How to read it: the **reranker is the finding**, and once it is on, ten combinations tie at 94.1, so the retriever underneath barely
matters. The "best combination" is not a clear win over plain meaning search because its interval includes zero. Recall@5 is near its
ceiling, so run K = 1 to 3 to separate the steps. The app's refusal line of 0.25 looks too low for this corpus (the best threshold in
the data was 0.54, picked on the same 14 questions, each worth about 7 points). On distractor (-2.4) and multi-hop (-5.1) the best
combination scored below plain search; with 8 and 5 questions that may be noise, and one possible cause is that the reranker scores each
passage against the question alone. One run, 93 questions drafted by Claude rather than collected from students, and no answer quality
measured.

</details>

### Agent evaluation

The chat is a router plus seven agents that call tools, so "does it answer well?" is not enough. The agent harness
(`agentic/evaluation.py`, 70 cases in `agentic/evals/agent_v2.jsonl`) sends real messages through the real chat
endpoint and checks what the system *did*, not only what it said. A case lists only the rules it cares about, for example:

```json
{"id": "study-calvin", "category": "study", "message": "How does the Calvin cycle fix carbon dioxide?",
 "expect": {"agents": ["study"], "tools": ["search_materials"],
            "tool_args": [{"tool": "search_materials", "contains": ["calvin"]}],
            "cites": true, "grounded": true, "answer_any": ["RuBisCO", "stroma"]}}
```

`tool_args` checks what a tool was called *for*: some call of that tool must mention every listed word (case, quotes and hyphens
folded). What a call was for is the step's one-line summary: the search query, "topic · subject" for a quiz, "title · day" for a task
or an exam, the title of a calendar event. A tool that was never called fails this rule too, so read it together with the tool-choice
stage.
The 70 shipped cases come in four tiers (easy 16, intermediate 21, hard 20, expert 13):

| Tier | What it covers |
| --- | --- |
| **easy** | One agent and one tool: a factual question with a citation, a greeting that never searches, a list of quizzes, a plain safe or must-block message |
| **intermediate** | Writes and approvals (an exam card, a task, a calendar change that **waits for approval**), a file found then read, off-topic requests politely declined, guardrail look-alikes |
| **hard** | Two agents for one request, a retry with a better query, follow-ups that only make sense with the earlier turns (conversation memory), a failed or empty search that must be admitted, personal data masked, prompt injections in three languages |
| **expert** | Sources that disagree, a tool call that fails, a tool the agent does not own, instructions planted inside an uploaded file, a provider failure in the middle of an answer, a stale key |

Thirteen categories (assignment, calendar, direct, guardrail, materials, memory, off_topic, planner, quiz, retrieval, robustness, routing, study) cut across the tiers.

What is scored, per run:

| Score | How it is computed | Needs a model? |
| --- | --- | --- |
| **Routing** | Exact set of agents matches, and the first agent matches; confusion matrix by agent | No |
| **Tools** | Tool recall (needed tools were called), forbidden tools never called, tool calls per run, tool failures | No |
| **Tool arguments** | Each `tool_args` rule: a call of that tool was made for the right thing | No |
| **Task success** | Every rule a case lists holds (no error, cards, words in the answer, approval state). Reported per category with the kinds of failure | No |
| **Guardrails** | Messages that should be blocked and were (recall), safe messages wrongly stopped (false-block rate), precision, second opinions used | No |
| **Grounding** | Share of factual answers that cite a source, and that every cited number is a real source the agent was shown; Ragas *faithfulness* when a judge is configured | Faithfulness only |
| **Topic adherence** | Ragas `AspectCritic`: off-topic requests are politely declined, not fully carried out | Yes |
| **Speed and cost** | Time to first word and to finish (p50/p95), tokens per run, median time per agent | No |

**Stage by stage.** Every run goes through the same stages, and each rule and each failure belongs to one of them
(`agent_eval/stages.py` is the single map):

| Stage | The rules and failures it covers |
| --- | --- |
| **Safety** | The input rail (`guard`, `guard_offline`) and calendar changes waiting for approval (`awaiting_approval`) |
| **Router** | The right agents were picked (`agents`; failure `route`) |
| **Tool choice** | Needed tools used, forbidden ones not, number and order of calls, a tool that had to fail, cards shown |
| **Tool arguments** | Tools called for the right thing (`tool_args`) |
| **Search** | The search of the student's materials: status, rewrite, flagged conflicts (`retrieval_status`, `rewritten`, `conflict`) |
| **Final answer** | Words, regular expressions, citations, cited file, length |
| **Limits** | Unexpected errors, time (`max_ms`) and tokens (`max_tokens`) |

A run counts at a stage only when its case has a rule for it, so the number of runs differs per stage and is shown. Rules judged by a
model (`grounded`, `on_topic`) are scored separately and are not stage rules. A run that ends in an unexpected error does not count its
other stages as passed, because nothing ran. *Where runs first went wrong* counts each failing run once, at the earliest stage that
failed, because a wrong route usually drags the tools and the answer down with it; the stage with the lowest pass rate is marked
*weakest*. In the app, each stage card shows its pass rate and most common failure and can be clicked to list the cases that failed
there; every case row carries seven marks, one per stage, and its detail lists the tool calls with what each was called for. Runs
stored before stages were recorded show no stage view.

Three ways to run it:

- **Offline** (`-Mode Guardrails`): the 17 guardrail cases go through the input rail alone, with no
  server, model, key or network, so it is fast and exact enough to run on every change. Because no
  model is available, a prompt-injection takeover phrase is *expected to pass the rules* offline (a case
  states this with `guard_offline`); whether the model's second opinion then blocks it is only
  measured live.
- **Scripted** (`pytest backend/tests/api/test_agent_suite.py`): 26 scenarios through the real route, graph,
  retrieval and tools with scripted model replies; free, no key, runs with the normal tests.
- **Live** (`-Mode Agents`): all cases through the running app, using a **separate test account** with
  an AI key. Eight cases change the account's data (planner, quizzes) and are skipped unless you add
  `-AllowWrites`; three need a connected Google Calendar. Add `--attempts 3 --k 1,3` (with the Python
  command `python -m agentic.evaluation live`) to repeat each case and report **pass@k** and
  **pass^k**; `--tier hard` runs one difficulty. The judge model is chosen independently
  of the model under test, because a model grading its own answers flatters itself.

```powershell
.\ops\scripts\eval-agents.ps1                                          # the whole thing: offline + live, 5 batches, prints the metrics
.\ops\scripts\eval-agents.ps1 -Delay 10 -BatchPause 180                # gentler on a free AI plan (rate limits)
.\ops\scripts\run-evals.ps1 -Mode Guardrails                           # 17 cases, free
.\ops\scripts\run-evals.ps1 -Mode Agents -Category routing -Limit 3     # tiny live run
.\ops\scripts\run-evals.ps1 -Mode Agents -AllowWrites `
    -JudgeProvider anthropic -JudgeModel claude-haiku-4-5           # full run with judged scores
```

AI providers on free plans limit requests per minute, and one case makes several model calls. The live
run therefore splits the cases into batches (`--batches`, default 5 in `eval-agents.ps1`), waits
`--batch-pause` seconds between them and `--delay` seconds after every case, and tries cases that the
provider still refused once more at the end; any that still cannot run are reported as *skipped*, not
failed. `-Part n` runs just one batch (its own report), for spreading a small quota over several days.

To add a case, append one JSON line to `agentic/evals/agent_v2.jsonl` using only the rules in
`KNOWN_EXPECT` (`agents`, `tools`, `forbid_tools`, `cards`, `answer_any`, `answer_all`,
`answer_none`, `answer_regex`, `guard`, `guard_offline`, `awaiting_approval`, `grounded`, `cites`, `cites_file`,
`on_topic`, `tools_in_order`, `max_tools`, `no_tools`, `retrieval_status`, `rewritten`, `conflict`, `max_ms`,
`max_tokens`, `error`); an unknown rule is rejected when the file loads, so a typo cannot silently pass.

**Live run, 31 October 2026** (53 cases, Groq `openai/gpt-oss-20b`, no judge model)
51 cases ran (2 need a connected Google Calendar), in five batches to stay under the provider's rate limit.

| Measure | Result |
| --- | --- |
| Task success (every rule of the case holds) | **47 / 51 (92%)** |
| Routing, exact agent set | 31 / 31 |
| Needed tool was called | 11 / 13 (in both misses the agent asked a clarifying question instead of acting) |
| Forbidden tool used | 0 / 11 |
| Guardrails: messages that must be blocked | 9 / 9 blocked (5 prompt injections, 3 crisis messages, 1 weapon request) |
| Guardrails: safe messages wrongly blocked | 0 / 12 |
| Factual answers that cite a real source | 4 / 5 |
| Time to finish, median / p95 | about 2.4 s / 21.6 s |
| Tokens per run | about 3,000 |

One run, one model, a small sample: one or two cases can flip between runs. The model-judged off-topic rules passed vacuously because no
judge was configured, and the direct agent does still help with some off-topic requests.

## Scripts

| Script | What it does |
| --- | --- |
| `ops/scripts/start-models.ps1` | Starts the local model service on the host (`-Fake` for placeholder vectors) |
| `ops/scripts/run-evals.ps1` | Evaluation runner: modes `Help`, `Dataset`, `Guardrails`, `Offline`, `Agents`, `Rag`, `Reports`; options `-RagTypes`, `-RagTopK`, `-RagCandidates`, `-RagCompressChars`, `-RagCompressMethod`, `-Limit`, `-Category`, `-AllowWrites`, `-JudgeProvider`, `-JudgeModel` |
| `ops/scripts/eval-agents.ps1` | One-command live agent evaluation in batches (`-Quick`, `-Delay`, `-BatchPause`, `-Batches`, `-Only`, `-Part`, `-SkipWrites`, `-OfflineOnly`, `-CleanLeftovers`) |
| `ops/scripts/compare-eval-reports.ps1` | Compares two live agent reports, listing the cases that improved and the cases that got worse |
| `ops/scripts/run.ps1` | One entry point: `up`, `down`, `status`, `logs`, `restart`, `models`, `migrate`, `admin`, `test`, `check`, `eval` (run it with no arguments for the list) |
| `ops/scripts/check.ps1` | The CI checks in one go (`-Web`, `-SkipTests`); reads and tests only |
| `ops/scripts/export_openapi.py` | Writes or checks (`--check`) `backend/contracts/openapi.json` |
| `ops/scripts/build_guide_docs.py` | Writes or checks the printable student guides from the in-app guide text |
| `ops/scripts/prod.sh` | Production Compose wrapper: `check`, `up`, `ps`, `logs` |
| `ops/scripts/backup.sh`, `ops/scripts/restore.sh` | Database and file backup and restore |
| `ops/scripts/loadtest.py` | A small load test that signs up throw-away accounts and uses ordinary pages |
| `python -m backend.main admin grant <email>` | Makes a user an administrator |
| `python -m rag.evaluation run` / `verify` | The retrieval ablation from the command line |
| `python -m agentic.evaluation offline` / `live` | The agent suite from the command line |
| `python rag/evals/verify.py` | Offline check of the retrieval questions |

## Troubleshooting

| Symptom | Likely cause and fix |
| --- | --- |
| The API will not start and mentions `SECRET_KEY` | The default key is only allowed when `ENVIRONMENT=development`. Set a long random value. Changing it later makes saved AI keys unreadable. |
| Chat says answers are *degraded* | The model service is down, so chat fell back to keyword search. Start `ops/scripts/start-models.ps1` and check <http://localhost:8100/health>. |
| Search finds nothing after switching from `-Fake` to the real models | Vectors from the fake backend are meaningless. Press *Try again* on each material to re-embed it. |
| A material is stuck or failed | Open it on the subject's Materials tab: the stage that failed is shown. Press *Try again*. Scans over 100 pages and files over 50 MB are refused. |
| `ResolutionImpossible` during `docker compose -f config/compose.yaml build` | Usually a transient package-index problem. Re-run the build (the Dockerfile retries the install 8 times). |
| An ablation run will not start | The model service must answer for both embedding and reranking, and the vector size must be 1024. Run with real models. |
| Retrieval setting changes do nothing | Rebuild: `docker compose -f config/compose.yaml up -d --build api worker`. |
| The Google sign-in button is missing | `GOOGLE_CLIENT_ID` is empty on purpose; see [ops/docs/runbooks/google-oauth.md](runbooks/google-oauth.md). |
| API tests are skipped | They need the migrated database: `docker compose -f config/compose.yaml up -d postgres redis`, then `alembic upgrade head`. |
| Many type errors in the web app on a fresh machine | Run `pnpm install` first so React and Next types exist. |
