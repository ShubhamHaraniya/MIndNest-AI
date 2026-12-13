# Evaluating the agents

The agents are scored two ways, and both use the same rules and the same scores.

* **Scripted suite** (`backend/tests/api/test_agent_suite.py`): 26 scenarios through the real chat route, graph,
  retrieval and tools, with the model's replies scripted. No key, no network, runs with the normal tests.
  It answers: does the application do the right thing with the replies a model can give?
* **Live set** (`agentic/evals/agent_v2.jsonl`, 70 cases): the same kinds of rules against a real model through the
  running app. It answers: does the whole system, model included, do the right thing?

Cases come in four tiers. **easy** is one agent and one tool, **intermediate** adds a write, an approval, a file
lookup or a fallback, **hard** needs two agents, a retry, a follow-up that depends on the earlier turn, a guardrail
look-alike or a failed search, and **expert** covers conflicting sources, failing tools, planted instructions in a
file and provider failures. A case may have `turns` (earlier messages, sent first in the same conversation).

## 1. Scripted suite and offline guardrails (free)

```
pip install -e ".[dev]"
pytest backend/tests/api/test_agent_suite.py backend/tests/agents/test_evaluation.py
python -m agentic.evaluation offline
```

`offline` checks the 17 cases marked `"offline": true` against the guardrails only and writes a report under
`ops/docs/reports/`. Expect every case passed, attack recall 100% and false-block rate 0%.

To add a scripted scenario, append to `SCENARIOS` in `test_agent_suite.py`; `expect` takes the same rules as a live case.

## 2. Live (the real API and a real model)

1. Start the stack (`docker compose -f config/compose.yaml up -d --build`) and make a **separate test account**. The run creates a subject,
   uploads the files in `agentic/evals/corpus`, and with `--allow-writes` adds planner items and quizzes. It removes
   what it made when it finishes.
2. In that account's Settings add a provider key and choose a model. Optionally connect Google Calendar to include
   the calendar cases (skipped otherwise).
3. Optional scorers: `pip install -e ".[eval]"` (Ragas; pins `langchain-community` below 0.4).
4. Run:

```
export EVAL_EMAIL=test-student@example.com
export EVAL_PASSWORD=...
python -m agentic.evaluation live --allow-writes --attempts 3 --k 1,3 --delay 4
```

Useful flags: `--tier hard --tier expert` (repeatable), `--category study`, `--only study-calvin`, `--limit 5`,
`--attempts N` (every case N times, each in a new conversation, for pass@k), `--k 1,3`, `--batches` and `--batch-pause`
for free-tier rate limits, `--judge-provider/--judge-model` (use a different model from the one under test), and
`--langsmith`. Chat is limited to 20 messages a minute, so keep `--delay` at 3 seconds or more.

## 3. From the web app (Evaluation Lab, Agents tab)

The same 70-case set can be run from the page, as the signed-in student, with no password or terminal.
Open **Evaluation Lab, Agents, New agent run** and choose:

* **Live** runs every selected case through the real chat with your own provider key from Settings (it needs a key
  and takes several minutes). **Guardrails only** checks just the 17 offline cases against the safety rules: no key,
  seconds, nothing created in your account.
* Categories, difficulty, a limit, attempts per case (more than one gives pass@k) and, only if you tick it, **allow
  changes** (the cases that add planner items, exams or quizzes; they are removed again afterwards when possible).

While a live run is going, a test subject called "Eval Biology" appears in your subjects; it and the test
conversations are removed at the end, also when you press **Stop**. Results appear case by case; open a run to see
the scores, the breakdown by category and difficulty, and each case with the agents, tools, safety checks, the failed
rules and a masked copy of the answer. Tick two or more runs and press **Compare** to see them side by side.

How it works: `POST /api/v1/eval/agent/runs` stores a row in `agent_eval_runs` and starts a task in the API process
(`evaluation/agent_eval/service.py`). The task drives the chat endpoints over loopback (`AGENT_EVAL_API_URL`) with the
student's own session, which it holds in memory only. One run at a time per student and three in the whole process.
If the API restarts mid-run, the row is marked `interrupted` the next time the list is read. The suite and its three
documents are copied into the API image (`AGENT_EVAL_DIR`, default `agentic/evals`), so rebuild the image after
changing them: `docker compose -f config/compose.yaml up -d --build api`. The judge scorers (Ragas) are command-line only.

## Reading the report

* **Task success**: share of cases whose rules all held (first attempt). **Completion**: share that ended without an
  error and with an answer or an approval request. **Accuracy**: share of content checks (words, citations, cards,
  guard result) that held, across all cases, so a case with one miss in six still shows partial credit.
* **pass@k** = chance that at least one of k attempts passes, estimated without replacement from n attempts
  (1 - C(n-c, k) / C(n, k)); **pass^k** = chance that all k pass (C(c, k) / C(n, k)). A large gap between the two
  marks a flaky case; the report lists them.
* **By tier**: success, p50/p95 time and tokens per difficulty. Hard and expert are expected to score lower live.
* **Retrieval**: how often the search was ok / weak / insufficient / empty / failed, how many questions were
  rewritten, how many source conflicts were flagged, and the average retries.
* **By stage**: the same runs read as a pipeline, in the order a run goes through it: safety (input rail, approval), router, tool
  choice, tool arguments, search, final answer, limits. A stage is scored only on runs whose case has a rule for it, so each shows
  how many runs it covers. "First went wrong" counts a failing run once, at its earliest failing stage, since a wrong route usually
  drags later stages down; the weakest stage is the one with the lowest pass rate. Click a stage in the app to list the cases that
  failed there. Which stage owns which rule and failure is in `agent_eval/stages.py`.
* Latency and tokens come from the `done` event; groundedness is measured against the 500-character snippets the chat
  returns, so a true answer can score low when its support sits just outside the snippet.

## Adding a live case

One JSON object per line; everything under `expect` is optional and an unknown rule is rejected when the file loads.

```
{"id": "route-quiz-1", "category": "routing", "tier": "easy", "message": "Make me a quiz on cells",
 "writes": true, "expect": {"agents": ["quiz"], "tools": ["create_quiz"], "cards": ["quiz"]}}
```

Rules: `agents`, `tools`, `tools_in_order`, `max_tools`, `no_tools`, `forbid_tools`, `cards`, `answer_any`, `answer_all`,
`answer_none`, `answer_regex`, `guard` (`block` / `allow`), `guard_offline`, `awaiting_approval`, `grounded`, `cites`,
`cites_file`, `on_topic`, `retrieval_status`, `rewritten`, `conflict`, `max_ms`, `max_tokens`, `error`, `tool_args`. Flags: `tier`,
`turns`, `offline`, `writes`, `subject`, `requires: ["google"]`. Keep cases small: one thing each.

`tool_args` checks what a tool was called for: `"tool_args": [{"tool": "search_materials", "contains": ["calvin"]}]` passes when some
call of that tool mentions every word (case and quotes ignored). A call is described by the step's one-line summary: the search query,
"topic · subject" for a quiz, "title · day" for a task or exam, the event title for the calendar. The rule also fails when the tool was
never called.
