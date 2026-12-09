"""Drift (FR-14): which metrics moved between a run and results/baseline.json (or another run).
Usage: python -m monitor.drift [run_id[,run_id..] [other_run_id[,..]]]   (default: latest run vs baseline.json)"""
import json
import pathlib
import statistics
import sys

ROOT = pathlib.Path(__file__).parents[1]
RESULTS = ROOT / "results"
CONFIG_KEYS = ("app_model", "judge_model", "prompt_version", "top_k", "quick")


def warm_p50(run_dir: pathlib.Path) -> int:
    """Median per-request latency with the first request dropped (cold start: model load made one request 12 s in a v2 run).
    Requests = first row per case_id in results.jsonl, in execution order."""
    first: dict[str, int] = {}
    for line in (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        first.setdefault(r["case_id"], r["latency_ms"])
    return int(statistics.median(list(first.values())[1:]))


def latest() -> str:
    return sorted(d.name for d in RESULTS.glob("2*") if (d / "summary.json").exists())[-1]


def load(run_id: str, results: pathlib.Path = RESULTS) -> tuple[dict, dict]:  # for several ids (comma-separated) see load_avg
    """(summary, run.json) of a run; run.json is {} if missing (the committed baseline's run dir is gitignored)."""
    d = results / run_id
    run = json.loads((d / "run.json").read_text(encoding="utf-8")) if (d / "run.json").exists() else {}
    summary = json.loads((d / "summary.json").read_text(encoding="utf-8"))
    if (d / "results.jsonl").exists():
        summary["warm_p50"] = warm_p50(d)
    return summary, run


def average(summaries: list[dict]) -> dict:
    """Repeat-run averaging: mean pass rate / mean / p95 over runs of the same config, for the metrics every run has.
    Judge scores vary run to run even at temperature 0 (DECISIONS 2026-11-06), so gate on the average, not one run."""
    if len(summaries) == 1:
        return summaries[0]
    warm = [s["warm_p50"] for s in summaries if "warm_p50" in s]
    avg = lambda xs: sum(xs) / len(xs)
    keys = set.intersection(*(set(s["metrics"]) for s in summaries))
    metrics = {k: {"n": summaries[0]["metrics"][k]["n"], "errors": sum(s["metrics"][k]["errors"] for s in summaries),
                   "mean": round(avg([s["metrics"][k]["mean"] for s in summaries if s["metrics"][k]["mean"] is not None] or [0]), 4),
                   "pass_rate": round(avg([s["metrics"][k]["pass_rate"] for s in summaries]), 4)} for k in keys}
    p = lambda q: round(avg([s["latency_ms"][q] for s in summaries]))
    totals = {k: sum(s.get(k, 0) for s in summaries) for k in ("n_requests", "tokens_in", "tokens_out", "cost_usd_notional")}  # summed over repeats
    return {**totals, "run_id": "avg(" + ",".join(s["run_id"] for s in summaries) + ")", "metrics": dict(sorted(metrics.items())),
            "latency_ms": {"p50": p("p50"), "p95": p("p95")}, **({"warm_p50": int(statistics.median(warm))} if len(warm) == len(summaries) else {})}


def load_avg(run_ids: str, results: pathlib.Path = RESULTS) -> tuple[dict, dict]:
    """'a' or 'a,b,c' -> (averaged summary, run.json of the first run)."""
    loaded = [load(r, results) for r in run_ids.split(",")]
    return average([s for s, _ in loaded]), loaded[0][1]


def compare(base: dict, run: dict) -> list[dict]:
    """One row per metric present in both summaries. delta_pts = change in pass rate, in percentage points."""
    rows = []
    for m in sorted(base["metrics"].keys() & run["metrics"].keys()):
        b, r = base["metrics"][m], run["metrics"][m]
        rows.append({"metric": m, "base_rate": b["pass_rate"], "run_rate": r["pass_rate"],
                     "delta_pts": round((r["pass_rate"] - b["pass_rate"]) * 100, 1),
                     "base_mean": b["mean"], "run_mean": r["mean"], "n": (b["n"], r["n"])})
    return rows


def p50_rise_pct(base: dict, run: dict) -> float:
    return round((run["warm_p50"] / base["warm_p50"] - 1) * 100, 1)


def p95_rise_pct(base: dict, run: dict) -> float:  # information only
    return round((run["latency_ms"]["p95"] / base["latency_ms"]["p95"] - 1) * 100, 1)


def tradeoffs(base: dict, run: dict) -> str:
    """Gains and losses side by side, never netted: every moved metric is listed on its own side."""
    rows = compare(base, run)
    gains = [f"{r['metric']} {r['delta_pts']:+.1f} pts" for r in rows if r["delta_pts"] > 0]
    losses = [f"{r['metric']} {r['delta_pts']:+.1f} pts" for r in rows if r["delta_pts"] < 0]
    if "warm_p50" in base and "warm_p50" in run:
        d = p50_rise_pct(base, run)
        (gains if d < 0 else losses if d > 0 else []).append(f"warm p50 latency {base['warm_p50']} -> {run['warm_p50']} ms ({d:+.1f}%)")
    d95 = p95_rise_pct(base, run)
    (gains if d95 < 0 else losses if d95 > 0 else []).append(f"p95 latency {d95:+.1f}% (information only)")
    out = ["| Gains | Losses |", "| --- | --- |"]
    for i in range(max(len(gains), len(losses), 1)):
        out.append(f"| {gains[i] if i < len(gains) else ''} | {losses[i] if i < len(losses) else ''} |")
    out.append(f"\n{sum(r['delta_pts'] == 0 for r in rows)} metric(s) unchanged.")
    return "\n".join(out)


def config_diff(base_run: dict, run_run: dict) -> dict:
    return {k: (base_run.get(k), run_run.get(k)) for k in CONFIG_KEYS if base_run.get(k) != run_run.get(k)}


def render(base: dict, run: dict, base_run: dict, run_run: dict) -> str:
    out = [f"{base['run_id']} (A) vs {run['run_id']} (B)",
           "config changes (A -> B): " + (", ".join(f"{k} {a} -> {b}" for k, (a, b) in config_diff(base_run, run_run).items()) or "none recorded"),
           "", "| metric | n A/B | pass rate A | pass rate B | delta pts | mean A | mean B |", "| --- | --- | --- | --- | --- | --- | --- |"]
    out += [f"| {r['metric']} | {r['n'][0]}/{r['n'][1]} | {r['base_rate']:.2f} | {r['run_rate']:.2f} | {r['delta_pts']:+.1f} | {r['base_mean']} | {r['run_mean']} |"
            for r in compare(base, run)]
    out.append(f"\nwarm p50 latency {base.get('warm_p50')} -> {run.get('warm_p50')} ms; "
               f"p95 {base['latency_ms']['p95']} -> {run['latency_ms']['p95']} ms (information only)")
    out += ["", "### Trade-offs (not netted)", "", tradeoffs(base, run)]
    return "\n".join(out)


if __name__ == "__main__":
    a = sys.argv[1:]  # each argument: one run id or comma-separated repeats to average
    if len(a) > 1:
        (base, brun), (run, rrun) = load_avg(a[0]), load_avg(a[1])
    else:
        base = json.loads((RESULTS / "baseline.json").read_text(encoding="utf-8"))
        base, brun = load(base["run_id"])  # same content as baseline.json, plus warm_p50 from its results.jsonl
        run, rrun = load_avg(a[0] if a else latest())
    print(render(base, run, brun, rrun))
