# Run inside artifact/. All analysis uses saved historical traces, with no LLM calls.
# Python 3.12; matplotlib and numpy for the five data-driven plot scripts.
ifeq ($(OS),Windows_NT)
PY ?= python
else
PY ?= python3
endif
all:
	$(PY) build.py all
paper:
	$(PY) build.py paper
render:
	$(PY) build.py render
claims:
	$(PY) build.py claims
live3:
	$(PY) src/live3_analysis.py
# Historical trace collection is intentionally separate; consult GENERATION_CONTRACT.md.
traces:
	$(PY) src/data_prep.py
	$(PY) src/collect_traces.py
	$(PY) src/live_campaign.py
	$(PY) src/live_round3.py
.PHONY: all paper render claims live3 traces
