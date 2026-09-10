.PHONY: doctor-test
doctor-test:
	python -m pytest -q tests
	python -m pytest -q tests/diagnostic_service.py
