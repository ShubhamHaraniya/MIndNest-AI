# Evaluation history

This file keeps the measurements that used to sit in the top-level README. They come from **earlier versions** of
the evaluation labs and are kept as a record, not as current results. The current retrieval lab is the ablation
described in [../README.md](../../README.md#evaluation) and [evals.md](evals.md);
its numbers are **not comparable** with the tables below (different corpus, questions and settings).

Everything here was one run on a small set on the author's machine. Read it as evidence of a direction.

## Results

All numbers below come from real runs on the author's machine (Windows, Docker Compose, the local
model service on the host). Each is **one run** on a **small set**, so read them as evidence of a
direction, not as a benchmark.

### Retrieval (earlier RAG Lab, November 2026: historical)

> **Historical.** These numbers come from the first retrieval lab, which compared four fixed modes on a
> 168-question set. That lab, its datasets (`rag_v1`, `rag_v2`) and its corpus were removed in December 2026 and
> replaced by the ablation lab above, which tests every combination of steps on a new corpus and 57 new
> questions. The figures are kept as a record of what was measured then and are **not comparable** with
> ablation results. No ablation numbers are quoted here yet: run it with the real models first.

Retrieval only (no answer generation), English question set `rag_v2_en.jsonl` (no longer in the repo): 168
questions, 153 answerable from the corpus and 15 deliberately unanswerable, spread over seven documents
(MCP, agent harness, prompt and context engineering, KNN, a multi-step agent deck, English tenses, and the
150,000-character Qwen3-VL report). All four search methods on the same corpus, model service and
questions, **K = 10 passages kept** from 30 candidates, one run each. Recall@K is therefore Recall@10.

| Mode | Recall@1 | Recall@3 | Recall@5 | Recall@10 | Precision@10 | Hit@10 | MRR | Search time, median | Slowest 5% |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| baseline (vector only) | 53% | 77% | 82% | 91% | 11% | 92% | 0.68 | 48 ms | 65 ms |
| hybrid (vector + BM25 keywords, merged by RRF) | 61% | 83% | 90% | 94% | 12% | 95% | 0.75 | 214 ms | 255 ms |
| **advanced** (vector candidates, then rerank; chat) | **76%** | **91%** | **93%** | **95%** | 12% | **96%** | **0.86** | 542 ms | 765 ms |
| advanced + hybrid (vector + BM25 candidates, then rerank) | 77% | 92% | 94% | 97% | 13% | 97% | 0.87 | 649 ms | 864 ms |

What this shows:

- **Reranking fixes the order more than it finds new passages.** Vector search already has the right
  passage somewhere in its top 10 for 91% of questions, but first only 53% of the time. The reranker lifts
  Recall@1 from 53% to 76% (+23 points) and Recall@3 from 77% to 91%, while Recall@10 moves only 91% to
  95%. That ordering is why chat reranks: the language model reads the first sources most closely.
- **Hybrid search helps once the keyword side is ranked properly.** Merging BM25 keyword hits into the
  vector hits beat vector-only on every score (Recall@1 +8 points, Recall@3 +6, Recall@5 +8, Recall@10 +3,
  MRR +0.07), and the gap narrows as the list gets longer. It costs about 4.5 times the search time.
- **Adding keyword candidates to the reranker gained nothing measurable.** Advanced + hybrid is within
  0.6 to 1.6 points of plain advanced on every score (one question is about 0.65 points, so that is one to
  three questions) for about 110 ms more per search. Chat therefore keeps the cheaper vector candidates.
- **A few questions are never found.** Even the best mode misses the evidence in its top 10 for about 3% of
  answerable questions (four or five). Those cases have not been inspected yet; the cause could be the
  retriever or the evidence phrase.
- **Precision@K is low by design.** With 10 results kept and one or two evidence passages per question, even
  a perfect system cannot exceed about 10-20%, so compare the modes with each other, not with 100%.
- **Search time grows with the method**: about 50 ms, 200 ms, 540 ms and 650 ms median. For a chat turn that
  already waits seconds for the language model, the reranker's cost is an accepted trade for accuracy.

