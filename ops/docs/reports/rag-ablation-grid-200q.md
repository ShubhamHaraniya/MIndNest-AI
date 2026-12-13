# RAG ablation report

200 questions (170 answerable, 30 unanswerable) over every combination of 80 retrieval settings. Quality is the average of recall, MRR and nDCG, in points out of 100. Intervals are 95% bootstrap intervals over the questions.

## What to take away

- The best combination is meaning + word (BM25) + rerank + de-duplicate + MMR: quality 88.5 against 73.4 for plain meaning search (+15.0 points, 95% interval +10.2 to +20.1).
- The step that helps most on average is: BM25 instead of ts_rank_cd (+17.0 points, interval +13.8 to +20.5).
- Word search instead of meaning search makes results worse on average (-17.2 points, interval -22.1 to -12.6).
- No clear effect, in either direction, on these questions: Add word search to meaning search (hybrid), De-duplication, MMR (variety), Sentence compression.
- Compression changes the context by +0 characters per question (+0%) and the evidence kept by +0.0 points.
- Repetition between the passages changes by -0.1 points with de-duplication and -0.2 with MMR (negative means less repetition).
- The reranker adds about 418 ms per question and changes quality by +14.5 points.
- The confidence score separates answerable from unanswerable questions with AUC 0.81 for the baseline and 0.92 for the best combination (0.5 is a coin flip, 1.0 is perfect). At the app's own refusal line the best combination refuses 43% of the unanswerable questions, wrongly refuses 2% of the answerable ones, and answers 7% of the unanswerable ones with high confidence.

## What each step adds

Averaged over every surrounding the step can be tested in (paired by question). Wins and losses count questions whose score moved by more than half a point.

| Step | Lift (points) | Wins | Losses | Verdict | Context size | Time |
|---|---|---|---|---|---|---|
| Add word search to meaning search (hybrid) | +0.4 [-1.8, +2.5] | 43 | 55 | neutral | +67 chars | +171 ms |
| Word search instead of meaning search | -17.2 [-22.1, -12.6] | 30 | 107 | hurts | +91 chars | +107 ms |
| BM25 instead of ts_rank_cd | +17.0 [+13.8, +20.5] | 107 | 12 | helps | -103 chars | +265 ms |
| Reranker | +14.5 [+11.8, +17.3] | 122 | 14 | helps | +4 chars | +418 ms |
| De-duplication | +0.0 [+0.0, +0.1] | 1 | 0 | neutral | +1 chars | +1 ms |
| MMR (variety) | +0.0 [-0.0, +0.0] | 1 | 1 | neutral | +0 chars | +1 ms |
| Sentence compression | +0.0 [+0.0, +0.0] | 0 | 0 | neutral | +0 chars | +0 ms |

## Building up from the baseline

| Step added | Result | Quality | Change from previous step | Change from baseline | Context | Time |
|---|---|---|---|---|---|---|
| (start) | meaning search | 73.4 | | | 3369 | 56 ms |
| Add word search to meaning search (hybrid) | meaning + word (BM25) | 77.6 | +4.2 [-0.1, +8.3] | +4.2 [-0.0, +8.2] | 3428 | 359 ms |
| Reranker | meaning + word (BM25) + rerank | 88.4 | +10.9 [+6.8, +15.1] | +15.0 [+10.1, +20.1] | 3456 | 778 ms |
| De-duplication | meaning + word (BM25) + rerank + de-duplicate | 88.5 | +0.0 [+0.0, +0.0] | +15.0 [+10.0, +20.1] | 3459 | 779 ms |
| MMR (variety) | meaning + word (BM25) + rerank + de-duplicate + MMR | 88.5 | +0.0 [+0.0, +0.0] | +15.0 [+10.3, +20.3] | 3457 | 780 ms |
| Sentence compression | meaning + word (BM25) + rerank + de-duplicate + MMR + compress | 88.5 | +0.0 [+0.0, +0.0] | +15.0 [+10.2, +19.9] | 3457 | 781 ms |

## Taking one step away from the full pipeline

