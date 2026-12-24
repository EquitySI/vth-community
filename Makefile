.PHONY: install install-core install-js install-legacy install-connectors install-iceberg install-data \
	check check-all check-catalog check-entries check-legacy check-connectors check-iceberg check-data \
	build new test

PYTHON ?= python

# The core is public: install it from EquitySI/vth at the commit in CORE_REVISION, with no
# credential (VT_CORE_PATH=<a checkout> installs that checkout instead). It carries the checker
# (vector_trading.extensions.check), the catalog parser and the id rules the scripts import. Every
# job in CI, the legacy packages' gates included, uses this one commit.
CORE_REVISION := $(shell cat CORE_REVISION)

# Every tool `make check-all` needs: the core, pytest and jsdom for the page mock host.
install: install-core install-js

# pip clones and builds the core in a folder on disk, not in /tmp, and the folder goes when the run
# ends: ~/.cache/vth-community/install-tmp, or VTH_INSTALL_TMPDIR=<folder> (scripts/install_core.py).
# `exec` lets a signal that make passes on reach the script and not a shell in between.
PIP_ON_DISK = $(PYTHON) scripts/install_core.py $(PYTHON) -m pip

install-core:
ifdef VT_CORE_PATH
	exec $(PIP_ON_DISK) install -e "$(VT_CORE_PATH)" "pytest>=8"
else
	exec env GIT_TERMINAL_PROMPT=0 $(PIP_ON_DISK) install "vector-trading @ git+https://github.com/EquitySI/vth@$(CORE_REVISION)" "pytest>=8"
endif

# jsdom at the version scripts/js-host/package-lock.json pins, with no install script run.
install-js:
	cd scripts/js-host && npm ci --ignore-scripts --no-audit --no-fund

# The folder of a package entry's pyproject.toml: the entry, else its version folder (the two entries
# of FORMER in scripts/entries.py, until #41): $(call home,<entry folder>).
home = $(patsubst %/pyproject.toml,%,$(or $(wildcard $(1)/pyproject.toml),$(lastword $(sort $(wildcard $(1)/*/pyproject.toml)))))

# The seven legacy packages (Spec 41 section 7): the venue connectors, the iceberg algorithm and
# five data sources.
CONNECTORS := $(call home,connector/equitysi/connectors)
ICEBERG := $(call home,execution/equitysi/iceberg)
DATA := $(foreach d,okx bybit hyperliquid dex vietnam-ssi,$(call home,dataset/equitysi/$(d)))

# The legacy packages and their dev tools, for `make check-legacy`, editable but for the algorithm.
install-legacy: install-connectors install-iceberg install-data

install-connectors:
	$(PYTHON) -m pip install -e "$(CONNECTORS)[dev]"

# Not editable: the core refuses an execution algorithm that runs from files its installation did not
# record, and one refused package stops every other one. Run this again after a change of its code.
install-iceberg:
	$(PYTHON) -m pip install "$(ICEBERG)[dev]"

install-data:
	for d in $(DATA); do $(PYTHON) -m pip install -e "$$d[dev]" || exit 1; done

# The ref a pull request is compared with: BASE, else origin/main, else main. An empty BASE or the
# all-zero `before` of a first push means the default.
ifeq ($(filter-out 0000000000000000000000000000000000000000,$(strip $(BASE))),)
override BASE := $(shell git rev-parse -q --verify origin/main >/dev/null 2>&1 && echo origin/main || echo main)
endif

# index.json and every entry folder (scripts/validate_catalog.py): the catalog as the core parses
# it, every release commit and the manifest there, the names, the edits since BASE (index.json only
# flips `yanked`) and, with AUTHOR=<login>, that the author owns every changed path. Then the
# generator's check (scripts/build_catalog.py --check): every version released at BASE has its line.
# Then the scripts' own tests. Needs main's history.
check-catalog:
	$(PYTHON) scripts/validate_catalog.py --base "$(BASE)" $(if $(AUTHOR),--author "$(AUTHOR)")
	$(PYTHON) scripts/build_catalog.py --check --ref "$(BASE)"
	$(PYTHON) -m pytest tests scripts/tests -q -p no:cacheprovider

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

# One test is left out until #41 corrects it: tests/test_package.py of the connectors lists the
# sandboxes of the core as they were before EquitySI/vth#1125 added `binance-demo`.
check-connectors:
	PYTEST_ADDOPTS="--deselect tests/test_package.py::test_vth_lists_each_live_connector_beside_the_core_sandbox_ones" \
		$(MAKE) -C $(CONNECTORS) check

# The suite reads the installed package, not its `src/` (see install-iceberg).
check-iceberg:
	env -u VT_HOME -u VT_ALPHAS_DIR -u VT_CONNECTORS PYTEST_ADDOPTS="-o pythonpath=tests" \
		$(MAKE) -C $(ICEBERG) check

check-data:
	for d in $(DATA); do $(MAKE) -C $$d check || exit 1; done

# The suites alone, from the repository root, as the pull request records them.
test:
	pytest $(CONNECTORS) $(ICEBERG) $(DATA) -q
