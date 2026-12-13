.PHONY: install-core install install-connectors install-exec check check-connectors check-exec test

# The core is private and unpublished. Point VT_CORE_PATH at a vector-trading checkout. CI pins one
# commit per package (broker/connectors: the NEXT-12 split; execution/exec: CORE_REVISION); one
# checkout that carries both pins' contracts serves a local `make check`.
install-core:
	pip install -e "$${VT_CORE_PATH:?set VT_CORE_PATH to a vector-trading checkout}"

install: install-connectors install-exec

install-connectors:
	pip install -e "broker/connectors[dev]"

install-exec:
	pip install -e "execution/exec[dev]"

# Both packages' own gates, one after the other: lint, format, types, then the network-free suite.
check: check-connectors check-exec

check-connectors:
	$(MAKE) -C broker/connectors check

check-exec:
	env -u VT_HOME -u VT_ALPHAS_DIR -u VT_CONNECTORS $(MAKE) -C execution/exec check

# The suites alone, from the repository root, as the pull request records them.
test:
	pytest broker/connectors execution/exec -q
