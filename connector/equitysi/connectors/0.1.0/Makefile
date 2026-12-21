.PHONY: install-core install check

install-core:
	pip install -e "$${VT_CORE_PATH:?set VT_CORE_PATH to a vector-trading checkout}"

install:
	pip install -e ".[dev]"

check:
	ruff check .
	ruff format --check .
	mypy vector_trading_connectors
	pytest -q -m "not network"
