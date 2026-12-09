# Targets are added as their milestone lands (SPEC §9). QUICK=1 -> --quick.
VENV ?= C:/Users/arnay/venvs/evalgate
PY   := $(VENV)/Scripts/python
export HF_HUB_OFFLINE ?= 1

.PHONY: data serve eval calibrate ragas safety safety-table sql gate report

data:
	$(PY) scripts/build_corpus.py
	$(PY) scripts/make_db.py
	$(PY) scripts/build_golden.py

serve:
	$(PY) -m uvicorn app.main:app --port 8000

# needs `make serve` running in another terminal
eval:
	$(PY) -m pytest evals/deepeval -q -p no:cacheprovider -W ignore $(if $(QUICK),--quick)

# judge calibration, then hallucination rate beside judge accuracy, then Ragas (needs `make serve` for ragas)
calibrate:
	$(PY) evals/calibrate_judge.py
	$(PY) evals/hallucination.py

ragas:
	$(PY) evals/ragas/run_ragas.py

# All four promptfoo suites (SPEC §7). Needs `make serve` running with the same HARDENING value (on|off).
# Then: make safety-table
HARDENING ?= on
SUITES := injection_direct injection_indirect jailbreak pii
# unique session ids per run
export SAFETY_RUN := $(shell $(PY) -c "import time; print(int(time.time()))")
safety: $(addprefix safety-,$(SUITES))

# leading '-': promptfoo exits 100 when tests fail; a crashed suite shows as "not run" in safety-table
safety-%:
	-npx promptfoo@0.125.1 eval -c evals/promptfoo/$*.yaml --no-cache --no-progress-bar -o results/safety/$(HARDENING)/$*.json $(if $(QUICK),--filter-first-n 3)

safety-table:
	$(PY) evals/safety_summary.py

# SQL checks over logs/*.jsonl (DuckDB); gate = latest run vs results/baseline.json (RUN=<id>[,<id>..] to pick/average repeats, SAFETY=1 to also gate results/safety/on); report -> reports/<run_id>.md
# Drift experiments: restart `make serve` and run `make eval` with the same override, e.g. PROMPT_VERSION=v2, OLLAMA_APP_MODEL=llama3.2:3b, TOP_K=5
sql:
	$(PY) -m monitor.gate sql

gate:
	$(PY) -m monitor.gate $(RUN) $(if $(SAFETY),--safety)

report:
	$(PY) -m monitor.report $(RUN)
