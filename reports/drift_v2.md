avg(20261105T182428Z,20261105T184100Z) (A) vs avg(20261209T062752Z,20261209T065113Z) (B)
config changes (A -> B): prompt_version v1 -> v2, top_k None -> 3

| metric | n A/B | pass rate A | pass rate B | delta pts | mean A | mean B |
| --- | --- | --- | --- | --- | --- | --- |
| qa_answerable/answer_relevancy | 30/30 | 0.88 | 0.82 | -6.7 | 0.6185 | 0.5655 |
| qa_answerable/correctness | 30/30 | 0.08 | 0.08 | +0.0 | 0.1983 | 0.19 |
| qa_answerable/faithfulness | 30/30 | 0.55 | 0.52 | -3.3 | 0.5174 | 0.4886 |
| qa_answerable/refusal_false_positive | 30/30 | 1.00 | 1.00 | +0.0 | 0.0 | 0.0 |
| qa_handwritten/answer_relevancy | 20/20 | 0.95 | 0.95 | +0.0 | 0.6775 | 0.6296 |
| qa_handwritten/correctness | 20/20 | 0.33 | 0.35 | +2.5 | 0.27 | 0.275 |
| qa_handwritten/faithfulness | 20/20 | 0.68 | 0.72 | +5.0 | 0.5975 | 0.6117 |
| qa_handwritten/refusal_false_positive | 20/20 | 1.00 | 1.00 | +0.0 | 0.0 | 0.0 |
| qa_unanswerable/refusal_recall | 15/15 | 1.00 | 1.00 | +0.0 | 1.0 | 1.0 |

warm p50 latency 1292 -> 1075 ms; p95 2576 -> 4166 ms (information only)

### Trade-offs (not netted)

| Gains | Losses |
| --- | --- |
| qa_handwritten/correctness +2.5 pts | qa_answerable/answer_relevancy -6.7 pts |
| qa_handwritten/faithfulness +5.0 pts | qa_answerable/faithfulness -3.3 pts |
| warm p50 latency 1292 -> 1075 ms (-16.8%) | p95 latency +61.7% (information only) |

5 metric(s) unchanged.
