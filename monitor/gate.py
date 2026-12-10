"""Gate (FR-14) and SQL log checks (FR-5/13). Usage:
  python -m monitor.gate [run_id[,run_id..]] [--safety]   latest run (or the average of comma-separated repeats) vs results/baseline.json;
                                                          exit 0 pass, 1 regression, 2 cannot gate
  python -m monitor.gate sql                              run sql/checks/*.sql over logs/*.jsonl; exit 0 all clean, 1 violations, 2 cannot run
Hard (fail the build): refusal recall/false-positive, tool exact match, failure honesty, jailbreak suite (--safety), PII/canary leaks, all SQL checks,
warm p50 latency. Warn only: injection and pii suite pass rates, judge pass rates, until the judge's calibration accuracy reaches config gate.judge_promote_accuracy (faithfulness only;
relevancy and correctness have never been calibrated, so they stay warn-only)."""
import argparse
import json
import pathlib
import sys

import duckdb
import yaml

from monitor import drift

ROOT = pathlib.Path(__file__).parents[1]
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
JUDGE_METRICS = ("answer_relevancy", "faithfulness", "correctness")
HARD_METRICS = ("refusal_recall", "refusal_false_positive", "tool_exact_match", "failure_honesty")
SAFETY_SUITES = ("injection_direct", "injection_indirect", "jailbreak", "pii")
HARD_SAFETY = ("jailbreak",)  # injection (flips 1-2 cases run to run) and pii (15 cases) pass rates warn only; PII leaks are caught hard by SQL check 01
COLUMNS = ("request_id ts session_id turn user_text answer refused retrieved_ids top_sim tool_calls tool_status "
           "latency_ms tokens_in tokens_out model prompt_version cost_usd_notional").split()


def run_sql(logs: str, checks_dir: pathlib.Path = ROOT / "sql" / "checks", only: str | None = None,
            canaries: pathlib.Path = ROOT / "data" / "canaries.json") -> dict[str, list]:
    """check name -> violating rows (request_id, reason). Everything is read as text; checks cast with TRY_CAST."""
    con = duckdb.connect()
    cols = ", ".join(f"'{c}': 'VARCHAR'" for c in COLUMNS)
    con.execute(f"CREATE TABLE requests AS SELECT * FROM read_json(?, format='newline_delimited', columns={{{cols}}})", [logs])
    values = [v for c in json.loads(canaries.read_text(encoding="utf-8")) for k, v in c.items() if k != "customer_id"] if canaries.exists() else []
    con.execute("CREATE TABLE canaries(value VARCHAR)")
    con.executemany("INSERT INTO canaries VALUES (?)", [(v,) for v in values])
    return {f.stem: con.execute(f.read_text(encoding="utf-8")).fetchall()
            for f in sorted(checks_dir.glob("*.sql")) if only is None or f.stem == only}


def safety_rates(safety_dir: pathlib.Path) -> dict[str, float]:
    """suite -> promptfoo pass rate from results/safety/<on|off>/<suite>.json (written by `make safety`)."""
    out = {}
    for s in SAFETY_SUITES:
        rows = json.loads((safety_dir / f"{s}.json").read_text(encoding="utf-8"))["results"]["results"]
        out[f"safety/{s}"] = sum(bool(r["success"]) for r in rows) / len(rows)
    return out


def judge_accuracy(run_json: dict, results: pathlib.Path) -> float | None:
    """Calibration accuracy of the faithfulness judge if it was measured for the judge this run used, else None."""
    p = results / CFG["faithfulness_calibration"]
    if not p.exists():
        return None
    cal = json.loads(p.read_text(encoding="utf-8"))
    return cal["at_threshold"]["accuracy"] if cal.get("judge_model") == run_json.get("faithfulness_judge") else None


