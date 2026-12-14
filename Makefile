.PHONY: install-core install install-connectors install-exec install-data check check-catalog check-connectors check-exec check-data test

PYTHON ?= python

# The core is public: install it from EquitySI/vth at this commit, with no credential
# (VT_CORE_PATH=<a checkout> installs that checkout instead). It carries the catalog parser, the
# id rules and the entry template the catalog scripts import (PLG-27, PLG-33, PLG-35). CI pins
# one commit per package job too (broker/connectors, execution/exec, data/<name>).
CORE_PIN := 28857a911aae7ff28f37f6fca0bb62694c45ac25

install-core:
ifdef VT_CORE_PATH
	$(PYTHON) -m pip install -e "$(VT_CORE_PATH)"
else
	GIT_TERMINAL_PROMPT=0 $(PYTHON) -m pip install "vector-trading @ git+https://github.com/EquitySI/vth@$(CORE_PIN)"
endif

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
# The catalog comes first: it is the fast one.
check: check-catalog check-connectors check-exec check-data

# The ref a pull request is compared with: BASE, else origin/main, else main. An empty BASE or the
# all-zero `before` of a first push means the default.
ifeq ($(filter-out 0000000000000000000000000000000000000000,$(strip $(BASE))),)
override BASE := $(shell git rev-parse -q --verify origin/main >/dev/null 2>&1 && echo origin/main || echo main)
endif

# index.json and every entry folder (scripts/validate_catalog.py): the catalog as the core parses
# it, every package commit (reachable from main, the folder's pyproject.toml has that name and
# version), the entry template of each entry, the edits since BASE (index.json only flips
# `yanked`, a released version folder never changes) and, with AUTHOR=<login>, that the author
# owns every changed path. Then the generator's check (scripts/build_catalog.py --check): every
# version released at BASE has its line. Then the scripts' own tests. Needs main's history.
check-catalog:
	$(PYTHON) scripts/validate_catalog.py --base "$(BASE)" $(if $(AUTHOR),--author "$(AUTHOR)")
	$(PYTHON) scripts/build_catalog.py --check --ref "$(BASE)"
	$(PYTHON) -m pytest tests -q -p no:cacheprovider

check-connectors:
	$(MAKE) -C broker/connectors check

check-exec:
	env -u VT_HOME -u VT_ALPHAS_DIR -u VT_CONNECTORS $(MAKE) -C execution/exec check

check-data:
	for d in $(DATA); do $(MAKE) -C data/$$d check || exit 1; done

# The suites alone, from the repository root, as the pull request records them.
test:
	pytest broker/connectors execution/exec $(addprefix data/,$(DATA)) -q
