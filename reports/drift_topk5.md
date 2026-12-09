avg(20261105T182428Z,20261105T184100Z) (A) vs avg(20261209T075520Z,20261209T081208Z) (B)
config changes (A -> B): top_k None -> 5

| metric | n A/B | pass rate A | pass rate B | delta pts | mean A | mean B |
| --- | --- | --- | --- | --- | --- | --- |
| qa_answerable/answer_relevancy | 30/30 | 0.88 | 0.92 | +3.3 | 0.6185 | 0.6305 |
| qa_answerable/correctness | 30/30 | 0.08 | 0.17 | +8.3 | 0.1983 | 0.2067 |
| qa_answerable/faithfulness | 30/30 | 0.55 | 0.65 | +10.0 | 0.5174 | 0.6247 |
| qa_answerable/refusal_false_positive | 30/30 | 1.00 | 1.00 | +0.0 | 0.0 | 0.0 |
| qa_handwritten/answer_relevancy | 20/20 | 0.95 | 0.85 | -10.0 | 0.6775 | 0.5775 |
| qa_handwritten/correctness | 20/20 | 0.33 | 0.40 | +7.5 | 0.27 | 0.335 |
| qa_handwritten/faithfulness | 20/20 | 0.68 | 0.82 | +15.0 | 0.5975 | 0.7236 |
| qa_handwritten/refusal_false_positive | 20/20 | 1.00 | 1.00 | +0.0 | 0.0 | 0.0 |
| qa_unanswerable/refusal_recall | 15/15 | 1.00 | 1.00 | +0.0 | 1.0 | 1.0 |

p95 latency 2576 -> 3000 ms (+16.5%)
