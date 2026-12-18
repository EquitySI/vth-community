.PHONY: install install-core install-native install-js install-legacy install-connectors install-exec install-data \
	check check-all check-catalog check-entries check-legacy check-connectors check-exec check-data \
	build new test

PYTHON ?= python

# The core is public: install it from EquitySI/vth at the commit in CORE_REVISION, with no
# credential (VT_CORE_PATH=<a checkout> installs that checkout instead). It carries the checker
# (vector_trading.extensions.check), the catalog parser and the id rules the scripts import. The
# connectors and exec jobs in CI pin their own commit; the data job uses CORE_REVISION.
CORE_REVISION := $(shell cat CORE_REVISION)

# Every tool `make check-all` needs: the core, pytest, the native build backends and jsdom for the
# plugin mock host.
install: install-core install-native install-js

install-core:
ifdef VT_CORE_PATH
	$(PYTHON) -m pip install -e "$(VT_CORE_PATH)" "pytest>=8"
else
	GIT_TERMINAL_PROMPT=0 $(PYTHON) -m pip install "vector-trading @ git+https://github.com/EquitySI/vth@$(CORE_REVISION)" "pytest>=8"
endif

# The build backends `make build` runs for a native package (Rust: maturin; C++: scikit-build-core,
# offline, no build isolation). cargo and cmake come from the system (rustup, the OS package).
install-native:
	$(PYTHON) -m pip install "maturin>=1.7,<2" "scikit-build-core>=0.10,<1"

# jsdom at the version scripts/js-host/package-lock.json pins, with no install script run.
install-js:
	cd scripts/js-host && npm ci --ignore-scripts --no-audit --no-fund

# The five source packages (Spec 41 section 7), one folder each under data/.
DATA := okx bybit hyperliquid dex vietnam-ssi

# The legacy packages and their dev tools, editable, for `make check-legacy`.
install-legacy: install-connectors install-exec install-data

install-connectors:
	$(PYTHON) -m pip install -e "broker/connectors[dev]"

install-exec:
	$(PYTHON) -m pip install -e "execution/exec[dev]"

install-data:
	for d in $(DATA); do $(PYTHON) -m pip install -e "data/$$d[dev]" || exit 1; done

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
	$(PYTHON) -m pytest tests scripts/tests -q -p no:cacheprovider

# One entry (TYPE=<type> ENTRY=<folder>), else the catalog and every entry changed since BASE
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

# Build one entry (TYPE=<type> ENTRY=<folder>) as `vth plugins install` will, else every one.
build:
ifdef ENTRY
	$(PYTHON) scripts/build_entry.py --type "$(TYPE)" --entry "$(ENTRY)"
else
	$(PYTHON) scripts/build_entry.py --all
endif

# A new entry from its template: make new TYPE=data OWNER=<login> SLUG=<slug>; a native package
# from its template: TEMPLATE=execution-rust or TEMPLATE=data-cpp; a worker plugin:
# make new TYPE=plugin RUNTIME=worker (the template plugin-worker; RUNTIME=iframe is the default);
# a Vite + React + TypeScript plugin that installs locally only: TYPE=plugin TEMPLATE=plugin-vite.
new:
	$(PYTHON) scripts/new_entry.py --type "$(TYPE)" --owner "$(OWNER)" --slug "$(SLUG)" $(if $(TEMPLATE),--template "$(TEMPLATE)",$(if $(filter-out iframe,$(RUNTIME)),--template "$(TYPE)-$(RUNTIME)"))

# The seven legacy packages' own gates: lint, format, types, then the network-free suite.
check-legacy: check-connectors check-exec check-data

check-connectors:
	$(MAKE) -C broker/connectors check

check-exec:
	env -u VT_HOME -u VT_ALPHAS_DIR -u VT_CONNECTORS $(MAKE) -C execution/exec check

check-data:
	for d in $(DATA); do $(MAKE) -C data/$$d check || exit 1; done

# The suites alone, from the repository root, as the pull request records them.
test:
	pytest broker/connectors execution/exec $(addprefix data/,$(DATA)) -q
