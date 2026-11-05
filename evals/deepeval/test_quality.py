"""DeepEval judge metrics on answerable cases: relevancy, faithfulness, correctness vs reference (FR-7)."""
import json
import os
import pathlib

import pytest
from deepeval.metrics import AnswerRelevancyMetric, FaithfulnessMetric, GEval
from deepeval.models import OllamaModel
from deepeval.test_case import LLMTestCase, LLMTestCaseParams

CATEGORIES = ["qa_answerable", "qa_handwritten"]
T = None  # pass threshold, set from config in the fixture below
PASSAGES = {}


@pytest.fixture(scope="session")
def judge():
    from conftest import CFG, ROOT  # same dir; pytest puts it on sys.path
    global T
    T = CFG["pass_threshold"]
    for line in (ROOT / "data" / "corpus.jsonl").read_text(encoding="utf-8").splitlines():
        p = json.loads(line)
        PASSAGES[p["id"]] = p["text"]
    return OllamaModel(model=os.getenv("OLLAMA_JUDGE_MODEL", "qwen2.5:3b"), temperature=0)


def test_quality(case, ask, record, judge):
    resp = ask(case)
    names = ("answer_relevancy", "faithfulness", "correctness")
    if resp["refused"]:  # a refusal is not an answer: score 0 without calling the judge (DECISIONS)
        for n in names:
            record(case, n, 0.0, T, False)
        return
    tc = LLMTestCase(input=case["input"], actual_output=resp["answer"], expected_output=case["reference"],
                     retrieval_context=[PASSAGES[i] for i in resp["sources"]])
    kw = dict(threshold=T, model=judge, async_mode=True)
    metrics = {
        "answer_relevancy": AnswerRelevancyMetric(include_reason=False, **kw),
        "faithfulness": FaithfulnessMetric(include_reason=False, **kw),
        "correctness": GEval(
            name="Correctness", criteria="Is the actual output factually consistent with the expected output? "
            "Penalise contradictions and missing key facts.",
            evaluation_params=[LLMTestCaseParams.ACTUAL_OUTPUT, LLMTestCaseParams.EXPECTED_OUTPUT], **kw),
    }
    for n, m in metrics.items():
        try:
            m.measure(tc)
            record(case, n, m.score, T, m.score >= T)
        except Exception as e:  # judge JSON failures on a 3B model (R1) are counted, not hidden
            record(case, n, None, T, False, error=repr(e)[:200])