| Removed | Quality without it | Loss (points) | Verdict |
|---|---|---|---|
| Add word search to meaning search (hybrid) | 86.4 | +2.1 [-0.4, +4.9] | neutral |
| Reranker | 77.7 | +10.7 [+6.7, +14.8] | helps |
| De-duplication | 88.4 | +0.0 [+0.0, +0.0] | neutral |
| MMR (variety) | 88.5 | +0.0 [+0.0, +0.0] | neutral |
| Sentence compression | 88.5 | +0.0 [+0.0, +0.0] | neutral |
| BM25 instead of ts_rank_cd | 86.7 | +1.8 [+0.1, +3.9] | helps |

## The ten best combinations

| # | Combination | Quality | Recall | MRR | nDCG | Context | Time | Repeats |
|---|---|---|---|---|---|---|---|---|
| 1 | meaning + word (BM25) + rerank + de-duplicate + MMR | 88.5 | 93.8 | 85.1 | 86.5 | 3457 | 780 ms | 2.5 |
| 2 | meaning + word (BM25) + rerank + de-duplicate + MMR + compress | 88.5 | 93.8 | 85.1 | 86.5 | 3457 | 781 ms | 2.5 |
| 3 | meaning + word (BM25) + rerank + de-duplicate | 88.5 | 93.8 | 85.1 | 86.5 | 3459 | 779 ms | 2.8 |
| 4 | meaning + word (BM25) + rerank + de-duplicate + compress | 88.5 | 93.8 | 85.1 | 86.5 | 3459 | 779 ms | 2.8 |
| 5 | meaning + word (BM25) + rerank + MMR + compress | 88.4 | 93.8 | 85.1 | 86.5 | 3455 | 780 ms | 2.7 |
| 6 | meaning + word (BM25) + rerank + MMR | 88.4 | 93.8 | 85.1 | 86.5 | 3455 | 780 ms | 2.7 |
| 7 | meaning + word (BM25) + rerank | 88.4 | 93.8 | 85.1 | 86.5 | 3456 | 778 ms | 3.0 |
| 8 | meaning + word (BM25) + rerank + compress | 88.4 | 93.8 | 85.1 | 86.5 | 3456 | 778 ms | 3.0 |
| 9 | meaning + word (ts_rank_cd) + rerank + de-duplicate | 86.7 | 91.2 | 83.9 | 84.9 | 3447 | 525 ms | 2.9 |
| 10 | meaning + word (ts_rank_cd) + rerank + de-duplicate + compress | 86.7 | 91.2 | 83.9 | 84.9 | 3447 | 525 ms | 2.9 |
| 49 | meaning search (baseline) | 73.4 | 80.0 | 69.7 | 70.6 | 3369 | 56 ms | 2.9 |

## Classic retrieval scores (K = 5 passages kept)

Recall@n is the share of the evidence found in the first n passages; Precision@K is the share of the kept passages that hold evidence (one or two evidence passages per question caps it near 1/K to 2/K, so compare combinations with each other; unlike MRR and nDCG it counts a repeated copy of the evidence again, so de-duplication can lower it without making the result worse); Hit@K is the share of questions with any evidence in the kept passages.

| # | Combination | Recall@1 | Recall@3 | Recall@5 | Precision@5 | Hit@5 | MRR |
|---|---|---|---|---|---|---|---|
| 1 | meaning + word (BM25) + rerank + de-duplicate + MMR | 70.3 | 88.8 | 93.8 | 26.6 | 95.9 | 0.85 |
| 2 | meaning + word (BM25) + rerank + de-duplicate + MMR + compress | 70.3 | 88.8 | 93.8 | 26.6 | 95.9 | 0.85 |
| 3 | meaning + word (BM25) + rerank + de-duplicate | 70.3 | 88.8 | 93.8 | 26.6 | 95.9 | 0.85 |
| 4 | meaning + word (BM25) + rerank + de-duplicate + compress | 70.3 | 88.8 | 93.8 | 26.6 | 95.9 | 0.85 |
| 5 | meaning + word (BM25) + rerank + MMR + compress | 70.3 | 88.5 | 93.8 | 26.9 | 95.9 | 0.85 |
| 6 | meaning + word (BM25) + rerank + MMR | 70.3 | 88.5 | 93.8 | 26.9 | 95.9 | 0.85 |
| 7 | meaning + word (BM25) + rerank | 70.3 | 88.5 | 93.8 | 27.2 | 95.9 | 0.85 |
| 8 | meaning + word (BM25) + rerank + compress | 70.3 | 88.5 | 93.8 | 27.2 | 95.9 | 0.85 |
| 9 | meaning + word (ts_rank_cd) + rerank + de-duplicate | 69.7 | 87.6 | 91.2 | 25.7 | 93.5 | 0.84 |
| 10 | meaning + word (ts_rank_cd) + rerank + de-duplicate + compress | 69.7 | 87.6 | 91.2 | 25.7 | 93.5 | 0.84 |
| 49 | meaning search (baseline) | 53.2 | 74.4 | 80.0 | 22.7 | 83.5 | 0.70 |

