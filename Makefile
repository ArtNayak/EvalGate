# Targets are added as their milestone lands (SPEC §9). QUICK=1 -> --quick.
VENV ?= C:/Users/arnay/venvs/evalgate
PY   := $(VENV)/Scripts/python
export HF_HUB_OFFLINE ?= 1

.PHONY: data serve eval calibrate ragas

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