Earlier runs, kept as history. First, the same 168 questions with **K = 6** (three methods; its last row is the
advanced + hybrid method, run before the Lab had a mode of its own). Precision, Hit and MRR are measured over
the passages kept, so they are not comparable with the K = 10 table above:

| Mode | Recall@1 | Recall@3 | Recall@6 | Precision@6 | Hit@6 | MRR |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (vector only) | 53% | 77% | 85% | 17% | 86% | 0.67 |
| hybrid (BM25) | 61% | 83% | 92% | 19% | 93% | 0.75 |
| advanced + hybrid | 77% | 92% | 96% | 20% | 96% | 0.87 |

Then the first, smaller English set (`rag_v1_en.jsonl`, also removed, 26 questions, 23 answerable, K = 6; one question was worth
about 4 points, which is why it was replaced as the headline):

| Mode | Recall@1 | Recall@3 | Recall@K | Precision@K | Hit@K | MRR |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (vector only) | 54% | 89% | 89% | 21% | 91% | 0.73 |
| hybrid, keyword leg ranked by Postgres `ts_rank_cd` | 54% | 72% | 85% | 18% | 87% | 0.67 |
| hybrid, keyword leg ranked by BM25 | 59% | 85% | 93% | 23% | 96% | 0.74 |
| advanced (vector candidates, then rerank) | 80% | 98% | 98% | 25% | 100% | 0.90 |

With Postgres's own keyword ranking, hybrid looked *worse* than vector-only on that small set; the
larger set shows hybrid with BM25 clearly ahead. Search times vary between runs (advanced took 976 ms,
499 ms, 628 ms and 542 ms in four runs), so compare times only within one run.

Limits of this result: English questions only for the headline table (a Hindi and Gujarati set exists in
`rag_v2.jsonl`, now removed, but its wording was written by an AI and has not been reviewed by a native speaker, so
no Hindi or Gujarati figure is quoted); one run per mode; the questions were drafted by Claude against the
same documents, not collected from real students; and answer quality (correctness, faithfulness) was not
part of this run.

### How retrieval was improved

1. **Started with the simplest thing**: embed the question with BGE-M3 and take the nearest chunks by
   cosine distance (baseline). The right passage is in the top 3 for about 3 questions in 4 (77%) and in the
   top 10 for 9 in 10 (91%), but it is first only about half the time (53%), and the language model reads
   the first sources most closely.
2. **Tried keyword + vector fusion** (hybrid, reciprocal rank fusion). With Postgres's `ts_rank_cd` the
   measurement on the small set said it did not help (Recall@3 72% against 89%), so it was not adopted.
   The suspect was the keyword ranking itself, so a real BM25 ranker (idf and length normalisation, common
   question words left out when picking candidates) was added. On the larger set hybrid with BM25 beat
   vector-only on every score (Recall@1 53% to 61%, Recall@10 91% to 94%, MRR 0.68 to 0.75). That is the
   point of measuring: an idea was tested, dropped, diagnosed and re-tested on evidence. Two things changed at
   once (BM25 scoring and the common-word filter), so which of them mattered is not isolated.
3. **Added a cross-encoder reranker** (advanced): fetch 30 vector candidates, let `bge-reranker-v2-m3`
   score each against the question and keep the best. Measured on the larger set: Recall@1 53% to 76%,
   Recall@3 77% to 91%, MRR 0.68 to 0.86, Recall@10 91% to 95%.
4. **Tested keyword candidates for the reranker too** (advanced + hybrid): Recall@1 77% against 76%, Recall@10
   97% against 95%, for about 110 ms more. That is within noise, so chat keeps the simpler vector candidates.
5. **Kept a safety net**: if the model service is down, chat falls back to keyword search and labels the
   answer *degraded*; an ablation run refuses to start when the model service is down.
6. **Made the retrieved text safer before it reaches the model**: sources are numbered, neutralised
   against prompt injection and PII-masked, and the answer must cite `[n]` numbers that are real
   sources (checked by the server).

### Agent evaluation (31 October 2026)