## Questions whose answer is not in the documents

The app treats a search as 'not found' when its confidence (0 to 1, from the reranker score, the best vector similarity and the share of the question's words found) is below 0.25, and as confident from 0.6. No answer is written here, so this measures the search side only: would the app have refused, and did it refuse the right questions? One unanswerable question is a large share of the total, so read the percentages as rough.

| Combination | AUC | Refused correctly | Wrongly refused | Answered confidently, no evidence | Best threshold gives |
|---|---|---|---|---|---|
| meaning search (baseline) | 0.81 | 10.0% | 0.6% | 46.7% | 77% balanced at 0.67 |
| meaning + word (BM25) + rerank + de-duplicate + MMR (best) | 0.92 | 43.3% | 1.8% | 6.7% | 86% balanced at 0.44 |
| meaning + word (BM25) + de-duplicate + MMR + compress (best without rerank) | 0.69 | 6.7% | 1.2% | 50.0% | 68% balanced at 0.52 |

| Kind of unanswerable question (best combination) | Questions | Refused |
|---|---|---|
| near miss (topic present, fact absent) | 15 | 13% |
| unanswerable (topic absent) | 15 | 73% |

## By kind of question: baseline and best

| Kind | Questions | Baseline | Best | Change |
|---|---|---|---|---|
| ambiguous (the question fits more than one passage) | 10 | 67.9 | 67.5 | -0.4 |
| distractor (look-alike passages, old vs new rules) | 16 | 79.0 | 89.2 | +10.2 |
| exact term (codes, ports, numbers) | 20 | 82.4 | 97.1 | +14.7 |
| exception (what is NOT covered, or only under a condition) | 9 | 71.0 | 100.0 | +29.0 |
| factual (question uses the document's words) | 20 | 71.3 | 89.9 | +18.6 |
| multi-fact (two passages needed) | 17 | 75.4 | 87.8 | +12.4 |
| multi-hop (answer joins two documents) | 13 | 81.6 | 85.7 | +4.1 |
| multilingual (Hindi, Gujarati, cross-language) | 17 | 80.7 | 92.4 | +11.8 |
| needle (one sentence in a long passage) | 15 | 64.7 | 98.1 | +33.3 |
| paraphrase (different words, same meaning) | 26 | 62.7 | 80.7 | +18.0 |
| version (old and new wording of the same rule) | 7 | 73.2 | 78.5 | +5.3 |

## Where each step helps (lift in points by kind of question)

| Step | ambiguous | distractor | exact | exception | factual | multi | multihop | multilingual | needle | paraphrase | version |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Add word search to meaning search (hybrid) | -6.5 | +2.1 | +1.5 | +1.9 | +1.1 | +0.9 | -0.5 | -5.9 | +9.2 | -0.5 | +0.1 |
| Word search instead of meaning search | -31.4 | -12.0 | -9.0 | -14.9 | -18.7 | -16.8 | -9.4 | -38.0 | -0.9 | -23.5 | -7.8 |
| BM25 instead of ts_rank_cd | +10.5 | +14.8 | +16.9 | +29.8 | +20.4 | +25.6 | +8.5 | +2.1 | +20.8 | +21.8 | +10.6 |
| Reranker | +8.4 | +11.9 | +13.6 | +26.1 | +21.5 | +9.4 | +6.0 | +11.8 | +20.2 | +17.5 | +8.9 |
| De-duplication | +0.0 | +0.0 | +0.0 | +0.0 | +0.0 | +0.2 | +0.0 | +0.0 | +0.0 | +0.0 | +0.0 |
| MMR (variety) | +0.0 | +0.0 | +0.0 | +0.0 | +0.0 | -0.1 | +0.2 | +0.0 | +0.0 | +0.0 | +0.0 |
| Sentence compression | +0.0 | +0.0 | +0.0 | +0.0 | +0.0 | +0.0 | +0.0 | +0.0 | +0.0 | +0.0 | +0.0 |

## Steps that work together (or against each other)

| Step | when this is on | Lift when on | Lift when off | Difference |
|---|---|---|---|---|
| Add word search to meaning search (hybrid) | Reranker | +1.1 | -0.3 | +1.4 |
| Reranker | Add word search to meaning search (hybrid) | +14.4 | +13.0 | +1.4 |
| Add word search to meaning search (hybrid) | MMR (variety) | +0.4 | +0.4 | +0.1 |
| MMR (variety) | Add word search to meaning search (hybrid) | +0.0 | -0.1 | +0.1 |
| Reranker | MMR (variety) | +14.5 | +14.6 | -0.1 |

## Every combination (80, K = 5 passages kept)

Best first. Recall, precision, hit and nDCG are percentages of the answerable questions; MRR is out of 1. Recall@5 is the share of the evidence found anywhere in the 5 passages kept. Combined is the mean of recall, MRR and nDCG: it orders this table and decides the verdicts, and the other columns are the scores to read. Characters is the passage text that would go to the model; time is the search, per question.

| # | Combination | Combined | Recall@1 | Recall@3 | Recall@5 | Recall@5 | Precision@5 | Hit@5 | MRR | nDCG | Characters | Time | Repeats |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | meaning + word (BM25) + rerank + de-duplicate + MMR | 88.5 | 70.3 | 88.8 | 93.8 | 93.8 | 26.6 | 95.9 | 0.851 | 86.5 | 3457 | 780 ms | 2.5 |
| 2 | meaning + word (BM25) + rerank + de-duplicate + MMR + compress | 88.5 | 70.3 | 88.8 | 93.8 | 93.8 | 26.6 | 95.9 | 0.851 | 86.5 | 3457 | 781 ms | 2.5 |
| 3 | meaning + word (BM25) + rerank + de-duplicate | 88.5 | 70.3 | 88.8 | 93.8 | 93.8 | 26.6 | 95.9 | 0.851 | 86.5 | 3459 | 779 ms | 2.8 |
| 4 | meaning + word (BM25) + rerank + de-duplicate + compress | 88.5 | 70.3 | 88.8 | 93.8 | 93.8 | 26.6 | 95.9 | 0.851 | 86.5 | 3459 | 779 ms | 2.8 |
| 5 | meaning + word (BM25) + rerank + MMR + compress | 88.4 | 70.3 | 88.5 | 93.8 | 93.8 | 26.9 | 95.9 | 0.851 | 86.5 | 3455 | 780 ms | 2.7 |
| 6 | meaning + word (BM25) + rerank + MMR | 88.4 | 70.3 | 88.5 | 93.8 | 93.8 | 26.9 | 95.9 | 0.851 | 86.5 | 3455 | 780 ms | 2.7 |
| 7 | meaning + word (BM25) + rerank | 88.4 | 70.3 | 88.5 | 93.8 | 93.8 | 27.2 | 95.9 | 0.851 | 86.5 | 3456 | 778 ms | 3.0 |
| 8 | meaning + word (BM25) + rerank + compress | 88.4 | 70.3 | 88.5 | 93.8 | 93.8 | 27.2 | 95.9 | 0.851 | 86.5 | 3456 | 778 ms | 3.0 |
| 9 | meaning + word (ts_rank_cd) + rerank + de-duplicate | 86.7 | 69.7 | 87.6 | 91.2 | 91.2 | 25.7 | 93.5 | 0.839 | 84.9 | 3447 | 525 ms | 2.9 |
| 10 | meaning + word (ts_rank_cd) + rerank + de-duplicate + compress | 86.7 | 69.7 | 87.6 | 91.2 | 91.2 | 25.7 | 93.5 | 0.839 | 84.9 | 3447 | 525 ms | 2.9 |
| 11 | meaning + word (ts_rank_cd) + rerank + de-duplicate + MMR | 86.7 | 69.7 | 87.6 | 91.2 | 91.2 | 25.5 | 93.5 | 0.839 | 84.9 | 3447 | 526 ms | 2.6 |
| 12 | meaning + word (ts_rank_cd) + rerank + de-duplicate + MMR + compress | 86.7 | 69.7 | 87.6 | 91.2 | 91.2 | 25.5 | 93.5 | 0.839 | 84.9 | 3447 | 526 ms | 2.6 |
| 13 | meaning + word (ts_rank_cd) + rerank + MMR | 86.7 | 69.7 | 87.4 | 91.2 | 91.2 | 26.0 | 93.5 | 0.839 | 84.8 | 3444 | 525 ms | 2.9 |
| 14 | meaning + word (ts_rank_cd) + rerank + MMR + compress | 86.7 | 69.7 | 87.4 | 91.2 | 91.2 | 26.0 | 93.5 | 0.839 | 84.8 | 3444 | 526 ms | 2.9 |
| 15 | meaning + word (ts_rank_cd) + rerank | 86.7 | 69.7 | 87.4 | 91.2 | 91.2 | 26.1 | 93.5 | 0.839 | 84.8 | 3445 | 524 ms | 3.2 |
| 16 | meaning + word (ts_rank_cd) + rerank + compress | 86.7 | 69.7 | 87.4 | 91.2 | 91.2 | 26.1 | 93.5 | 0.839 | 84.8 | 3445 | 524 ms | 3.2 |
| 17 | meaning search + rerank + de-duplicate | 86.5 | 69.1 | 86.8 | 91.8 | 91.8 | 26.0 | 92.9 | 0.831 | 84.7 | 3435 | 480 ms | 2.9 |
| 18 | meaning search + rerank + de-duplicate + compress | 86.5 | 69.1 | 86.8 | 91.8 | 91.8 | 26.0 | 92.9 | 0.831 | 84.7 | 3435 | 480 ms | 2.9 |
| 19 | meaning search + rerank | 86.5 | 69.1 | 86.5 | 91.8 | 91.8 | 26.6 | 92.9 | 0.831 | 84.7 | 3431 | 479 ms | 3.1 |
| 20 | meaning search + rerank + compress | 86.5 | 69.1 | 86.5 | 91.8 | 91.8 | 26.6 | 92.9 | 0.831 | 84.7 | 3431 | 479 ms | 3.1 |
| 21 | meaning search + rerank + de-duplicate + MMR | 86.4 | 69.1 | 86.8 | 91.5 | 91.5 | 25.9 | 92.9 | 0.831 | 84.6 | 3434 | 481 ms | 2.6 |
| 22 | meaning search + rerank + de-duplicate + MMR + compress | 86.4 | 69.1 | 86.8 | 91.5 | 91.5 | 25.9 | 92.9 | 0.831 | 84.6 | 3434 | 482 ms | 2.6 |
| 23 | meaning search + rerank + MMR + compress | 86.4 | 69.1 | 86.5 | 91.5 | 91.5 | 26.2 | 92.9 | 0.831 | 84.6 | 3432 | 480 ms | 2.8 |
| 24 | meaning search + rerank + MMR | 86.4 | 69.1 | 86.5 | 91.5 | 91.5 | 26.2 | 92.9 | 0.831 | 84.6 | 3432 | 480 ms | 2.8 |
| 25 | word search (BM25) + rerank + de-duplicate + MMR | 80.3 | 65.6 | 80.3 | 83.8 | 83.8 | 24.0 | 85.9 | 0.783 | 78.7 | 3435 | 720 ms | 2.6 |
| 26 | word search (BM25) + rerank + de-duplicate + MMR + compress | 80.3 | 65.6 | 80.3 | 83.8 | 83.8 | 24.0 | 85.9 | 0.783 | 78.7 | 3435 | 720 ms | 2.6 |
| 27 | word search (BM25) + rerank + de-duplicate | 80.3 | 65.6 | 80.3 | 83.8 | 83.8 | 24.0 | 85.9 | 0.783 | 78.7 | 3437 | 719 ms | 2.8 |
| 28 | word search (BM25) + rerank + de-duplicate + compress | 80.3 | 65.6 | 80.3 | 83.8 | 83.8 | 24.0 | 85.9 | 0.783 | 78.7 | 3437 | 719 ms | 2.8 |
| 29 | word search (BM25) + rerank + MMR + compress | 80.2 | 65.6 | 80.0 | 83.8 | 83.8 | 24.2 | 85.9 | 0.783 | 78.6 | 3434 | 719 ms | 2.8 |
| 30 | word search (BM25) + rerank + MMR | 80.2 | 65.6 | 80.0 | 83.8 | 83.8 | 24.2 | 85.9 | 0.783 | 78.6 | 3434 | 719 ms | 2.8 |
| 31 | word search (BM25) + rerank | 80.2 | 65.6 | 80.0 | 83.8 | 83.8 | 24.3 | 85.9 | 0.783 | 78.6 | 3435 | 718 ms | 2.9 |
| 32 | word search (BM25) + rerank + compress | 80.2 | 65.6 | 80.0 | 83.8 | 83.8 | 24.3 | 85.9 | 0.783 | 78.6 | 3435 | 718 ms | 2.9 |
| 33 | meaning + word (BM25) + de-duplicate + MMR + compress | 77.7 | 55.3 | 80.9 | 85.9 | 85.9 | 24.0 | 88.2 | 0.726 | 74.7 | 3427 | 361 ms | 2.5 |
| 34 | meaning + word (BM25) + de-duplicate + MMR | 77.7 | 55.3 | 80.9 | 85.9 | 85.9 | 24.0 | 88.2 | 0.726 | 74.7 | 3427 | 361 ms | 2.5 |
| 35 | meaning + word (BM25) + de-duplicate + compress | 77.7 | 55.3 | 80.9 | 85.9 | 85.9 | 23.9 | 88.2 | 0.726 | 74.7 | 3430 | 360 ms | 2.7 |
| 36 | meaning + word (BM25) + de-duplicate | 77.7 | 55.3 | 80.9 | 85.9 | 85.9 | 23.9 | 88.2 | 0.726 | 74.7 | 3430 | 360 ms | 2.7 |
| 37 | meaning + word (BM25) + MMR + compress | 77.6 | 55.3 | 80.9 | 85.6 | 85.6 | 24.1 | 88.2 | 0.726 | 74.6 | 3425 | 360 ms | 2.6 |
| 38 | meaning + word (BM25) + MMR | 77.6 | 55.3 | 80.9 | 85.6 | 85.6 | 24.1 | 88.2 | 0.726 | 74.6 | 3425 | 360 ms | 2.6 |
| 39 | meaning + word (BM25) | 77.6 | 55.3 | 80.9 | 85.6 | 85.6 | 24.1 | 88.2 | 0.726 | 74.6 | 3428 | 359 ms | 2.7 |
| 40 | meaning + word (BM25) + compress | 77.6 | 55.3 | 80.9 | 85.6 | 85.6 | 24.1 | 88.2 | 0.726 | 74.6 | 3428 | 359 ms | 2.7 |
| 41 | word search (BM25) + de-duplicate + MMR + compress | 73.8 | 55.6 | 76.2 | 79.1 | 79.1 | 22.2 | 81.2 | 0.706 | 71.8 | 3400 | 304 ms | 2.6 |
| 42 | word search (BM25) + de-duplicate + MMR | 73.8 | 55.6 | 76.2 | 79.1 | 79.1 | 22.2 | 81.2 | 0.706 | 71.8 | 3400 | 304 ms | 2.6 |
| 43 | word search (BM25) + de-duplicate + compress | 73.8 | 55.6 | 76.2 | 79.1 | 79.1 | 22.2 | 81.2 | 0.706 | 71.8 | 3401 | 303 ms | 2.7 |
| 44 | word search (BM25) + de-duplicate | 73.8 | 55.6 | 76.2 | 79.1 | 79.1 | 22.2 | 81.2 | 0.706 | 71.8 | 3401 | 303 ms | 2.7 |
| 45 | word search (BM25) | 73.8 | 55.6 | 75.9 | 79.1 | 79.1 | 22.6 | 81.2 | 0.706 | 71.8 | 3400 | 302 ms | 2.9 |
| 46 | word search (BM25) + compress | 73.8 | 55.6 | 75.9 | 79.1 | 79.1 | 22.6 | 81.2 | 0.706 | 71.8 | 3400 | 302 ms | 2.9 |
| 47 | word search (BM25) + MMR + compress | 73.8 | 55.6 | 75.9 | 79.1 | 79.1 | 22.6 | 81.2 | 0.706 | 71.8 | 3400 | 303 ms | 2.7 |
| 48 | word search (BM25) + MMR | 73.8 | 55.6 | 75.9 | 79.1 | 79.1 | 22.6 | 81.2 | 0.706 | 71.8 | 3400 | 303 ms | 2.7 |
| 49 | meaning search (baseline) | 73.4 | 53.2 | 74.4 | 80.0 | 80.0 | 22.7 | 83.5 | 0.697 | 70.6 | 3369 | 56 ms | 2.9 |
| 50 | meaning search + compress | 73.4 | 53.2 | 74.4 | 80.0 | 80.0 | 22.7 | 83.5 | 0.697 | 70.6 | 3369 | 56 ms | 2.9 |
| 51 | meaning search + de-duplicate + MMR | 73.4 | 53.2 | 74.4 | 80.0 | 80.0 | 22.2 | 83.5 | 0.697 | 70.6 | 3371 | 58 ms | 2.6 |
| 52 | meaning search + de-duplicate + MMR + compress | 73.4 | 53.2 | 74.4 | 80.0 | 80.0 | 22.2 | 83.5 | 0.697 | 70.6 | 3371 | 58 ms | 2.6 |
| 53 | meaning search + de-duplicate | 73.4 | 53.2 | 74.4 | 80.0 | 80.0 | 22.2 | 83.5 | 0.697 | 70.6 | 3372 | 57 ms | 2.7 |
| 54 | meaning search + de-duplicate + compress | 73.4 | 53.2 | 74.4 | 80.0 | 80.0 | 22.2 | 83.5 | 0.697 | 70.6 | 3372 | 57 ms | 2.7 |
| 55 | meaning search + MMR | 73.4 | 53.2 | 74.4 | 80.0 | 80.0 | 22.5 | 83.5 | 0.697 | 70.6 | 3372 | 57 ms | 2.7 |
| 56 | meaning search + MMR + compress | 73.4 | 53.2 | 74.4 | 80.0 | 80.0 | 22.5 | 83.5 | 0.697 | 70.6 | 3372 | 57 ms | 2.7 |
| 57 | meaning + word (ts_rank_cd) | 68.7 | 42.4 | 71.2 | 79.4 | 79.4 | 21.1 | 82.9 | 0.618 | 64.8 | 3547 | 94 ms | 2.0 |
| 58 | meaning + word (ts_rank_cd) + compress | 68.7 | 42.4 | 71.2 | 79.4 | 79.4 | 21.1 | 82.9 | 0.618 | 64.8 | 3547 | 94 ms | 2.0 |
| 59 | meaning + word (ts_rank_cd) + de-duplicate | 68.7 | 42.4 | 71.2 | 79.4 | 79.4 | 21.1 | 82.9 | 0.618 | 64.8 | 3547 | 95 ms | 2.0 |
| 60 | meaning + word (ts_rank_cd) + de-duplicate + compress | 68.7 | 42.4 | 71.2 | 79.4 | 79.4 | 21.1 | 82.9 | 0.618 | 64.8 | 3547 | 95 ms | 2.0 |
| 61 | meaning + word (ts_rank_cd) + MMR + compress | 68.7 | 42.4 | 71.2 | 79.4 | 79.4 | 21.1 | 82.9 | 0.618 | 64.8 | 3549 | 95 ms | 1.9 |
| 62 | meaning + word (ts_rank_cd) + MMR | 68.7 | 42.4 | 71.2 | 79.4 | 79.4 | 21.1 | 82.9 | 0.618 | 64.8 | 3549 | 95 ms | 1.9 |
| 63 | meaning + word (ts_rank_cd) + de-duplicate + MMR | 68.7 | 42.4 | 71.2 | 79.4 | 79.4 | 21.1 | 82.9 | 0.618 | 64.8 | 3549 | 96 ms | 1.9 |
| 64 | meaning + word (ts_rank_cd) + de-duplicate + MMR + compress | 68.7 | 42.4 | 71.2 | 79.4 | 79.4 | 21.1 | 82.9 | 0.618 | 64.8 | 3549 | 96 ms | 1.9 |
| 65 | word search (ts_rank_cd) + rerank | 60.6 | 50.6 | 61.8 | 62.4 | 62.4 | 16.4 | 64.7 | 0.600 | 59.6 | 3564 | 440 ms | 2.2 |
| 66 | word search (ts_rank_cd) + rerank + compress | 60.6 | 50.6 | 61.8 | 62.4 | 62.4 | 16.4 | 64.7 | 0.600 | 59.6 | 3564 | 440 ms | 2.2 |
| 67 | word search (ts_rank_cd) + rerank + de-duplicate | 60.6 | 50.6 | 61.8 | 62.4 | 62.4 | 16.4 | 64.7 | 0.600 | 59.6 | 3564 | 441 ms | 2.2 |
| 68 | word search (ts_rank_cd) + rerank + de-duplicate + compress | 60.6 | 50.6 | 61.8 | 62.4 | 62.4 | 16.4 | 64.7 | 0.600 | 59.6 | 3564 | 441 ms | 2.2 |
| 69 | word search (ts_rank_cd) + rerank + MMR + compress | 60.6 | 50.6 | 61.8 | 62.4 | 62.4 | 16.4 | 64.7 | 0.600 | 59.6 | 3567 | 441 ms | 2.0 |
| 70 | word search (ts_rank_cd) + rerank + MMR | 60.6 | 50.6 | 61.8 | 62.4 | 62.4 | 16.4 | 64.7 | 0.600 | 59.6 | 3567 | 441 ms | 2.0 |
| 71 | word search (ts_rank_cd) + rerank + de-duplicate + MMR | 60.6 | 50.6 | 61.8 | 62.4 | 62.4 | 16.4 | 64.7 | 0.600 | 59.6 | 3567 | 442 ms | 2.0 |
| 72 | word search (ts_rank_cd) + rerank + de-duplicate + MMR + compress | 60.6 | 50.6 | 61.8 | 62.4 | 62.4 | 16.4 | 64.7 | 0.600 | 59.6 | 3567 | 443 ms | 2.0 |
| 73 | word search (ts_rank_cd) + MMR | 36.3 | 19.1 | 36.8 | 44.1 | 44.1 | 11.4 | 47.1 | 0.313 | 33.4 | 3573 | 39 ms | 1.4 |
| 74 | word search (ts_rank_cd) + MMR + compress | 36.3 | 19.1 | 36.8 | 44.1 | 44.1 | 11.4 | 47.1 | 0.313 | 33.4 | 3573 | 39 ms | 1.4 |
| 75 | word search (ts_rank_cd) + de-duplicate + MMR | 36.3 | 19.1 | 36.8 | 44.1 | 44.1 | 11.4 | 47.1 | 0.313 | 33.4 | 3573 | 40 ms | 1.4 |
| 76 | word search (ts_rank_cd) + de-duplicate + MMR + compress | 36.3 | 19.1 | 36.8 | 44.1 | 44.1 | 11.4 | 47.1 | 0.313 | 33.4 | 3573 | 40 ms | 1.4 |
| 77 | word search (ts_rank_cd) | 36.1 | 19.1 | 36.8 | 43.8 | 43.8 | 11.3 | 47.1 | 0.313 | 33.3 | 3570 | 38 ms | 1.5 |
| 78 | word search (ts_rank_cd) + compress | 36.1 | 19.1 | 36.8 | 43.8 | 43.8 | 11.3 | 47.1 | 0.313 | 33.3 | 3570 | 38 ms | 1.5 |
| 79 | word search (ts_rank_cd) + de-duplicate | 36.1 | 19.1 | 36.8 | 43.8 | 43.8 | 11.3 | 47.1 | 0.313 | 33.3 | 3570 | 39 ms | 1.5 |
| 80 | word search (ts_rank_cd) + de-duplicate + compress | 36.1 | 19.1 | 36.8 | 43.8 | 43.8 | 11.3 | 47.1 | 0.313 | 33.3 | 3570 | 39 ms | 1.5 |

## Method

Each question was searched once per retriever and each candidate list was reranked once; every combination was then built from those saved lists with the same functions the chat uses. Ladder order: keyword, rerank, dedupe, mmr, compress. Seed 7, 2000 bootstrap rounds.

Settings: 5 passages kept, 28 candidates per search, compression to 800 characters choosing sentences by how many of the question's words each sentence shares. Compression only drops sentences; it cannot rewrite or merge them (that would need a language model).
