# make demo     open the lineage map with the invented plant shop
# make test     every test (browser tests are skipped if no browser is installed)
# make lint     check the code and that the docs match the saved results
# make bench    rerun every benchmark, about 5 minutes, and refresh the tables in the docs (needs a network once)
# make mutants  plant bugs one at a time and see which tests notice
# make record   re-record the screenshot, video and static replay
PY := .venv/bin/python
PYTHON ?= python3

.PHONY: demo test lint bench mutants record
demo: .venv/ready
	$(PY) -m lineage.server

test: .venv/dev
	$(PY) -m pytest -q

lint: .venv/dev
	$(PY) -m ruff check .
	$(PY) -m bench.report --check

bench: .venv/ready
	$(PY) -m bench.accuracy
	$(PY) -m bench.public_queries
	$(PY) -m bench.running
	$(PY) -m bench.rootcause
	$(PY) -m bench.speed
	$(PY) -m bench.report

mutants: .venv/dev
	$(PY) -m scripts.mutation_check

record: .venv/dev
	$(PY) -m scripts.record_demo

.venv/ready: requirements.txt
	$(PYTHON) -m venv .venv
	$(PY) -m pip install -q --disable-pip-version-check -r requirements.txt
	touch $@

.venv/dev: .venv/ready requirements-dev.txt
	$(PY) -m pip install -q --disable-pip-version-check -r requirements-dev.txt
	touch $@
