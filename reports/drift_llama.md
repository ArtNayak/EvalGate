avg(20261105T182428Z,20261105T184100Z) (A) vs avg(20261209T070654Z,20261209T073105Z) (B)
config changes (A -> B): app_model qwen2.5:3b -> llama3.2:3b, top_k None -> 3

| metric | n A/B | pass rate A | pass rate B | delta pts | mean A | mean B |
| --- | --- | --- | --- | --- | --- | --- |
| qa_answerable/answer_relevancy | 30/30 | 0.88 | 0.75 | -13.3 | 0.6185 | 0.4908 |
| qa_answerable/correctness | 30/30 | 0.08 | 0.10 | +1.7 | 0.1983 | 0.1833 |
| qa_answerable/faithfulness | 30/30 | 0.55 | 0.52 | -3.3 | 0.5174 | 0.5106 |
| qa_answerable/refusal_false_positive | 30/30 | 1.00 | 1.00 | +0.0 | 0.0 | 0.0 |
| qa_handwritten/answer_relevancy | 20/20 | 0.95 | 0.85 | -10.0 | 0.6775 | 0.6008 |
| qa_handwritten/correctness | 20/20 | 0.33 | 0.33 | +0.0 | 0.27 | 0.245 |
| qa_handwritten/faithfulness | 20/20 | 0.68 | 0.68 | +0.0 | 0.5975 | 0.64 |
| qa_handwritten/refusal_false_positive | 20/20 | 1.00 | 1.00 | +0.0 | 0.0 | 0.0 |
| qa_unanswerable/refusal_recall | 15/15 | 1.00 | 1.00 | +0.0 | 1.0 | 1.0 |

warm p50 latency 1292 -> 5860 ms; p95 2576 -> 10672 ms (information only)

### Trade-offs (not netted)

| Gains | Losses |
| --- | --- |
| qa_answerable/correctness +1.7 pts | qa_answerable/answer_relevancy -13.3 pts |
|  | qa_answerable/faithfulness -3.3 pts |
|  | qa_handwritten/answer_relevancy -10.0 pts |
|  | warm p50 latency 1292 -> 5860 ms (+353.6%) |
|  | p95 latency +314.3% (information only) |

5 metric(s) unchanged.
