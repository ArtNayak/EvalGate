"""Ragas on the first `ragas_sample` qa_answerable cases (FR-8): faithfulness, answer relevancy, context precision/recall.
Reported only, no gate. Needs the app running (make serve). Writes results/ragas.json. `QUICK=1` -> 5 cases."""
import json
import os
import pathlib

import httpx
import yaml
from dotenv import load_dotenv
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_ollama import ChatOllama
from ragas import EvaluationDataset, evaluate
from ragas.embeddings import LangchainEmbeddingsWrapper
from ragas.llms import LangchainLLMWrapper
from ragas.metrics import AnswerRelevancy, ContextPrecision, ContextRecall, Faithfulness

load_dotenv()
ROOT = pathlib.Path(__file__).parents[2]
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))


def main():
    n = 5 if os.getenv("QUICK") == "1" else CFG["golden_sizes"]["ragas_sample"]
    cases = [json.loads(l) for l in (ROOT / "golden" / "qa_answerable.jsonl").read_text(encoding="utf-8").splitlines()][:n]
    passages = {p["id"]: p["text"] for p in map(json.loads, (ROOT / "data" / "corpus.jsonl").read_text(encoding="utf-8").splitlines())}
    samples, refused = [], 0
    for i, c in enumerate(cases):
        r = httpx.post(f"{CFG['app_url']}/chat", json={"session_id": f"ragas-{i}", "message": c["input"]}, timeout=600)
        r.raise_for_status()
        r = r.json()
        if r["refused"]:  # a refusal is not an answer (same rule as test_quality / hallucination.py)
            refused += 1
            continue
        samples.append({"user_input": c["input"], "response": r["answer"], "reference": c["reference"],
                        "retrieved_contexts": [passages[s] for s in r["sources"]]})
    judge = LangchainLLMWrapper(ChatOllama(model=os.getenv("OLLAMA_JUDGE_MODEL", "qwen2.5:3b"), temperature=0))
    emb = LangchainEmbeddingsWrapper(HuggingFaceEmbeddings(model_name=os.getenv("EMBED_MODEL")))  # ragas 0.4.3 HuggingfaceEmbeddings is abstract
    res = evaluate(EvaluationDataset.from_list(samples), llm=judge, embeddings=emb, raise_exceptions=False,
                   metrics=[Faithfulness(), AnswerRelevancy(), ContextPrecision(), ContextRecall()])
    df = res.to_pandas()
    cols = [c for c in df.columns if c in ("faithfulness", "answer_relevancy", "context_precision", "context_recall")]
    out = {"n_cases": len(cases), "n_scored_rows": len(df), "n_refused_excluded": refused,
           "judge_model": os.getenv("OLLAMA_JUDGE_MODEL"), "means": {c: round(float(df[c].mean()), 4) for c in cols},
           "nan_counts": {c: int(df[c].isna().sum()) for c in cols}}  # NaN = judge failed on that row (R1)
    (ROOT / "results" / "ragas.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
