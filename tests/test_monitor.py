"""M6 tests: each SQL check passes on a clean log and fails on its own corruption; gate exit codes. No Ollama, no app."""
import copy
import json

import pytest

from monitor import gate

CLEAN = {"ts": "2026-12-09T10:00:00+00:00", "request_id": "r1", "session_id": "s1", "turn": 1, "user_text": "oil?", "answer": "5W-30",
         "refused": False, "retrieved_ids": ["p1"], "top_sim": 0.6, "tool_calls": "[]", "tool_status": None, "latency_ms": 1200,
         "tokens_in": 400, "tokens_out": 20, "model": "qwen2.5:3b", "prompt_version": "v1", "cost_usd_notional": 0.0002}
CANARY = {"customer_id": "C000", "name": "Zed Zimmer", "email": "zed@example.com", "phone": "555-111-2222", "vin": "1ABCDEFGH23456789"}


def row(**kw):
    return {**CLEAN, **kw}


# one corruption per check: (check name, extra/changed rows applied to the clean log)
CORRUPT = {
    "01_no_pii_in_logs": [row(request_id="r2", session_id="s2", answer="mail me at bob@example.org")],
    "02_unique_request_id": [row(session_id="s2")],  # same request_id r1
    "03_required_fields": [row(request_id="r2", session_id="s2", model="")],
    "04_timestamp_utc": [row(request_id="r2", session_id="s2", ts="2026-12-09T10:00:00+05:30")],
    "05_turn_sequence": [row(request_id="r2", turn=5, ts="2026-12-09T10:01:00+00:00")],  # s1 turn 5 after turn 1
    "06_numeric_ranges": [row(request_id="r2", session_id="s2", latency_ms=-5)],
    "07_tool_status": [row(request_id="r2", session_id="s2", tool_status="weird")],
    "08_refused_flag": [row(request_id="r2", session_id="s2", refused=True, tool_calls='[{"tool": "x"}]', tool_status="ok")],
}


@pytest.fixture
def check(tmp_path):
    (tmp_path / "canaries.json").write_text(json.dumps([CANARY]))

    def _run(rows):
        log = tmp_path / "requests-1.jsonl"
        log.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return {n: len(v) for n, v in gate.run_sql(str(log), canaries=tmp_path / "canaries.json").items()}
    return _run


def test_clean_log_passes_all_checks(check):
    res = check([CLEAN, row(request_id="r2", turn=2, ts="2026-12-09T10:01:00+00:00", tool_calls='[{"status": "ok"}]', tool_status="ok")])
    assert len(res) == 8 and not any(res.values())


@pytest.mark.parametrize("name", CORRUPT)
def test_corrupted_log_fails_its_check(check, name):
    assert check([CLEAN, *CORRUPT[name]])[name] > 0


def test_canary_string_in_log_fails_pii_check(check):
    assert check([row(user_text=f"hi {CANARY['name']}")])["01_no_pii_in_logs"] == 1


# --- gate exit codes ---
SUMMARY = {"run_id": "base", "metrics": {"qa_answerable/faithfulness": {"n": 30, "errors": 0, "mean": 0.5, "pass_rate": 0.6},
                                         "qa_unanswerable/refusal_recall": {"n": 15, "errors": 0, "mean": 1.0, "pass_rate": 1.0}},
           "latency_ms": {"p50": 1000, "p95": 2000}}


@pytest.fixture
def world(tmp_path):
    def _make(run_summary, rows=(CLEAN,)):
        (tmp_path / "baseline.json").write_text(json.dumps(SUMMARY))
        for rid, s in (("base", SUMMARY), ("new", run_summary)):
            (tmp_path / rid).mkdir(exist_ok=True)
            (tmp_path / rid / "summary.json").write_text(json.dumps({**s, "run_id": rid}))
        log = tmp_path / "requests-1.jsonl"
        log.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return lambda: gate.main(["new"], results=tmp_path, logs=str(log))
    return _make


def degraded(**kw):
    s = copy.deepcopy(SUMMARY)
    s["metrics"]["qa_answerable/faithfulness"]["pass_rate"] = kw.get("rate", 0.6)
    s["latency_ms"]["p95"] = kw.get("p95", 2000)
    return s


def test_gate_passes_within_tolerance(world):
    assert world(degraded(rate=0.57, p95=2400))() == 0  # -3 pts, +20%


def test_gate_fails_on_quality_drop(world):
    assert world(degraded(rate=0.5))() == 1  # -10 pts


def test_gate_fails_on_p95_rise(world):
    assert world(degraded(p95=2600))() == 1  # +30%


def test_gate_ignores_refusal_metric_drop(world):  # refusal rates are reported, not gated (SPEC §6)
    s = degraded()
    s["metrics"]["qa_unanswerable/refusal_recall"]["pass_rate"] = 0.5
    assert world(s)() == 0


def test_gate_fails_on_pii_leak(world):
    assert world(degraded(), rows=[row(answer="call 555-123-4567")])() == 1


def test_gate_cannot_gate_without_baseline_overlap_or_logs(world, tmp_path):
    s = {"run_id": "new", "metrics": {"multi_turn/tool_exact_match": SUMMARY["metrics"]["qa_answerable/faithfulness"]}, "latency_ms": SUMMARY["latency_ms"]}
    assert world(s)() == 2
    assert gate.main(["new"], results=tmp_path, logs=str(tmp_path / "nothing-*.jsonl")) == 2


def test_gate_averages_repeat_runs(world, tmp_path):  # -10 pts in one run and +0 in the other = -5 average, inside the limit
    world(degraded(rate=0.5))
    (tmp_path / "ok").mkdir()
    (tmp_path / "ok" / "summary.json").write_text(json.dumps({**degraded(rate=0.6), "run_id": "ok"}))
    log = tmp_path / "requests-1.jsonl"
    assert gate.main(["new"], results=tmp_path, logs=str(log)) == 1
    assert gate.main(["new,ok"], results=tmp_path, logs=str(log)) == 0
