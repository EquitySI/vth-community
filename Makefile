.PHONY: install install-core install-js install-legacy install-connectors install-iceberg install-data \
	check check-all check-catalog check-entries check-legacy check-connectors check-iceberg check-data \
	check-v1 build new test

PYTHON ?= python

# The core is public: install it from EquitySI/vth at the commit in CORE_REVISION, with no
# credential (VT_CORE_PATH=<a checkout> installs that checkout instead). It carries the checker
# (vector_trading.extensions.check), the catalog parser and the id rules the scripts import. Every
# job in CI, the legacy packages' gates included, uses this one commit.
CORE_REVISION := $(shell cat CORE_REVISION)

# Every tool `make check-all` needs: the core, pytest and jsdom for the page mock host.
install: install-core install-js

install-core:
ifdef VT_CORE_PATH
	$(PYTHON) -m pip install -e "$(VT_CORE_PATH)" "pytest>=8"
else
	GIT_TERMINAL_PROMPT=0 $(PYTHON) -m pip install "vector-trading @ git+https://github.com/EquitySI/vth@$(CORE_REVISION)" "pytest>=8"
endif

# jsdom at the version scripts/js-host/package-lock.json pins, with no install script run.
install-js:
	cd scripts/js-host && npm ci --ignore-scripts --no-audit --no-fund

# The newest version folder of a package entry: $(call latest,<entry folder>).
latest = $(patsubst %/pyproject.toml,%,$(lastword $(sort $(wildcard $(1)/*/pyproject.toml))))

# The seven legacy packages (Spec 41 section 7), each an entry with a version folder: the venue
# connectors, the iceberg algorithm and five data sources.
CONNECTORS := $(call latest,connector/equitysi/connectors)
ICEBERG := $(call latest,execution/equitysi/iceberg)
DATA := $(foreach d,okx bybit hyperliquid dex vietnam-ssi,$(call latest,dataset/equitysi/$(d)))

# The legacy packages and their dev tools, editable, for `make check-legacy`.
install-legacy: install-connectors install-iceberg install-data

install-connectors:
	$(PYTHON) -m pip install -e "$(CONNECTORS)[dev]"

install-iceberg:
	$(PYTHON) -m pip install -e "$(ICEBERG)[dev]"

install-data:
	for d in $(DATA); do $(PYTHON) -m pip install -e "$$d[dev]" || exit 1; done

# The ref a pull request is compared with: BASE, else origin/main, else main. An empty BASE or the
# all-zero `before` of a first push means the default.
ifeq ($(filter-out 0000000000000000000000000000000000000000,$(strip $(BASE))),)
override BASE := $(shell git rev-parse -q --verify origin/main >/dev/null 2>&1 && echo origin/main || echo main)
endif

# index.json and every entry folder (scripts/validate_catalog.py): the catalog as the core parses
# it (a version 1 catalog through the compatibility check: every line has its entry in this
# layout, and the generator converts it), every package commit, the edits since BASE (index.json
# only flips `yanked`, a released version folder never changes) and, with AUTHOR=<login>, that the
# author owns every changed path. Then the generator's check (scripts/build_catalog.py --check):
# every version released at BASE has its line. Then the scripts' own tests. Needs main's history.
check-catalog:
	$(PYTHON) scripts/validate_catalog.py --base "$(BASE)" $(if $(AUTHOR),--author "$(AUTHOR)")
	$(PYTHON) scripts/build_catalog.py --check --ref "$(BASE)"
	$(PYTHON) -m pytest tests scripts/tests -q -p no:cacheprovider

# The version 1 catalog of V1 (default BASE) against this tree: every line has its entry in the
# new layout, every copy version moved unchanged, and the generator converts the catalog.
check-v1:
	$(PYTHON) scripts/validate_catalog.py --v1 "$(or $(V1),$(BASE))"

# One entry (TYPE=<kind> ENTRY=<folder>), else the catalog and every entry changed since BASE
# (committed or not; every template when the checker changed). STATIC=1 runs no entry code.
check:
ifdef ENTRY
	$(PYTHON) scripts/check_entry.py --type "$(TYPE)" --entry "$(ENTRY)" $(if $(STATIC),--static)
else
	$(MAKE) check-catalog
	$(PYTHON) scripts/check_entry.py --changed "$(BASE)" $(if $(STATIC),--static)
endif

# Everything, as the final gate: the catalog, every entry and template checked and built, and the
# legacy packages' own gates (make install-legacy first).
check-all: check-catalog check-entries build check-legacy

check-entries:
	$(PYTHON) scripts/check_entry.py --all $(if $(STATIC),--static)

# Build one entry (TYPE=<kind> ENTRY=<folder>) as `vth plugins install` will, else every one.
build:
ifdef ENTRY
	$(PYTHON) scripts/build_entry.py --type "$(TYPE)" --entry "$(ENTRY)"
else
	$(PYTHON) scripts/build_entry.py --all
endif

# A new entry from its template: make new TYPE=<kind> OWNER=<login> SLUG=<name>, the kind one of
# profile, connector, dataset, execution, page.
new:
	$(PYTHON) scripts/new_entry.py --type "$(TYPE)" --owner "$(OWNER)" --slug "$(SLUG)"

# The seven legacy packages' own gates: lint, format, types, then the network-free suite.
check-legacy: check-connectors check-iceberg check-data

check-connectors:
	$(MAKE) -C $(CONNECTORS) check

check-iceberg:
	env -u VT_HOME -u VT_ALPHAS_DIR -u VT_CONNECTORS $(MAKE) -C $(ICEBERG) check

check-data:
	for d in $(DATA); do $(MAKE) -C $$d check || exit 1; done

# The suites alone, from the repository root, as the pull request records them.
test:
	pytest $(CONNECTORS) $(ICEBERG) $(DATA) -q
