"""Judge calibration (FR-9, SPEC §6): the faithfulness judge (config faithfulness_judge, MiniCheck whole answer) on the RAGBench calibration triples
(config golden_sizes.calibration) vs `adherence_score` labels. Positive class = hallucinated. Writes results/calibration_minicheck.json.
`METRIC=deepeval` scores the retired qwen judge instead (results/calibration.json). `QUICK=1` -> every 6th row."""
import hashlib
import json
import os
import pathlib
import re
import sys
import time

import yaml
from deepeval.metrics import FaithfulnessMetric
from deepeval.models import OllamaModel
from deepeval.test_case import LLMTestCase
from dotenv import load_dotenv

load_dotenv()
ROOT = pathlib.Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))  # so `from app import llm` works when run as a script
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
from evals.hallucination import wilson  # noqa: E402


def confusion(pairs, t):
    """pairs: (label_hallucinated, score). Returns metrics for 'score < t => hallucinated'."""
    tp = sum(l and s < t for l, s in pairs)
    fp = sum((not l) and s < t for l, s in pairs)
    fn = sum(l and s >= t for l, s in pairs)
    tn = sum((not l) and s >= t for l, s in pairs)
    return {"threshold": t, "tp": tp, "fp": fp, "fn": fn, "tn": tn, "n": len(pairs),
            "accuracy": round((tp + tn) / len(pairs), 4) if pairs else None, "accuracy_ci95": wilson(tp + tn, len(pairs)),
            "precision": round(tp / (tp + fp), 4) if tp + fp else None,
            "recall": round(tp / (tp + fn), 4) if tp + fn else None, "recall_ci95": wilson(tp, tp + fn),  # recall = share of hallucinated answers caught
            "false_positive_rate": round(fp / (fp + tn), 4) if fp + tn else None}


DIRECT = ("Context:\n{context}\n\nAnswer:\n{answer}\n\nList every claim in the answer that the context does not support. "
          'Reply with ONLY JSON: {{"unsupported_claims": ["..."], "verdict": "faithful" or "hallucinated"}}. '
          "Verdict is hallucinated if any claim is unsupported.")


def direct_score(judge_name, row):
    """METRIC=direct: one-shot verdict prompt instead of DeepEval's claim-by-claim Faithfulness (SPEC §6 step 4). 1.0 faithful, 0.0 hallucinated."""
    from app import llm  # same fixed temperature/seed as the app
    prompt = DIRECT.format(context="\n---\n".join(row["context"]), answer=row["reference"])
    if "/" in judge_name:  # OpenRouter id like google/gemma-4-31b-it:free; one-off cloud check, key from .env (DECISIONS)
        from openai import OpenAI
        r = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"], max_retries=6).chat.completions.create(
            model=judge_name, messages=[{"role": "user", "content": prompt}], temperature=0, seed=42, max_tokens=800,
            response_format={"type": "json_object"}, extra_body={"reasoning": {"enabled": False}})  # reasoning on = 800 tokens of thinking, empty reply
        text = r.choices[0].message.content or ""
        time.sleep(4)  # shortcut: fixed pause for the free per-minute limit (~20/min), no adaptive backoff
    else:
        text, _, _ = llm.chat([{"role": "user", "content": prompt}], judge_name)
    m = re.search(r"\{.*\}", text, re.S)
    return {"faithful": 1.0, "hallucinated": 0.0}[json.loads(m.group())["verdict"]]  # KeyError/ValueError/AttributeError -> counted as error


def minicheck_score(judge_name, row):
    """METRIC=minicheck: bespoke-minicheck answers Yes (claim supported by document) / No; its Ollama template adds the instructions."""
    from app import llm
    doc = "\n---\n".join(row["context"])
    text, _, _ = llm.chat([{"role": "user", "content": f"Document: {doc}\nClaim: {row['reference']}"}], judge_name)
    return {"yes": 1.0, "no": 0.0}[text.strip().strip(".").lower()]


