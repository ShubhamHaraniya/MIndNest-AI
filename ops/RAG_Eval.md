# RAG evaluation: Dense only, Hybrid, Hybrid + Reranker

200 questions (170 answerable, 30 not in the documents) over 47 documents / 2001 passages. Top 5 passages per question. Quality is the average of recall, MRR and nDCG, in points out of 100. Intervals are 95% bootstrap intervals over the questions.

This report covers the three search types only. Self RAG is a chat feature and is not scored here. The 30 questions that are not in the documents were written to test Self RAG's fallback, so the three types are scored on the 170 answerable questions.

## What to take away

- Hybrid + Reranker is the best type: quality 88.4, against 73.4 for Dense only (+15.0 points).
- Hybrid against Dense only: +4.7 points [+0.7, +8.6]. It helps, but only a little, and the interval is close to zero.
- Hybrid + Reranker against Hybrid: +10.3 points [+6.3, +14.3]. The reranker is where almost all of the gain comes from.
- Speed: Dense only takes 80 ms per question, Hybrid 446 ms, Hybrid + Reranker 908 ms. The reranker costs about 460 ms more than Hybrid for 10 more points.
- Hybrid is worse than Dense only on three kinds of question: ambiguous (57.9 against 67.9), multilingual (75.8 against 80.7) and multi-hop (79.4 against 81.6). The reranker fixes multilingual and multi-hop, and brings ambiguous back to 67.5, level with Dense only.

## The three types side by side (K = 5)

| Type | Quality | Recall | MRR | nDCG | Precision | ms |
|---|---:|---:|---:|---:|---:|---:|
| Dense only | 73.4 | 80.0 | 69.7 | 70.6 | 22.7 | 80 |
| Hybrid | 78.2 | 86.2 | 73.2 | 75.2 | 24.2 | 446 |
| Hybrid + Reranker | 88.4 | 93.8 | 85.1 | 86.5 | 27.2 | 908 |

Precision is capped near 1/K to 2/K because most questions have one or two evidence passages, so compare the types with each other and not with 100.

## What each step adds

| Step | Lift (points) | Verdict |
|---|---:|---|
| Hybrid against Dense only | +4.7 [+0.7, +8.6] | helps |
| Hybrid + Reranker against Hybrid | +10.3 [+6.3, +14.3] | helps |

## By kind of question (quality at K = 5)

| Kind | Dense only | Hybrid | Hybrid + Reranker |
|---|---:|---:|---:|
| ambiguous | 67.9 | 57.9 | 67.5 |
| distractor | 79.0 | 83.5 | 89.2 |
| exact | 82.4 | 90.9 | 97.1 |
| exception | 71.0 | 84.9 | 100.0 |
| factual | 71.3 | 80.1 | 89.9 |
| multi | 75.4 | 85.6 | 87.7 |
| multihop | 81.6 | 79.4 | 85.7 |
| multilingual | 80.7 | 75.8 | 92.4 |
| needle | 64.7 | 80.0 | 98.1 |
| paraphrase | 62.7 | 65.3 | 80.7 |
| version | 73.2 | 74.6 | 78.5 |

Reading the table:

- Hybrid + Reranker is the best type on every kind of question except ambiguous, where Dense only is 0.4 points ahead (67.9 against 67.5).
- The biggest gains over Dense only are needle (+33.4), exception (+29.0), paraphrase (+18.0) and factual (+18.6).
- Hybrid alone helps most on needle (+15.3) and exception (+13.9). This fits word matching being good at finding a single sentence inside a long passage.
- Ambiguous questions are the weakest for every type (best 67.9). A question that fits two passages needs both, and none of the three types reliably returns both.

## Recall, MRR and nDCG at K = 5, 10 and 30

The lab now reports every metric at K = 5, 10 and 30 (Recall@K, Hit@K, MRR@K, nDCG@K, Precision@K and Quality). The numbers above are K = 5. Run the lab again and download the report from the Evaluation Lab page to get the K = 10 and K = 30 tables; that report has the same layout as this file, with one table per K and a "Recall as K grows" table.

## How to read the metrics

- Recall@K: the share of the evidence found anywhere in the first K passages.
- Hit@K: the share of questions with any evidence in the first K passages.
- MRR@K: one divided by the rank of the first passage that holds evidence (0 when none does).
- nDCG@K: each evidence item earns more the higher it ranks; repeats earn nothing.
- Precision@K: the share of the K passages that hold evidence. A repeated copy of the evidence counts again.
- Quality: the average of recall, MRR and nDCG at that K.

## Method

The same 200 questions and 47 documents are run through Dense only, Hybrid and Hybrid + Reranker with the same functions the chat uses (including the version handler, which keeps only the newest version of a document). Each question is scored on whether the passages returned hold its evidence. Seed 7, 2000 bootstrap rounds, and a per-question difference smaller than half a point counts as a tie.

To repeat the run: open Evaluation Lab, then the RAG tab, then start a run and download the Markdown report. From a terminal: `python -m rag.evaluation run --depths 5 10 30`.

An earlier version of this file reported an 80-combination ablation (keyword scorer, reranker, de-duplication, MMR, compression). It showed that the reranker and BM25 scoring moved quality, and that de-duplication, MMR and compression changed nothing on these questions. The old file is kept in `_backup/RAG_Eval-80-combinations.md`.
