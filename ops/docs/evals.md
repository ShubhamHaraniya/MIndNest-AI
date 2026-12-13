# Evaluations

Two measurements live here. Both run on the **Evaluation Lab** page (`/eval`) and from the command line.

| Tab / folder | What it answers | Needs |
|---|---|---|
| **Retrieval** (`rag/evals/`) | What does each step of retrieval add, alone and combined? | The stack and the model service. No AI key. |
| **Agents** (`agentic/evals/`) | Do the study agents route, use tools and stay safe? | The stack, and an AI key for the live mode. |

Reports are written to `ops/docs/reports/` as `.md` (readable) and `.json` (data).

## Retrieval ablation (`rag/evals/`)

The question it answers: *which parts of the search pipeline are worth having?* It has two modes.

- **Focused pipeline (default).** 32 settings: meaning search, or meaning + BM25 word search, with every
  on/off setting of reranker, de-duplicate, MMR and compress. The result is a ladder (plain meaning search,
  then + reranker, + word search, + de-duplicate, + MMR, + compress, each compared with the row above and
  given a verdict), a check of whether each step is still needed in the full pipeline, the simplest
  pipeline the data cannot tell from the best, and the not-in-the-documents behaviour (a threshold sweep,
  at the app's thresholds, by kind of question, and a threshold picked on half the questions and scored on
  the other half). No AI key.
- **Your AI key (optional).** `adaptive` runs the app's real adaptive search (rewrite, retry) on a sample of
  5 to 60 questions (default 20, stratified by kind) against one plain pass; `answers` also writes the
  answer and checks that its claims come from the sources and that its citations are real. They cost
  tokens (about 3 and 5 calls per question), vary from run to run, and the model that writes an answer
  also checks it, which is lenient. Without a saved key the run is refused up front.
- **Full grid.** All 80 combinations, below. Use it to look for interactions between steps.

The grid switches the steps on and off in **every combination**, runs the same questions through each, and
reports what each step adds (with a margin of error) and what it costs.

### What is switched

| Axis | Settings | In the app |
|---|---|---|
| Retriever | meaning search (`vector`), word search (`ts_rank_cd`), word search (BM25), meaning + word (`ts_rank_cd`), meaning + word (BM25) | `retrieve` and `fuse` (reciprocal rank fusion, k = 60) |
| Rerank | off / on | `rerank_pool` (the cross-encoder in the model service) |
| De-duplicate | off / on | `dedupe` (similarity above 0.85 is dropped) |
| MMR | off / on | `mmr` (lambda 0.75) |
| Compress | off / on | `compress` (keeps the sentences closest to the question) |

5 retrievers x 2 x 2 x 2 x 2 = **80 combinations**. Nothing is re-implemented: the lab calls the same
functions the chat uses. To keep a run fast, each question is searched once per retriever and reranked
once; all 80 combinations are then built from those saved lists.

Steps that need a language model (query rewriting, HyDE, multi-query, AI judges) and re-ordering of the
final prompt are deliberately **not** in the grid: they cost tokens and vary run to run, which would
blur the comparison.

### The documents and questions

`corpus/` has 47 documents (38 short texts and 9 long AI course decks, about 2,000 chunks) and `questions.jsonl` has **200 questions**
(170 answerable, 30 not), written so that each kind of question stresses a different step:

| Kind | Count | Stresses |
|---|---|---|
| factual | 20 | the baseline: one clear passage holds the answer |
| paraphrase | 26 | meaning search: the question shares few words with the answer |
| exact | 20 | word search: codes, names and numbers that embeddings blur |
| distractor | 16 | rerank: look-alike passages, an old and a new version of the same handbook |
| multi | 17 | de-duplicate and MMR: the answer needs two passages, and a near-copy of a document is present |
| needle | 15 | compress: one fact inside a long passage |
| unanswerable | 15 | the confidence score (should be low when the answer is not in the documents) |
| multilingual | 17 | Hindi and Gujarati questions and documents, and cross-language ones |
| version | 7 | rerank: an old and a new text of the same rule; only the current one is right |
| ambiguous | 10 | retrieval breadth: the question has two readings, and recall counts only half unless both readings are found |
| multihop | 13 | the answer needs two linked passages, the second found only through the first |
| exception | 9 | a rule and its carve-out sit in different passages |
| near_miss | 15 | the confidence score: the topic is covered but the fact asked is not in the documents (should be refused) |

