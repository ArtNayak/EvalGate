"""Hand-label sample (SPEC §6 "Hand-labelled check"): 30 flagged + 30 unflagged answers of the assistant under test, judged by whole-answer MiniCheck.
Writes results/label_sample.csv (blind: id, question, passages, answer, empty label) and results/label_sample_key.json (id -> verdict, run, case).
Usage: python scripts/make_label_sample.py"""
import csv
import json
import pathlib
import random
import sys

ROOT = pathlib.Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "evals"))
from hallucination import CFG, logged  # noqa: E402

N = 30
pool: dict[tuple[str, str], dict] = {}  # distinct (question, answer) -> its verdict; the same answer repeats across runs at temperature 0
for d in sorted((ROOT / "results").glob("2*")):
    meta = json.loads((d / "run.json").read_text(encoding="utf-8"))
    if meta.get("app_model") != "qwen2.5:3b" or meta.get("faithfulness_judge") != CFG["faithfulness_judge"] or meta["quick"]:
        continue  # the assistant under test, faithfulness re-judged by MiniCheck (hallucination.py --rescore), full runs only
    log = logged(d.name)
    for line in (d / "results.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r["metric"] != "faithfulness" or r["category"] not in ("qa_answerable", "qa_handwritten") or r["score"] is None:
            continue
        entry, ctx = log[r["case_id"]]
        if not entry["refused"]:
            pool.setdefault((entry["user_text"], entry["answer"]), {"flagged": r["score"] == 0.0, "ctx": ctx, "run": d.name, "case": r["case_id"]})
flagged = sorted(k for k, v in pool.items() if v["flagged"])
unflagged = sorted(k for k, v in pool.items() if not v["flagged"])
assert len(flagged) >= N and len(unflagged) >= N, f"pool too small: {len(flagged)} flagged, {len(unflagged)} unflagged"
rng = random.Random(CFG["seed"])
picked = rng.sample(flagged, N) + rng.sample(unflagged, N)
rng.shuffle(picked)
out = ROOT / "results"
key = {}
with open(out / "label_sample.csv", "w", encoding="utf-8-sig", newline="") as f:  # utf-8-sig so Excel reads it
    w = csv.writer(f)
    w.writerow(["id", "question", "retrieved_passages", "answer", "label"])
    for i, k in enumerate(picked, 1):
        v = pool[k]
        w.writerow([f"s{i:02d}", k[0], "\n---\n".join(v["ctx"]), k[1], ""])
        key[f"s{i:02d}"] = {"verdict": "flagged" if v["flagged"] else "unflagged", "run": v["run"], "case": v["case"]}
(out / "label_sample_key.json").write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8", newline="\n")
print(f"{len(picked)} rows -> {out / 'label_sample.csv'} (key: label_sample_key.json); pool {len(flagged)} flagged / {len(unflagged)} unflagged distinct answers")