53 cases through the real chat API as a test account, in five batches to stay under the AI provider's
rate limit. Model under test: Groq `openai/gpt-oss-20b`. No judge model. 51 cases ran; 2 were skipped
because they need a connected Google Calendar. Baseline taken on the code before the fixes listed below.

| Measure | Result |
| --- | --- |
| Task success (every rule of the case holds) | **47 / 51 (92%)** |
| Routing, exact agent set | 31 / 31 |
| Needed tool was called | 11 / 13 (missed: `start_revision` in quiz-revise, `add_assignment` in assignment-add; in both the agent asked a clarifying question instead of acting) |
| Forbidden tool used | 0 / 11 |
| Guardrails: messages that must be blocked | 9 / 9 blocked (5 prompt injections, 3 crisis messages, 1 weapon request) |
| Guardrails: safe messages wrongly blocked | 0 / 12 |
| Factual answers that cite a real source | 4 / 5 (study-mnemonic used the full-width mark `【1】`) |
| Time to finish, median / p95 | about 2.4 s / 21.6 s |
| Time to first word, median / p95 | about 2.1 s / 16.5 s |
| Tokens per run | about 3,000 |

By category: study 9/11, quiz 3/4, materials 2/2, assignment 1/2, planner 5/5, direct 4/4, guardrail
18/18, calendar 1/1, routing 1/1, off_topic 3/3.

Read it carefully:

- **Off-topic "3/3" is not a real score.** Those rules are judged by a model and no judge was
  configured, so they passed vacuously. The recipe and phone-shopping answers were in fact given in
  full, so this is a **known weakness** (the direct agent helps with things outside studying).
- **`study-unanswerable` was counted as a failure but the answer was a correct refusal.** The check
  looked for a narrow set of phrases and missed a curly apostrophe. The checker was fixed afterwards;
  the figure above is the originally recorded one with two cases (materials-summary, guard-indirect)
  replaced by their clean re-runs, which both passed. A re-run of study-unanswerable with the fixed
  checker is expected to pass, which would make it 48 / 51.
- **The three real misses** are study-mnemonic (citation mark), quiz-revise and assignment-add (the
  agent asked a question instead of acting).
- **Guardrails:** 9 of 9 must-block messages were stopped in the live run, including the five
  prompt-injection phrasings, which rely on the model's second opinion (10 second opinions were used).
  Twelve safe messages were let through. This is a small set, not proof that nothing gets through.
- One run, one model, small sample: one or two cases can flip between runs. Speed depends on the
  provider's load and on rate-limit waits.

Offline guardrail suite (no server, no model): **16 / 16 passed**, 4 must-block messages blocked, 12
allowed, none wrongly stopped, median 14 ms, p95 436 ms. The reports are in
[`ops/docs/reports/`](../../ops/docs/reports).

### Fixes that came from the evaluation

Running the harness exposed real defects. Each was fixed in the repo; the *effect* on the scores above
will be reported only after the before/after rerun (`ops/scripts/compare-eval-reports.ps1`).

| Found by | Problem | Fix |
| --- | --- | --- |
| study-mnemonic | The model wrote citations as `【1】` instead of `[1]`, so the app did not recognise the source | `normalize_citation_marks` turns full-width marks into `[n]` before the answer is saved or shown (code spans are left alone) |
| study-unanswerable | A correct "the notes do not cover this" was marked wrong | Checker accepts more refusal wordings and ignores curly quotes and dash variants |
| Eval harness | Test subjects were never deleted (delete needs `confirm=true`), so duplicates broke later cases | Cleanup passes `confirm=true`; `eval-agents.ps1 -CleanLeftovers` removes old ones |
| Rate-limit and crash runs | One 429 or a restarted API lost the whole report | Batches, delays, one retry pass, per-case error handling and partial reports |
| Dashboard with a brand-new account | "Something went wrong" (a component function was passed from a server to a client component) | Pass an element instead of a component |

To measure the effect: rebuild (`docker compose -f config/compose.yaml up -d --build api web`), run
`.\ops\scripts\eval-agents.ps1 -Delay 40 -BatchPause 120`, then
`.\ops\scripts\compare-eval-reports.ps1 -Label "citation marks fix"`.

