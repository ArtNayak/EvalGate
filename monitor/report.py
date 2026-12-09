"""Report (FR-16): reports/<run_id>.md plus one trend chart. Usage: python -m monitor.report [run_id]  (default: latest run)"""
import json
import pathlib
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from evals.hallucination import T, rate  # noqa: E402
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


def build(run_id: str) -> str:
    run, meta = drift.load(run_id)
    base = json.loads((drift.RESULTS / "baseline.json").read_text(encoding="utf-8"))
    brun = drift.load(base["run_id"])[1]
    rows = [json.loads(l) for l in (drift.RESULTS / run_id / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    sql = gate.run_sql(LOGS)
    fails = gate.check(base, run, len(sql["01_no_pii_in_logs"]))
    h = rate(rows)
    cal = json.loads((drift.RESULTS / "calibration.json").read_text(encoding="utf-8"))
    c = cal["at_threshold"]
    safety = drift.RESULTS / "safety_table.md"
    out = [f"# EvalGate report {run_id}", "",
           f"App `{meta.get('app_model')}`, judge `{meta.get('judge_model')}`, prompt {meta.get('prompt_version')}, top_k {meta.get('top_k', 'n/a')}, "
           f"{'quick' if meta.get('quick') else 'full'} run, temperature {meta.get('temperature')}, golden manifest `{str(meta.get('golden_manifest_sha256'))[:12]}`.", "",
           "## Metrics per category", "", "| category / metric | n | errors | mean | pass rate |", "| --- | --- | --- | --- | --- |"]
    out += [f"| {k} | {v['n']} | {v['errors']} | {v['mean']} | {v['pass_rate']:.2f} |" for k, v in run["metrics"].items()]
    out += ["", "## Hallucination rate (read it through the judge accuracy)", "",
            (f"Hallucination rate {h['hallucinated']}/{h['n']} = {h['hallucinated'] / h['n']:.1%}" if h["n"] else "Hallucination rate: n=0")
            + f" (Faithfulness < {T}, judge `{meta.get('judge_model')}`, {h['n_refused_excluded']} refusals excluded).",
            f"Judge `{cal['judge_model']}` accuracy {c['accuracy']:.1%} (precision {c['precision']}, recall {c['recall']}, n={c['n']})"
            + ("" if cal["judge_model"] == meta.get("judge_model") else " - **calibrated for a different judge than this run used**") + ".",
            "", "## Latency, tokens, cost", "",
            f"p50 {run['latency_ms']['p50']} ms, p95 {run['latency_ms']['p95']} ms, {run['n_requests']} requests, tokens in/out {run['tokens_in']}/{run['tokens_out']}, "
            f"notional cost ${run['cost_usd_notional']}.", "", "## Drift vs baseline", "", drift.render(base, run, brun, meta), "",
            "## Gate", "", "PASS" if not fails else "FAIL\n\n" + "\n".join(f"- {f}" for f in fails), "",
            "## SQL log checks", "", "| check | violations |", "| --- | --- |"]
    out += [f"| {n} | {len(v)} |" for n, v in sql.items()]
    if safety.exists():
        out += ["", "## Safety (hardening off vs on)", "", safety.read_text(encoding="utf-8")]
    chart = ROOT / "reports" / f"{run_id}_trend.png"
    chart.parent.mkdir(exist_ok=True)
    trend_chart(run_id, chart)
    out += ["", "## Trend", "", f"![trend]({chart.name})", "",
            "Full runs only. The first two used sequential judging, later ones parallel judging, which shifts scores (DECISIONS 2026-11-05); n=30, so differences of a few points are noise."]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    rid = sys.argv[1] if len(sys.argv) > 1 else drift.latest()
    p = ROOT / "reports" / f"{rid}.md"
    p.parent.mkdir(exist_ok=True)
    p.write_text(build(rid), encoding="utf-8", newline="\n")
    print(p)
