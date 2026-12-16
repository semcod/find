.PHONY: doctor-test
doctor-test:
	python -m pytest -q tests
	python -m pytest -q tests/diagnostic_service.py

# Use an isolated interpreter so the checkout cannot shadow the installed wheel.
PYTHON ?= python
.PHONY: verify-installed
verify-installed:
	$(PYTHON) -I -c 'import dune, find, sys; from pathlib import Path; from importlib.metadata import version; \
		assert Path("VERSION").read_text().strip() == version("find") == dune.__version__; \
		assert all(Path(sys.prefix).resolve() in Path(m.__file__).resolve().parents for m in (dune, find)); \
		assert callable(find.ask) and callable(find.projects) and callable(dune.ConfigGenerator)'
	$(PYTHON) -I -m dune
	$(PYTHON) -I -m find --version
	$(PYTHON) -I -c 'from subactor_search import decision_adapter as d; \
		assert d.SUPPORTED_DECISION_MODELS == {"d1:2b"} and d.DEFAULT_DECISION_MODEL == "d1:2b"; \
		assert d.DEFAULT_OQLLM_ORIGIN == "http://127.0.0.1:11434"'
	$(PYTHON) -I -m unittest discover -s tests -p test_benchmark_search.py
