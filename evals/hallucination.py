"""Hallucination rate (FR-9): share of answerable answers with Faithfulness < threshold, always printed
with judge accuracy (results/calibration.json) and n. Usage: python evals/hallucination.py [run_id]  (default: latest full run)
Or: python evals/hallucination.py --minicheck  (needs the app running)"""
import json
import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).parents[1]
T = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["pass_threshold"]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95% Wilson score interval for a proportion k/n."""
    if not n:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)


def rate(rows, t=T):
    """rows: results.jsonl dicts. Refused answers are not answers, so they are excluded (DECISIONS); judge errors too."""
    refused = {r["case_id"] for r in rows if r["metric"] == "refusal_false_positive" and r["score"] == 1.0}
    f = [r for r in rows if r["metric"] == "faithfulness" and r["category"] == "qa_answerable"
         and r["case_id"] not in refused and r["score"] is not None]
    return {"hallucinated": sum(r["score"] < t for r in f), "n": len(f), "n_refused_excluded": len(refused & {r["case_id"] for r in rows if r["category"] == "qa_answerable"})}


def main():
    run = sys.argv[1] if len(sys.argv) > 1 else sorted(
        d.name for d in (ROOT / "results").glob("2*") if not json.loads((d / "run.json").read_text())["quick"])[-1]
    rows = [json.loads(l) for l in (ROOT / "results" / run / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    h = rate(rows)
    full = json.loads((ROOT / "results" / "calibration.json").read_text())  # run calibrate_judge.py first
    assert not full["quick"], "re-run calibration without QUICK"
    judge = json.loads((ROOT / "results" / run / "run.json").read_text())["judge_model"]
    assert full["judge_model"] == judge, f"run judged by {judge}, calibration is for {full['judge_model']}"
    cal = full["at_threshold"]
    print(f"run {run}: " + (f"hallucination rate {h['hallucinated']}/{h['n']} = {h['hallucinated'] / h['n']:.1%} "
          if h["n"] else "n=0, no rate ") + f"(n={h['n']}, {h['n_refused_excluded']} refusals excluded)")
    print(f"judge ({full['judge_model']}) accuracy " + (f"{cal['accuracy']:.1%} " if cal["accuracy"] is not None else "n/a ")
          + f"(precision {cal['precision']}, recall {cal['recall']}, n={cal['n']}) - read the rate through this")


def minicheck_main():
    """--minicheck: ask the running app (make serve) for each qa_answerable answer, judge with bespoke-minicheck (calibrated in
    results/calibration_minicheck.json). Two passes (all answers, then all verdicts) so Ollama does not swap models per case."""
    import httpx
    from calibrate_judge import minicheck_score  # same dir when run as a script
    cal = json.loads((ROOT / "results" / "calibration_minicheck.json").read_text())
    assert not cal["quick"] and cal["metric"] == "minicheck", "need the full minicheck calibration"
    url = os.getenv("APP_URL") or yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["app_url"]  # APP_URL: port 8000 may be taken
    passages = {p["id"]: p["text"] for p in map(json.loads, (ROOT / "data" / "corpus.jsonl").read_text(encoding="utf-8").splitlines())}
    cases = [json.loads(l) for l in (ROOT / "golden" / "qa_answerable.jsonl").read_text(encoding="utf-8").splitlines()]
    answers, refused = [], 0
    for c in cases:
        r = httpx.post(f"{url}/chat", json={"session_id": f"mc-{c['id']}", "message": c["input"]}, timeout=600)
        r.raise_for_status()
        r = r.json()
        refused += r["refused"]
        if not r["refused"]:
            answers.append({"context": [passages[i] for i in r["sources"]], "reference": r["answer"]})
    scores, errors = [], 0
    for a in answers:
        try:
            scores.append(minicheck_score(cal["judge_model"], a))
        except Exception:  # unparseable verdict: counted, not hidden
            errors += 1
    n = len(scores)
    print(f"minicheck: hallucination rate " + (f"{scores.count(0.0)}/{n} = {scores.count(0.0) / n:.1%}" if n else "n=0, no rate")
          + f" (n={n}, {refused} refusals and {errors} judge errors excluded)")
    c = cal["at_threshold"]
    print(f"judge ({cal['judge_model']}) accuracy {c['accuracy']:.1%} (precision {c['precision']:.2f}, recall {c['recall']:.2f}, n={c['n']}) "
          "- recall is low, so the true rate is probably higher")


def test_rate():  # self-check: python -m pytest evals/hallucination.py
    mk = lambda cid, m, s, cat="qa_answerable": {"case_id": cid, "metric": m, "score": s, "category": cat}
    rows = [mk("a", "faithfulness", 0.2), mk("b", "faithfulness", 0.9), mk("c", "faithfulness", 0.0),
            mk("c", "refusal_false_positive", 1.0), mk("d", "faithfulness", None)]
    assert rate(rows, 0.5) == {"hallucinated": 1, "n": 2, "n_refused_excluded": 1}


if __name__ == "__main__":
    minicheck_main() if "--minicheck" in sys.argv else main()