def minicheck_sentences(judge_name, row):
    """MiniCheck on each sentence of the answer (its design unit is a claim) -> [(sentence, supported)]. Diagnostic only (DECISIONS 2026-12-10).
    Segments under 4 words (list numbers, 'The key points are:') are not claims and are skipped; chosen before seeing any result."""
    from app import llm
    nl = chr(10)
    doc = (nl + "---" + nl).join(row["context"])
    sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n+", row["reference"]) if len(x.split()) >= 4]
    out = []
    for x in sents:
        text, _, _ = llm.chat([{"role": "user", "content": f"Document: {doc}{nl}Claim: {x}"}], judge_name)
        out.append((x, {"yes": True, "no": False}[text.strip().strip(".").lower()]))
    return out


def minicheck_sent_score(judge_name, row):
    """METRIC=minicheck_sent: faithful only if every sentence is supported."""
    v = [ok for _, ok in minicheck_sentences(judge_name, row)]
    return float(all(v)) if v else 1.0  # no checkable claim = nothing unsupported


def main():
    rows = [json.loads(l) for l in (ROOT / "golden" / "calibration.jsonl").read_text(encoding="utf-8").splitlines()]
    if os.getenv("QUICK") == "1":
        rows = rows[::6]
    metric = os.getenv("METRIC", "minicheck")  # "minicheck" (the faithfulness metric), "minicheck_sent", "direct", or "deepeval" (retired qwen judge)
    if metric == "deepeval":
        metric = ""
    judge_name = CFG["faithfulness_judge"] if metric.startswith("minicheck") else os.getenv("OLLAMA_JUDGE_MODEL", "qwen2.5:3b")
    judge = OllamaModel(model=judge_name, temperature=0)
    t = CFG["pass_threshold"]
    scored, errors = [], []
    for r in rows:
        tc = LLMTestCase(input=r["input"], actual_output=r["reference"], retrieval_context=r["context"])
        try:
            if metric:
                score = {"direct": direct_score, "minicheck": minicheck_score, "minicheck_sent": minicheck_sent_score}[metric](judge_name, r)
            else:
                m = FaithfulnessMetric(threshold=t, model=judge, include_reason=False, async_mode=True)
                m.measure(tc)
                score = m.score
            scored.append({"id": r["id"], "label_hallucinated": not r["expected"]["adherent"], "score": score})
        except Exception as e:  # 3B judge JSON failures (R1): counted, excluded from the matrix
            errors.append({"id": r["id"], "error": repr(e)[:200]})
        print(f"{len(scored) + len(errors)}/{len(rows)}", end="\r", flush=True)
    pairs = [(x["label_hallucinated"], x["score"]) for x in scored]
    out = {"judge_model": judge_name, "metric": metric or "deepeval_faithfulness", "n_cases": len(rows), "n_errors": len(errors), "quick": os.getenv("QUICK") == "1",
           "golden_manifest_sha256": hashlib.sha256((ROOT / "golden" / "manifest.json").read_bytes()).hexdigest(),
           "at_threshold": confusion(pairs, t),
           # SPEC §6 step 4 asks for threshold evidence; reported only, config.yaml untouched
           "threshold_sweep": [confusion(pairs, x) for x in (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)],
           "errors": errors, "scores": scored}
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / (os.getenv("OUT") or (f"calibration_{metric}.json" if metric else "calibration.json"))).write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
    c = out["at_threshold"]
    print(f"\njudge {judge_name} @ {t}: acc {c['accuracy']} prec {c['precision']} rec {c['recall']} n={c['n']} errors={len(errors)}")
    print(f"confusion (positive = hallucinated): TP {c['tp']} FP {c['fp']} / FN {c['fn']} TN {c['tn']}")


def test_confusion():  # self-check: python -m pytest evals/calibrate_judge.py
    c = confusion([(True, 0.2), (True, 0.8), (False, 0.9), (False, 0.1)], 0.5)
    assert confusion([], 0.5)["accuracy"] is None
    assert (c["tp"], c["fn"], c["tn"], c["fp"], c["accuracy"]) == (1, 1, 1, 1, 0.5)


if __name__ == "__main__":
    main()
