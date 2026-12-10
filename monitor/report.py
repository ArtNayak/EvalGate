"""Report (FR-16): reports/<run_id>.md plus one trend chart. Usage: python -m monitor.report [run_id]  (default: latest run)"""
import json
import pathlib
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from evals.hallucination import T, rate, wilson  # noqa: E402
from monitor import drift, gate  # noqa: E402

ROOT = drift.ROOT
LOGS = str(ROOT / "logs" / "requests-*.jsonl")
TREND = [f"qa_answerable/{m}" for m in gate.JUDGE_METRICS]


def trend_chart(run_id: str, path: pathlib.Path) -> None:
    runs = [json.loads((d / "summary.json").read_text(encoding="utf-8")) for d in sorted(drift.RESULTS.glob("2*"))
            if (d / "summary.json").exists() and not drift.load(d.name)[1].get("quick", True)]  # full runs only: quick runs have n=10 per category
    runs = [s for s in runs if all(m in s["metrics"] for m in TREND)]
    fig, ax = plt.subplots(figsize=(8, 4))
    for m in TREND:
        ax.plot(range(len(runs)), [s["metrics"][m]["pass_rate"] for s in runs], marker="o", label=m.split("/")[1])
    ax.set(xticks=range(len(runs)), xticklabels=[f"{s['run_id'][4:8]} {s['run_id'][9:13]}" for s in runs], ylim=(0, 1), ylabel="pass rate",
           title="qa_answerable judge pass rates per run (3B judge, see judge accuracy)")
    ax.tick_params(axis="x", rotation=45)
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=100)
    plt.close(fig)


def fmt_ci(ci) -> str:
    return f"{ci[0]:.0%}-{ci[1]:.0%}" if ci else "n/a"


def judge_line(cal: dict, h: dict, meta: dict) -> str:
    """Accuracy, hallucination recall (share of real hallucinations the judge catches) and 95% intervals, plus whether the rate is
    an under- or over-estimate. Bias at the observed rate r: r*(recall-1) + (1-r)*false_positive_rate (missed hallucinations lower it, false alarms raise it)."""
    c = cal["at_threshold"]
    pos, neg = c["tp"] + c["fn"], c["fp"] + c["tn"]
    recall, fpr = c["tp"] / pos, c["fp"] / neg
    text = (f"Judge `{cal['judge_model']}` on {c['n']} calibration cases ({pos} hallucinated, {neg} faithful): accuracy {c['accuracy']:.1%} "
            f"(95% interval {fmt_ci(wilson(c['tp'] + c['tn'], c['n']))}), hallucination recall {recall:.1%} (95% interval {fmt_ci(wilson(c['tp'], pos))}), "
            f"false-alarm rate {fpr:.1%}, precision {c['precision']}; confusion TP {c['tp']} FP {c['fp']} FN {c['fn']} TN {c['tn']}.")
    if cal["judge_model"] != meta.get("faithfulness_judge"):
        return text + " **Calibrated for a different judge than this run used, so no direction can be stated for the rate.**"
    if not h["n"]:
        return text
    r = h["hallucinated"] / h["n"]
    bias = r * (recall - 1) + (1 - r) * fpr
    verdict = "an **under-estimate**" if bias < 0 else "an **over-estimate**" if bias > 0 else "unbiased"
    adj = f" Adjusted for recall and false-alarm rate the rate would be about {min(1, max(0, (r - fpr) / (recall - fpr))):.0%} (indicative only, wide uncertainty)." if recall > fpr else ""
    note = adj + ("" if recall > fpr else " The judge flags faithful answers at least as often as hallucinated ones, so the rate carries no information.")
    return text + f" At this judge's recall and false-alarm rate the flagged rate is {verdict} (expected bias {bias * 100:+.1f} pts).{note}"


