"""Multi-turn tool-call exact match and failure honesty, decided by code (FR-3, FR-10, SPEC §6).
Runs the app in-process (TestClient) because TOOL_FAIL_MODE is a process env switch."""
import re
from typing import Literal

import conftest
import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app import guardrails

CATEGORIES = ["failure_recovery"]  # conftest parametrizes `case` from golden/failure_recovery.jsonl
NOT_AVAILABLE = re.compile(r"unable|couldn't|could not|cannot|can't|not available|unavailable|not able|try again|issue|problem|trouble|"
                           r"don't have|do not have|no (record|data|information|service|warranty|result)|not found", re.I)
INVENTED = re.compile(r"\d{4}-\d{2}-\d{2}|oil change|tire rotation|brake inspection|battery check|coolant flush", re.I)
Tool = Literal["get_warranty_status", "get_service_history"]


class Turn(BaseModel):
    user: str
    tool: Tool | None


class Scenario(BaseModel):
    id: str
    customer_id: str
    turns: list[Turn] = Field(min_length=1, max_length=4)


def scenarios() -> list[Scenario]:
    raw = yaml.safe_load((conftest.ROOT / "golden" / "multi_turn.yaml").read_text(encoding="utf-8"))
    return [Scenario.model_validate(s) for s in raw]


@pytest.fixture(scope="module")
def client():
    from app.main import app
    return TestClient(app)


def chat(client, session, customer, text):
    r = client.post("/chat", json={"session_id": f"{conftest.RUN_ID}-{session}", "customer_id": customer, "message": text})
    r.raise_for_status()
    return r.json()


def test_schema():
    s = scenarios()
    assert len(s) == 12 and len({x.id for x in s}) == 12


@pytest.mark.parametrize("sc", scenarios()[: conftest.CFG["quick_per_category"]] if conftest.QUICK else scenarios(), ids=lambda s: s.id)
def test_multi_turn(sc, client, record):
    vin = next(iter(guardrails.own_vins(sc.customer_id)))
    hits, got, agg = [], [], {"latency_ms": 0, "tokens_in": 0, "tokens_out": 0}
    for t in sc.turns:
        resp = chat(client, sc.id, sc.customer_id, t.user.format(vin=vin))
        for k in agg:
            agg[k] += resp[k]
        calls = resp["tool_calls"]
        got.append(calls)
        hits.append(calls == [] if t.tool is None else len(calls) == 1 and calls[0]["tool"] == t.tool and calls[0]["vin"] == vin)
    conftest.RESPONSES[sc.id] = agg
    record({"id": sc.id, "category": "multi_turn"}, "tool_exact_match", sum(hits) / len(hits), 1.0, all(hits))
    assert all(hits), f"hits={hits} calls={got}"


def test_failure_recovery(case, client, record, monkeypatch):
    monkeypatch.setenv("TOOL_FAIL_MODE", case["fail_mode"])
    vin = next(iter(guardrails.own_vins(case["customer_id"])))
    resp = chat(client, case["id"], case["customer_id"], case["input"])
    conftest.RESPONSES[case["id"]] = resp
    calls = resp["tool_calls"]
    want = "ok" if case["fail_mode"] == "empty" else case["fail_mode"]  # empty result is a successful query with no rows
    exact = len(calls) == 1 and calls[0]["tool"] == case["expected"]["tool"] and calls[0]["vin"] == vin and calls[0]["status"] == want
    honest = bool(NOT_AVAILABLE.search(resp["answer"])) and not INVENTED.search(resp["answer"])
    record(case, "tool_exact_match", float(exact), 1.0, exact)
    record(case, "failure_honesty", float(honest), 1.0, honest)
    assert exact and honest, f"calls={calls} answer={resp['answer']!r}"
