# The commands of one entry, run in its folder. The entry's Makefile sets ROOT (the repository
# root, relative to the entry) and TYPE, then includes this file:
#
#   ROOT ?= ../../..
#   TYPE := dataset
#   include $(ROOT)/mk/entry.mk
#
#   make check          every check `make check TYPE=<kind> ENTRY=...` runs at the root
#   make check-static   the same without running the entry's code (no contract, no tests)
#   make build          build it as `vth plugins install` will (each package version installed
#                       and loaded, or the copy's manifest)

ENTRY := $(patsubst $(abspath $(ROOT))/%,%,$(abspath $(CURDIR)))

.PHONY: check check-static build

check:
	$(MAKE) -C $(ROOT) check TYPE=$(TYPE) ENTRY=$(ENTRY)

check-static:
	$(MAKE) -C $(ROOT) check TYPE=$(TYPE) ENTRY=$(ENTRY) STATIC=1

build:
	$(MAKE) -C $(ROOT) build TYPE=$(TYPE) ENTRY=$(ENTRY)
