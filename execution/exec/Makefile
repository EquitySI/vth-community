.PHONY: install-core install check core-revision

# The core is private and unpublished. Point VT_CORE_PATH at a vector-trading checkout at the
# commit in CORE_REVISION (or later, with the same EXEC_CONTRACT_REVISION).
install-core:
	pip install -e "$${VT_CORE_PATH:?set VT_CORE_PATH to a vector-trading checkout}"

install:
	pip install -e ".[dev]"

# One gate: lint, format, types and the network-free suite.
check:
	ruff check .
	ruff format --check .
	mypy vector_trading_exec
	pytest -q -m "not network"

core-revision:
	@cat CORE_REVISION
