"""Judge metrics on answerable cases: relevancy and correctness (DeepEval, qwen, uncalibrated), faithfulness (MiniCheck) (FR-7)."""
import json
import os
import pathlib

import pytest
import sys

from deepeval.metrics import AnswerRelevancyMetric, GEval
from deepeval.models import OllamaModel
from deepeval.test_case import LLMTestCase, LLMTestCaseParams

sys.path.insert(0, str(pathlib.Path(__file__).parents[2]))
from evals.calibrate_judge import minicheck_score  # noqa: E402

CATEGORIES = ["qa_answerable", "qa_handwritten"]
T = None  # pass threshold, set from config in the fixture below
FJ = None  # faithfulness judge (MiniCheck), set from config
PASSAGES = {}


@pytest.fixture(scope="session")
def judge():
    from conftest import CFG, ROOT  # same dir; pytest puts it on sys.path
    global T, FJ
    T, FJ = CFG["pass_threshold"], CFG["faithfulness_judge"]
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
    ctx = [PASSAGES[i] for i in resp["sources"]]
    tc = LLMTestCase(input=case["input"], actual_output=resp["answer"], expected_output=case["reference"], retrieval_context=ctx)
    kw = dict(threshold=T, model=judge, async_mode=True)
    try:  # faithfulness: MiniCheck Yes/No on the whole answer (1.0 / 0.0), calibrated in results/calibration_minicheck.json
        s = minicheck_score(FJ, {"context": ctx, "reference": resp["answer"]})
        record(case, "faithfulness", s, T, s >= T)
    except Exception as e:
        record(case, "faithfulness", None, T, False, error=repr(e)[:200])
    metrics = {  # relevancy and correctness: qwen judge, never calibrated, warn-only (SPEC §6)
        "answer_relevancy": AnswerRelevancyMetric(include_reason=False, **kw),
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
