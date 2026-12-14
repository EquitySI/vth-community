.PHONY: install-core install install-connectors install-exec install-data check check-catalog check-connectors check-exec check-data test

# The core is private and unpublished. Point VT_CORE_PATH at a vector-trading checkout. CI pins one
# commit per package (broker/connectors: the NEXT-12 split; execution/exec: CORE_REVISION); one
# checkout that carries both pins' contracts serves a local `make check`.
install-core:
	pip install -e "$${VT_CORE_PATH:?set VT_CORE_PATH to a vector-trading checkout}"

# The five source packages (Spec 41 section 7), one folder each under data/.
DATA := okx bybit hyperliquid dex vietnam-ssi

install: install-connectors install-exec install-data

install-connectors:
	pip install -e "broker/connectors[dev]"

install-exec:
	pip install -e "execution/exec[dev]"

install-data:
	for d in $(DATA); do pip install -e "data/$$d[dev]" || exit 1; done

# Every package's own gate, one after the other: lint, format, types, then the network-free suite.
# The catalog comes first: it needs only node and git, no core, and it is the fast one.
check: check-catalog check-connectors check-exec check-data

# index.json, the package catalog (PLG-12): its shape, every commit (reachable from main, the
# folder's pyproject.toml has that name and version) and the rule that an existing line is never
# edited except `yanked`. CATALOG_BASE is the ref or commit holding the catalog an edit is
# compared with; unset, it is origin/main (else main). Needs a checkout with main's history.
check-catalog:
	node scripts/validate-catalog.js index.json $(if $(CATALOG_BASE),--base $(CATALOG_BASE))
	node --test tests/validate-catalog.test.js

check-connectors:
	$(MAKE) -C broker/connectors check

check-exec:
	env -u VT_HOME -u VT_ALPHAS_DIR -u VT_CONNECTORS $(MAKE) -C execution/exec check

check-data:
	for d in $(DATA); do $(MAKE) -C data/$$d check || exit 1; done

# The suites alone, from the repository root, as the pull request records them.
test:
	pytest broker/connectors execution/exec $(addprefix data/,$(DATA)) -q
