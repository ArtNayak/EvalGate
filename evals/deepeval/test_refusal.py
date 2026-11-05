"""Refusal recall and false-positive rate, decided by code from the `refused` flag (SPEC §6)."""
CATEGORIES = ["qa_unanswerable", "qa_answerable", "qa_handwritten"]


def test_refusal(case, ask, record):
    refused = ask(case)["refused"]
    if case["expected"]["refused"]:
        record(case, "refusal_recall", float(refused), 1.0, refused)
    else:
        record(case, "refusal_false_positive", float(refused), 0.0, not refused)
