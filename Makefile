.PHONY: install dev check test lint type mock clean

install:
	python -m pip install -e ".[dev,web]"

dev:
	python -m jobhunt web

check:
	python -m jobhunt check

test:
	python run_tests.py --cov-fail-under=90

lint:
	python -m ruff check .

type:
	python -m mypy jobhunt

mock:
	python -m jobhunt run --mock --scorer keyword

clean:
	python -m jobhunt clean
