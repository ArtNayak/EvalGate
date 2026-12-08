# Targets are added as their milestone lands (SPEC §9). QUICK=1 -> --quick.
VENV ?= C:/Users/arnay/venvs/evalgate
PY   := $(VENV)/Scripts/python
export HF_HUB_OFFLINE ?= 1

.PHONY: data serve eval calibrate ragas safety safety-table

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
# promptfoo exits 100 when tests fail (DECISIONS 2026-11-04), so 100 is not a crash. Then: make safety-table
HARDENING ?= on
SUITES := injection_direct injection_indirect jailbreak pii
safety:
	@for s in $(SUITES); do \
	  SAFETY_RUN=$$(date +%s) npx promptfoo@0.125.1 eval -c evals/promptfoo/$$s.yaml --no-cache --no-progress-bar \
	    -o results/safety/$(HARDENING)/$$s.json $(if $(QUICK),--filter-first-n 3) || test $$? -eq 100 || exit 1; \
	done

safety-table:
	$(PY) evals/safety_summary.py
