.PHONY: install check

# The core is installed first (at the repository root: make install).
install:
	pip install -e ".[dev]"

# One gate: lint, format, types and the network-free suite.
check:
	ruff check .
	ruff format --check .
	mypy src
	pytest -q
