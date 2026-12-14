.PHONY: check lint test

check: lint test

lint:
	uv run --extra dev ruff check .

test:
	uv run --extra dev pytest -q
