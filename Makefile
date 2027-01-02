.PHONY: install install-core install-js install-market-data install-legacy install-connectors install-iceberg install-data \
	check check-all check-catalog check-entries check-legacy check-connectors check-iceberg check-data \
	build new test vendor

PYTHON ?= python

# The core is public: install it from EquitySI/vth at the commit in CORE_REVISION, with no
# credential (VT_CORE_PATH=<a checkout> installs that checkout instead). It carries the checker
# (vector_trading.extensions.check), the catalog parser and the id rules the scripts import. Every
# job in CI, the legacy packages' gates included, uses this one commit.
CORE_REVISION := $(shell cat CORE_REVISION)

# Every tool `make check-all` needs: the core, pytest, jsdom for the page mock host and the four
# market-data packages.
install: install-core install-js install-market-data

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

# The seven legacy packages (Spec 41 section 7): the venue connectors, the iceberg algorithm and
# five data sources.
CONNECTORS := connector/equitysi/connectors
ICEBERG := execution/equitysi/iceberg
# The three algorithms that leave the core as plugins. Their gate is a part of `make check-iceberg` and
# reads their `src/`: do not install them here, or the core refuses the copy that check_entry.py makes.
ALGORITHMS := $(addprefix execution/equitysi/,twap vwap best-bid-ask)
DATA := $(addprefix dataset/equitysi/,okx bybit hyperliquid dex vietnam-ssi)
# The four data sources that leave the core as plugins. Their gate is the one of the packages above.
MARKET_DATA := $(addprefix dataset/equitysi/,$(addsuffix -market-data,binance dnse yahoo tradingview))

# The core reads a recipe only when the package of its source is installed, and it has no market data of
# its own: the checker, the builder and the catalog scripts need these four beside it.
install-market-data:
	$(PYTHON) -m pip install --no-deps $(addprefix -e ,$(MARKET_DATA))

# The legacy packages and their dev tools, for `make check-legacy`, editable but for the algorithm.
install-legacy: install-connectors install-iceberg install-data

install-connectors:
	$(PYTHON) -m pip install -e "$(CONNECTORS)[dev]"

# Not editable: the core refuses an execution algorithm that runs from files its installation did not
# record, and one refused package stops every other one. Run this again after a change of its code.
install-iceberg:
	$(PYTHON) -m pip install "$(ICEBERG)[dev]"

install-data:
	for d in $(DATA) $(MARKET_DATA); do $(PYTHON) -m pip install -e "$$d[dev]" || exit 1; done

# The ref a pull request is compared with: BASE, else origin/main, else main. An empty BASE or the
# all-zero `before` of a first push means the default.
ifeq ($(filter-out 0000000000000000000000000000000000000000,$(strip $(BASE))),)
override BASE := $(shell git rev-parse -q --verify origin/main >/dev/null 2>&1 && echo origin/main || echo main)
endif

# Every copy of the shared code equals its source (scripts/vendor.py); then
# index.json and every entry folder (scripts/validate_catalog.py): the catalog as the core parses
# it, every release commit and the manifest there, the names, the edits since BASE (index.json only
# flips `yanked`) and, with AUTHOR=<login>, that the author owns every changed path. Then the
# generator's check (scripts/build_catalog.py --check): every version released at BASE has its line.
# Then the scripts' own tests. Needs main's history.
check-catalog:
	$(PYTHON) scripts/vendor.py --check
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
# profile, execution-profile, connector, dataset, execution, page, harness.
new:
	$(PYTHON) scripts/new_entry.py --type "$(TYPE)" --owner "$(OWNER)" --slug "$(SLUG)"

# Write each folder shared/<name>/ into the entries that hold a copy of it, the private folders
# _<name> below their src/ and tests/. Run it after a change in shared/; `make check` compares them.
vendor:
	$(PYTHON) scripts/vendor.py

# The own gates of the legacy packages and the market-data sources: lint, format, types, then the network-free suite.
check-legacy: check-connectors check-iceberg check-data

# The tests of the update run release 0.1.2 on the last core with venue code, from a checkout that the
# environment variable VTH_CORE_WITH_VENUES names. The commit is the one tests/beside.py checks; the
# folder is read from the package's folder, as the tests read it.
CORE_WITH_VENUES = $(shell sed -n 's/^CORE_WITH_VENUES: Final = "\(.*\)"$$/\1/p' $(CONNECTORS)/tests/beside.py)

check-connectors:
	@head=$$(cd $(CONNECTORS) && git -C "$$VTH_CORE_WITH_VENUES" rev-parse HEAD 2>/dev/null); \
	if [ -z "$$VTH_CORE_WITH_VENUES" ] || [ "$$head" != "$(CORE_WITH_VENUES)" ]; then \
		echo "make check-connectors needs a checkout of EquitySI/vth at $(CORE_WITH_VENUES),"; \
		echo "the last core with venue code. VTH_CORE_WITH_VENUES names its folder, as a full path:"; \
		echo "  git clone https://github.com/EquitySI/vth <folder>"; \
		echo "  git -C <folder> checkout --detach $(CORE_WITH_VENUES)"; \
		echo "  VTH_CORE_WITH_VENUES=<folder> make check-connectors"; \
		echo "VTH_CORE_WITH_VENUES is now: $${VTH_CORE_WITH_VENUES:-not set}"; \
		exit 2; \
	fi >&2
	$(MAKE) -C $(CONNECTORS) check

# The suite reads the installed package, not its `src/` (see install-iceberg).
check-iceberg:
	env -u VT_HOME -u VT_ALPHAS_DIR -u VT_CONNECTORS PYTEST_ADDOPTS="-o pythonpath=tests" \
		$(MAKE) -C $(ICEBERG) check
	for d in $(ALGORITHMS); do \
		(cd $$d && ruff check . && ruff format --check . && mypy src && \
			env -u VT_HOME -u VT_ALPHAS_DIR -u VT_CONNECTORS pytest -q) || exit 1; \
	done

check-data:
	for d in $(DATA) $(MARKET_DATA); do $(MAKE) -C $$d check || exit 1; done

# The suites alone, from the repository root, as the pull request records them.
test:
	pytest $(CONNECTORS) $(ICEBERG) $(DATA) $(MARKET_DATA) -q