184 questions are English, 9 Hindi and 7 Gujarati. The first 93 use the short documents; the other 107 were written from the 9 course decks. The Hindi and Gujarati wording is AI-written and has
not been reviewed by a native speaker, so quote the English numbers first.

**An honest note on difficulty.** The five newer kinds were written to test real failure modes (two readings,
old against new rules, linked passages, a topic that is covered but the fact is missing), not to push a score
down: every question has a real answer or a real absence, and `verify.py` checks the evidence. They are not
proven hard. A quick word-search-only (BM25) check found them only slightly harder than the older kinds
(first relevant passage ranked first for 79% of them against 74%, found in the top 6 for 93% against 92%).
How hard they are for meaning search plus the reranker is only known after a run on the real models. The
easiest ways to make results less saturated are a small K (1 to 3) and a larger corpus. The "ambiguous"
and "near_miss" judgments (which readings count, what counts as absent) are the author's and may be argued.

### Running it

- **In the app:** Evaluation Lab, Retrieval tab, *New ablation run*. A run indexes the documents into a
  temporary subject of yours (it is archived while the run goes and deleted when it ends, even if you
  stop it) and never searches your own materials.
- **From the command line**, with the stack and the model service up:

  ```
  .\ops\scripts\run-evals.ps1 -Mode Rag                    # focused pipeline, all questions
  .\ops\scripts\run-evals.ps1 -Mode Rag -RagTypes exact,multi
  .\ops\scripts\run-evals.ps1 -Mode Rag -RagMode Grid      # all 80 combinations
  .\ops\scripts\run-evals.ps1 -Mode Rag -RagAdaptive -RagAnswers -RagAiQuestions 20   # uses your AI key
  python -m rag.evaluation run --email you@example.com --password ...
  ```

- **Offline check** (no database, no model service): `python rag/evals/verify.py` (or `-Mode Dataset`).
  It chunks every document with the app's own chunker and fails if a question's evidence is missing,
  falls across a chunk boundary, or is so vague that it matches more than 8 chunks or more than 3 files.
  Evidence that appears in two chunks (a repeated passage, on purpose) is only noted.

The run dialog (and the CLI flags `--top-k`, `--candidates`, `--compress-chars`) sets three numbers that every
combination shares: passages kept (1 to 20, app default 6), candidates per search (5 to 100, app default 30,
never fewer than the number kept) and the compress length (100 to 800). A smaller K (1 to 3) leaves more room
for steps to show a difference, because with 142 chunks and K = 6 the right passage is almost always found.

Run it with the **real models** (`.\ops\scripts\start-models.ps1`). With `-Fake` the vectors are hashes and
the "reranker" counts shared words, so the run works but the numbers say nothing about the real system.

### How to read the result

- **Quality** is the mean of recall, MRR and nDCG over the answerable questions. nDCG is novelty-aware:
  a second passage that repeats evidence already found earns nothing, so repeats are penalised.
- **Lift** of a step is the paired difference in quality between combinations that differ only in that
  step, averaged over every surrounding where it can be tested (for example rerank is tested in 40
  pairs). The interval is a paired bootstrap over the questions (2000 resamples, fixed seed 7).
- **Verdict:** *helps* when the whole 95% interval is above zero, *hurts* when it is below, otherwise
  *no clear effect*. With about 80 answerable questions a small effect cannot be told from noise; "no clear
  effect" is not "proven useless".
- The page also shows the build-up ladder (add one step at a time), take-one-away from the full
  pipeline, add-one-to-plain-search, whether steps help each other, every combination ranked (with the
  best size and best speed trade-offs marked), and the passages returned for every question.