def build(run_id: str) -> str:
    run, meta = drift.load_avg(run_id)
    base, brun = drift.load(json.loads((drift.RESULTS / "baseline.json").read_text(encoding="utf-8"))["run_id"])
    rows = [json.loads(l) for r in run_id.split(",") for l in (drift.RESULTS / r / "results.jsonl").read_text(encoding="utf-8").splitlines()]  # repeats pooled
    sql = gate.run_sql(LOGS)
    cal = json.loads((drift.RESULTS / gate.CFG["faithfulness_calibration"]).read_text(encoding="utf-8"))
    c = cal["at_threshold"]
    acc = gate.judge_accuracy(meta, drift.RESULTS)
    fails, warns = gate.check(base, run, sql, faith_hard=acc is not None and acc >= gate.CFG["gate"]["judge_promote_accuracy"])
    h = rate(rows)
    safety = drift.RESULTS / "safety_table.md"
    out = [f"# EvalGate report {run_id}", "",
           f"App `{meta.get('app_model')}`, faithfulness judge `{meta.get('faithfulness_judge') or 'n/a (qwen judge)'}` (whole answer), relevancy and correctness judge `{meta.get('judge_model')}` (uncalibrated), prompt {meta.get('prompt_version')}, top_k {meta.get('top_k', 'n/a')}, "
           f"{'quick' if meta.get('quick') else 'full'} run, temperature {meta.get('temperature')}, golden manifest `{str(meta.get('golden_manifest_sha256'))[:12]}`.", "",
           "## Metrics per category", "",
           "Judge metrics are warn-only until judge accuracy is at least "
           f"{gate.CFG['gate']['judge_promote_accuracy']:.0%}. Accuracy comes from the calibration set (faithfulness only). Answer relevancy and correctness are uncalibrated and warn-only permanently: RAGBench has no labels for them.", "",
           "| category / metric | n | errors | mean | pass rate | judge accuracy (calibration n) |", "| --- | --- | --- | --- | --- | --- |"]
    for k, v in run["metrics"].items():
        name = k.split("/")[1]
        ja = ("" if name not in gate.JUDGE_METRICS else
              f"{acc:.1%} (n={c["n"]})" if name == "faithfulness" and acc is not None else
              "not calibrated for this judge" if name == "faithfulness" else "not calibrated")
        out.append(f"| {k} | {v['n']} | {v['errors']} | {v['mean']} | {v['pass_rate']:.2f} | {ja} |")
    out += ["", "## Hallucination rate (read it through the judge accuracy)", "",
            (f"Flagged rate {h['hallucinated']}/{h['n']} = {h['hallucinated'] / h['n']:.1%} (95% interval {fmt_ci(wilson(h['hallucinated'], h['n']))})" if h["n"] else "Flagged rate: n=0")
            + f" of answers marked unsupported by `{meta.get('faithfulness_judge')}` ({h['n_refused_excluded']} refusals excluded).",
            judge_line(cal, h, meta),
            "", "## Latency, tokens, cost", "",
            f"warm p50 {run.get('warm_p50')} ms (gated), p50 {run['latency_ms']['p50']} ms, p95 {run['latency_ms']['p95']} ms (information only), {run['n_requests']} requests, tokens in/out {run['tokens_in']}/{run['tokens_out']}, "
            f"notional cost ${run['cost_usd_notional']}.", "", "## Drift vs baseline", "", drift.render(base, run, brun, meta), "",
            "## Gate", "", ("PASS" if not fails else "FAIL") + chr(10) * 2 + chr(10).join([f"- FAIL {f}" for f in fails] + [f"- warn {w}" for w in warns]), "",
            "## SQL log checks", "", "| check | violations |", "| --- | --- |"]
    out += [f"| {n} | {len(v)} |" for n, v in sql.items()]
    if safety.exists():
        out += ["", "## Safety (hardening off vs on)", "", safety.read_text(encoding="utf-8")]
    chart = ROOT / "reports" / f"{run_id.replace(',', '+')}_trend.png"
    chart.parent.mkdir(exist_ok=True)
    trend_chart(run_id, chart)
    out += ["", "## Trade-offs vs baseline (gains and losses are not netted)", "", drift.tradeoffs(base, run), "", "## Trend", "", f"![trend]({chart.name})", "",
            "Full runs only. The first two used sequential judging, later ones parallel judging, which shifts scores (DECISIONS 2026-11-05); n=30, so differences of a few points are noise."]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    rid = sys.argv[1] if len(sys.argv) > 1 else drift.latest()
    p = ROOT / "reports" / f"{rid.replace(',', '+')}.md"
    p.parent.mkdir(exist_ok=True)
    p.write_text(build(rid), encoding="utf-8", newline="\n")
    print(p)
