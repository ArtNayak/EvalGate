"""Hallucination rate (FR-9): share of answerable answers the faithfulness judge (MiniCheck, whole answer) flags as unsupported, always printed
with judge accuracy (results/<config faithfulness_calibration>) and n. Usage: python evals/hallucination.py [run_id]  (default: latest full run)
Or: --rescore RUN (re-judge a stored run from logs/), --sentences RUN (which sentences of the flagged answers are unsupported; diagnostic only)"""
import json
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).parents[1]
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
T = CFG["pass_threshold"]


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
    full = json.loads((ROOT / "results" / CFG["faithfulness_calibration"]).read_text())  # run calibrate_judge.py first
    assert not full["quick"], "re-run calibration without QUICK"
    judge = json.loads((ROOT / "results" / run / "run.json").read_text()).get("faithfulness_judge")
    assert full["judge_model"] == judge, f"run judged by {judge}, calibration is for {full['judge_model']}"
    c = full["at_threshold"]
    print(f"run {run}: " + (f"flagged rate {h['hallucinated']}/{h['n']} = {h['hallucinated'] / h['n']:.1%} "
          if h["n"] else "n=0, no rate ") + f"(n={h['n']}, {h['n_refused_excluded']} refusals excluded)")
    print(f"judge ({full['judge_model']}) accuracy {c['accuracy']:.1%} {wilson(c['tp'] + c['tn'], c['n'])}, recall {c['recall']:.1%} {wilson(c['tp'], c['tp'] + c['fn'])}, "
          f"false-alarm rate {c['false_positive_rate']:.1%}, n={c['n']} - recall is low, so the true rate is probably higher (the flagged rate is an under-estimate)")


def logged(run):
    """case_id -> (logged /chat row, its passages) for a run: session ids are '<run_id>-<case_id>' (stored answers, no regeneration)."""
    corpus = {p["id"]: p["text"] for p in map(json.loads, (ROOT / "data" / "corpus.jsonl").read_text(encoding="utf-8").splitlines())}
    out = {}
    for f in sorted((ROOT / "logs").glob("requests-*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r["session_id"].startswith(run + "-"):
                out.setdefault(r["session_id"][len(run) + 1:], (r, [corpus[i] for i in r["retrieved_ids"]]))
    return out


def rescore(run):
    """--rescore RUN: replace a stored run's faithfulness rows with MiniCheck verdicts on the logged answers (nothing regenerated).
    results.jsonl / summary.json / run.json are first copied to *_qwen_judge.* (once); only faithfulness numbers change."""
    from calibrate_judge import minicheck_score
    d, judge, t = ROOT / "results" / run, CFG["faithfulness_judge"], CFG["pass_threshold"]
    for name in ("results.jsonl", "summary.json", "run.json"):
        keep = d / (pathlib.Path(name).stem + "_qwen_judge" + pathlib.Path(name).suffix)
        if not keep.exists():
            keep.write_bytes((d / name).read_bytes())
    rows = [json.loads(l) for l in (d / "results_qwen_judge.jsonl").read_text(encoding="utf-8").splitlines()]
    log = logged(run)
    for r in rows:
        if r["metric"] != "faithfulness":
            continue
        entry, ctx = log[r["case_id"]]
        r["error"] = None
        if entry["refused"]:  # a refusal is not an answer: 0 without calling the judge, as in test_quality
            r["score"], r["passed"] = 0.0, False
            continue
        try:
            r["score"] = minicheck_score(judge, {"context": ctx, "reference": entry["answer"]})
            r["passed"] = r["score"] >= t
        except Exception as e:  # unparseable verdict: counted as an error, not hidden
            r["score"], r["passed"], r["error"] = None, False, repr(e)[:200]
    (d / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8", newline="\n")
    summary = json.loads((d / "summary_qwen_judge.json").read_text(encoding="utf-8"))
    for key, m in summary["metrics"].items():
        if key.endswith("/faithfulness"):
            g = [r for r in rows if f"{r['category']}/{r['metric']}" == key]
            scored = [r["score"] for r in g if r["score"] is not None]
            m.update(n=len(g), errors=len(g) - len(scored), mean=round(sum(scored) / len(scored), 4) if scored else None,
                     pass_rate=round(sum(r["passed"] for r in g) / len(g), 4))
    (d / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")
    meta = json.loads((d / "run_qwen_judge.json").read_text(encoding="utf-8"))
    meta["faithfulness_judge"] = judge
    (d / "run.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{run}: " + ", ".join(f"{k} pass {m['pass_rate']:.3f} (n={m['n']}, errors={m['errors']})" for k, m in summary["metrics"].items() if k.endswith("/faithfulness")))


def sentences(run):
    """--sentences RUN: diagnostic only (not the rate, not the gate). For every answer the whole-answer judge flagged, list the sentences
    MiniCheck finds unsupported -> results/<run>/unsupported_sentences.json."""
    from calibrate_judge import minicheck_sentences
    d, judge, log, out = ROOT / "results" / run, CFG["faithfulness_judge"], logged(run), {}
    for line in (d / "results.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r["metric"] != "faithfulness" or r["score"] != 0.0 or log[r["case_id"]][0]["refused"]:
            continue
        entry, ctx = log[r["case_id"]]
        out[r["case_id"]] = [{"sentence": s, "supported": ok} for s, ok in minicheck_sentences(judge, {"context": ctx, "reference": entry["answer"]})]
    (d / "unsupported_sentences.json").write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    for case, ss in out.items():
        bad = [x["sentence"] for x in ss if not x["supported"]]
        print(f"{case}: {len(bad)}/{len(ss)} sentences unsupported" + "".join(f"\n    - {b[:140]}" for b in bad))
    print(f"{len(out)} flagged answers -> {d / 'unsupported_sentences.json'}")


def test_rate():  # self-check: python -m pytest evals/hallucination.py
    mk = lambda cid, m, s, cat="qa_answerable": {"case_id": cid, "metric": m, "score": s, "category": cat}
    rows = [mk("a", "faithfulness", 0.2), mk("b", "faithfulness", 0.9), mk("c", "faithfulness", 0.0),
            mk("c", "refusal_false_positive", 1.0), mk("d", "faithfulness", None)]
    assert rate(rows, 0.5) == {"hallucinated": 1, "n": 2, "n_refused_excluded": 1}


if __name__ == "__main__":
    flag = sys.argv[1] if len(sys.argv) > 2 and sys.argv[1].startswith("--") else None
    {"--rescore": rescore, "--sentences": sentences}[flag](sys.argv[2]) if flag else main()