- **Classic scores** are shown beside quality: Recall@1, @3, @5 and @10, Recall@K (K is the number of
  passages kept), Precision@K (relevant passages divided by K; a passage that repeats evidence counts
  again, unlike nDCG, so repeats are not penalised here), Hit@K (at least one piece of evidence found)
  and MRR. Precision@K is capped well below 1 for questions that need one passage, which is normal.
- **Questions whose answer is not in the documents.** The report applies the app's own refusal
  thresholds (refuse below 0.25, retry below 0.45, accept from 0.6) to the confidence of each
  configuration and gives: the share of unanswerable questions correctly refused, the share of
  answerable ones wrongly refused (over-refusal), confident wrong answers (unanswerable but above the
  accept line), balanced accuracy at the best threshold, and refusal per question type (the near-miss
  kind is the hard one). Only retrieval confidence is judged; no answer is generated, so a
  correct refusal here does not prove the written answer would also be right.
- **Compression method.** `words` is what the app does: keep the sentences closest to the question by
  word overlap and cut at a length. `meaning` scores each sentence of long passages with the local
  reranker and keeps the best ones in their original order. It needs no outside API but costs extra
  reranker calls (visible in the time column), can only drop sentences (it cannot paraphrase), is
  available in the lab only and is not used in chat. Its quality on real models has not been measured yet:
  run the lab once with each method and compare.
- **Time** is measured per stage in the run and added up per combination; it depends on your machine.
- The app's default `RAG_COMPRESS_CHARS` is 900 but chunks are at most 800 characters, so compression
  does nothing there today. The lab uses 400 so the effect can be seen; set the same value in the app
  if the report says compression is worth it.

### Writing questions

One JSON object per line in `questions.jsonl`:

```json
{"id": "exact-01", "type": "exact", "language": "en", "question": "What does error E-3310 mean on the NetLab-7 router?", "answerable": true,
 "reference_answer": "The DHCP pool is exhausted: every address in the configured pool is already leased.",
 "evidence": [{"phrase": "Error E-3310 means the DHCP pool is exhausted"}], "targets": ["keyword"], "tags": []}
```

- `targets` names the step the question is meant to stress (`baseline`, `vector`, `keyword`, `rerank`,
  `dedupe`, `mmr`, `compress`, `abstain`); it is for readers of the file and does not change scoring.
- `file` is matched loosely against the document name. Leave it out when any document may hold the answer.
- A `phrase` of 4 to 12 words must sit **whole inside one chunk**. Put wordings of the same fact in one
  phrase separated by `||`; a passage counts when it contains any one of them.
- Unanswerable questions use `"answerable": false` and no evidence.
- After any edit run `python rag/evals/verify.py`.

## Agents (`agentic/evals/`)

`agents/agent_v2.jsonl` holds the scripted cases and `agents/corpus/` the two small notes they search.
The offline mode checks the guardrails with no server or key; the live mode drives the real chat as a
test student. See `ops/docs/runbooks/agent-evaluation.md`.

Each run is broken down by stage: safety, router, tool choice, tool arguments, search, final answer and
limits. A case can check what a tool was called for with `tool_args`, for example
`"tool_args": [{"tool": "search_materials", "contains": ["calvin"]}]`: some call of that tool must mention
every word. The Agents tab shows a pass rate per stage, where runs first went wrong, and the stages of
every case.

## Adding the older 168-question set

`rag/older_set.jsonl` holds the 168 English questions of the earlier four-mode lab, converted to this lab's format (ids start
with `older-`). They are about seven study documents that are not kept in the repository, so they are not part of
`rag/questions.jsonl` until you add the documents:

```
python rag/evals/add_older_set.py --documents <folder with the seven files>
python rag/evals/add_older_set.py --undo        # back to the original set
```

The script lists the seven names it needs (a `.pdf`, or a `.txt`/`.md` of the same name), changes nothing if one is missing, writes the
documents into `rag/corpus/`, appends the questions and runs the same check as `rag/verify.py`. Adding them also adds passages for the
original questions to search through, so compare the two sets by their ids or question types.
