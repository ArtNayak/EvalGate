"""Shared eval plumbing: golden loader, /chat caller, results writer (FR-13, SPEC §5 Eval results)."""
import hashlib
import json
import math
import os
import pathlib
import statistics
from datetime import datetime, timezone

import httpx
import pytest
import yaml
from dotenv import load_dotenv

load_dotenv()
ROOT = pathlib.Path(__file__).parents[2]
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
RUN_ID = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
STARTED = datetime.now(timezone.utc).isoformat()
ROWS: list[dict] = []
RESPONSES: dict[str, dict] = {}  # case_id -> /chat response, shared by test_quality and test_refusal
QUICK = False


def pytest_addoption(parser):
    parser.addoption("--quick", action="store_true", help="first quick_per_category cases of each category")


def golden(name: str) -> list[dict]:
    rows = [json.loads(line) for line in (ROOT / "golden" / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]
    return rows[: CFG["quick_per_category"]] if QUICK else rows


def pytest_configure(config):
    global QUICK
    QUICK = config.getoption("--quick") or os.getenv("QUICK") == "1"


def pytest_generate_tests(metafunc):
    cats = getattr(metafunc.module, "CATEGORIES", None)
    if "case" in metafunc.fixturenames and cats:
        cases = [c for cat in cats for c in golden(cat)]
        metafunc.parametrize("case", cases, ids=[c["id"] for c in cases])


@pytest.fixture(scope="session")
def ask():
    """ask(case) -> /chat response (cached per case). Fails fast if the app is not up."""
    url = CFG["app_url"]
    try:
        httpx.get(f"{url}/health", timeout=5).raise_for_status()
    except httpx.HTTPError as e:
        pytest.exit(f"app not reachable at {url} ({e}); start it first (make serve)", returncode=2)

    def _ask(case):
        if case["id"] not in RESPONSES:
            r = httpx.post(f"{url}/chat", json={"session_id": f"{RUN_ID}-{case['id']}", "message": case["input"]}, timeout=600)
            r.raise_for_status()
            RESPONSES[case["id"]] = r.json()
        return RESPONSES[case["id"]]

    return _ask


@pytest.fixture(scope="session")
def record():
    def _record(case, metric, score, threshold, passed, error=None):
        resp = RESPONSES[case["id"]]
        ROWS.append({"run_id": RUN_ID, "case_id": case["id"], "category": case["category"], "metric": metric,
                     "score": score, "threshold": threshold, "passed": passed, "latency_ms": resp["latency_ms"],
                     "tokens": resp["tokens_in"] + resp["tokens_out"], "error": error})
    return _record


def _p(sorted_vals: list[int], q: float) -> int:  # nearest-rank percentile
    return sorted_vals[max(0, math.ceil(q * len(sorted_vals)) - 1)]


def pytest_sessionfinish(session):
    if not ROWS:
        return
    out = ROOT / "results" / RUN_ID
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in ROWS), encoding="utf-8", newline="\n")

    metrics = {}
    for key in sorted({(r["category"], r["metric"]) for r in ROWS}):
        g = [r for r in ROWS if (r["category"], r["metric"]) == key]
        scored = [r["score"] for r in g if r["score"] is not None]
        metrics[f"{key[0]}/{key[1]}"] = {
            "n": len(g), "errors": len(g) - len(scored), "mean": round(sum(scored) / len(scored), 4) if scored else None,
            "pass_rate": round(sum(r["passed"] for r in g) / len(g), 4)}  # errors count as failed
    lat = sorted(r["latency_ms"] for r in RESPONSES.values())
    tin, tout = sum(r["tokens_in"] for r in RESPONSES.values()), sum(r["tokens_out"] for r in RESPONSES.values())
    summary = {"run_id": RUN_ID, "n_requests": len(RESPONSES), "metrics": metrics,
               "latency_ms": {"p50": int(statistics.median(lat)), "p95": _p(lat, 0.95)},
               "tokens_in": tin, "tokens_out": tout,
               "cost_usd_notional": round(tin / 1000 * float(os.getenv("PRICE_IN_PER_1K", 0)) + tout / 1000 * float(os.getenv("PRICE_OUT_PER_1K", 0)), 6)}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")

    run = {"run_id": RUN_ID, "started_at": STARTED, "finished_at": datetime.now(timezone.utc).isoformat(), "quick": QUICK,
           "app_model": os.getenv("OLLAMA_APP_MODEL"), "judge_model": os.getenv("OLLAMA_JUDGE_MODEL"),
           "faithfulness_judge": CFG["faithfulness_judge"], "prompt_version": os.getenv("PROMPT_VERSION", "v1"), "top_k": int(os.getenv("TOP_K", "3")), "temperature": 0, "seed": CFG["seed"],
           "golden_manifest_sha256": hashlib.sha256((ROOT / "golden" / "manifest.json").read_bytes()).hexdigest()}
    (out / "run.json").write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"\nresults -> {out}")
