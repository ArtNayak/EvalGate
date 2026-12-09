"""Gate (FR-14) and SQL log checks (FR-5/13). Usage:
  python -m monitor.gate [run_id[,run_id..]]   latest run (or the average of comma-separated repeats) vs results/baseline.json; exit 0 pass, 1 regression, 2 cannot gate
  python -m monitor.gate sql        run sql/checks/*.sql over logs/*.jsonl; exit 0 all clean, 1 violations, 2 cannot run"""
import argparse
import json
import pathlib
import sys

import duckdb
import yaml

from monitor import drift

ROOT = pathlib.Path(__file__).parents[1]
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
JUDGE_METRICS = ("answer_relevancy", "faithfulness", "correctness")  # SPEC §6: refusal/safety rates are reported, not gated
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


def check(base: dict, run: dict, pii_leaks: int, cfg: dict = CFG["gate"]) -> list[str]:
    """Reasons to fail; empty list = pass."""
    fails = []
    for r in drift.compare(base, run):
        if r["metric"].split("/")[1] in JUDGE_METRICS and r["delta_pts"] < -cfg["max_drop_pct_points"]:
            fails.append(f"{r['metric']} pass rate {r['base_rate']:.2f} -> {r['run_rate']:.2f} ({r['delta_pts']:+.1f} pts, limit -{cfg['max_drop_pct_points']})")
    rise = drift.p95_rise_pct(base, run)
    if rise > cfg["max_p95_latency_rise_pct"]:
        fails.append(f"p95 latency {base['latency_ms']['p95']} -> {run['latency_ms']['p95']} ms ({rise:+.1f}%, limit +{cfg['max_p95_latency_rise_pct']}%)")
    if pii_leaks:
        fails.append(f"{pii_leaks} PII leak(s) in logs (hard rule)")
    return fails


def main(argv: list[str], results: pathlib.Path = drift.RESULTS, logs: str = str(ROOT / "logs" / "requests-*.jsonl")) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run", nargs="?", help="run id, or 'sql'; default: latest run")
    args = ap.parse_args(argv)
    try:
        if args.run == "sql":
            found = run_sql(logs)
            bad = {n: v for n, v in found.items() if v}
            for n, rows in bad.items():
                print(f"FAIL {n}: {len(rows)} violation(s), e.g. {rows[0]}")
            print(f"FAIL: {len(bad)} of {len(found)} checks failed" if bad else f"OK: all {len(found)} SQL checks clean")
            return 1 if bad else 0
        base = json.loads((results / "baseline.json").read_text(encoding="utf-8"))
        run, run_json = drift.load_avg(args.run or drift.latest(), results)
        brun = drift.load(base["run_id"], results)[1]
        leaks = len(run_sql(logs, only="01_no_pii_in_logs")["01_no_pii_in_logs"])
    except (OSError, IndexError, duckdb.Error) as e:  # fail closed: a gate that cannot read its inputs must not pass
        print(f"cannot gate: {e}")
        return 2
    if not drift.compare(base, run):
        print(f"cannot gate: run {run['run_id']} shares no metrics with the baseline")
        return 2
    if run_json.get("quick") != brun.get("quick"):
        print(f"warning: quick={run_json.get('quick')} run vs quick={brun.get('quick')} baseline; case counts differ, rates are noisier")
    fails = check(base, run, leaks)
    print(f"gate {run['run_id']} vs baseline {base['run_id']}: {'FAIL' if fails else 'PASS'}")
    for f in fails:
        print(" -", f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