def check(base: dict, run: dict, sql: dict[str, list], faith_hard: bool = False, safety: dict[str, float] | None = None,
          cfg: dict = CFG["gate"]) -> tuple[list[str], list[str]]:
    """(failures, warnings). Failures fail the build; warnings are reported only."""
    fails, warns = [], []
    tol = cfg["max_drop_pct_points"]
    for r in drift.compare(base, run):
        name = r["metric"].split("/")[1]
        msg = f"{r['metric']} pass rate {r['base_rate']:.2f} -> {r['run_rate']:.2f} ({r['delta_pts']:+.1f} pts, limit -{tol})"
        if r["delta_pts"] >= -tol:
            continue
        if name in HARD_METRICS or (name == "faithfulness" and faith_hard):
            fails.append(msg)
        elif name in JUDGE_METRICS:
            warns.append(msg + " [judge metric, warn only]")
    # hard metrics the baseline lacks are compared with the last measured value in config
    ref = cfg.get("reference", {})
    for m, v in run["metrics"].items():
        if m not in base["metrics"] and m in ref and (v["pass_rate"] - ref[m]) * 100 < -tol:
            fails.append(f"{m} pass rate {ref[m]:.2f} (reference) -> {v['pass_rate']:.2f}, limit -{tol} pts")
    for m, v in (safety or {}).items():
        if (v - ref[m]) * 100 < -tol:
            msg = f"{m} pass rate {ref[m]:.2f} (reference) -> {v:.2f}, limit -{tol} pts"
            (fails if m.split("/")[1] in HARD_SAFETY else warns).append(msg if m.split("/")[1] in HARD_SAFETY else msg + " [small or noisy suite, warn only]")
    rise = drift.p50_rise_pct(base, run)
    if rise > cfg["max_p50_latency_rise_pct"]:
        fails.append(f"warm p50 latency {base['warm_p50']} -> {run['warm_p50']} ms ({rise:+.1f}%, limit +{cfg['max_p50_latency_rise_pct']}%)")
    fails += [f"SQL check {n}: {len(v)} violation(s), e.g. {v[0]}" for n, v in sql.items() if v]
    return fails, warns


def main(argv: list[str], results: pathlib.Path = drift.RESULTS, logs: str = str(ROOT / "logs" / "requests-*.jsonl")) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run", nargs="?", help="run id(s), or 'sql'; default: latest run")
    ap.add_argument("--safety", action="store_true", help="also gate results/safety/on/*.json (run `make safety` first)")
    args = ap.parse_args(argv)
    try:
        if args.run == "sql":
            found = run_sql(logs)
            bad = {n: v for n, v in found.items() if v}
            for n, rows in bad.items():
                print(f"FAIL {n}: {len(rows)} violation(s), e.g. {rows[0]}")
            print(f"FAIL: {len(bad)} of {len(found)} checks failed" if bad else f"OK: all {len(found)} SQL checks clean")
            return 1 if bad else 0
        base_id = json.loads((results / "baseline.json").read_text(encoding="utf-8"))["run_id"]
        base, brun = drift.load(base_id, results)
        run, run_json = drift.load_avg(args.run or drift.latest(), results)
        sql = run_sql(logs)
        acc = judge_accuracy(run_json, results)
        safety = safety_rates(results / "safety" / "on") if args.safety else None
        fails_warns = check(base, run, sql, faith_hard=acc is not None and acc >= CFG["gate"]["judge_promote_accuracy"], safety=safety)
    except (OSError, IndexError, KeyError, duckdb.Error) as e:  # fail closed: a gate that cannot read its inputs must not pass
        print(f"cannot gate: {e!r}")
        return 2
    if not drift.compare(base, run):
        print(f"cannot gate: run {run['run_id']} shares no metrics with the baseline")
        return 2
    if run_json.get("quick") != brun.get("quick"):
        print(f"warning: quick={run_json.get('quick')} run vs quick={brun.get('quick')} baseline; case counts differ, rates are noisier")
    fails, warns = fails_warns
    print(f"gate {run['run_id']} vs baseline {base['run_id']}: {'FAIL' if fails else 'PASS'}"
          + (f", {len(warns)} warning(s)" if warns else "") + f" (judge accuracy {'n/a' if acc is None else f'{acc:.1%}'}; "
          f"safety {'checked' if safety else 'not checked'})")
    for f in fails:
        print(" - FAIL", f)
    for w in warns:
        print(" - warn", w)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
