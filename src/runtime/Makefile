CC = clang
PYTHON ?= python3
CFLAGS ?= -std=c11 -Wall -Wextra -Wpedantic
LDLIBS ?= -lm
LIBDIR := lib
LIB := $(LIBDIR)/libasc_cpu.a
HEADER := include/asc_runtime.h
VERSION_FILE := ../../VERSION
ASC_VERSION := $(shell cat "$(VERSION_FILE)")
TESTS := test_cpu_context test_cpu_lifecycle test_cpu_partial_mask test_cpu_numeric

.PHONY: all version test frontend-test conformance clean
all: $(LIB)

version:
	@cat "$(VERSION_FILE)"

$(LIBDIR):
	mkdir -p $@

$(LIBDIR)/asc_runtime.o: cpu/asc_runtime.c $(HEADER) $(VERSION_FILE) | $(LIBDIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -DASC_RUNTIME_VERSION='"$(ASC_VERSION)"' -Iinclude -c $< -o $@

$(LIB): $(LIBDIR)/asc_runtime.o
	$(AR) rcs $@ $<

test_cpu_%: tests/cpu_%.c tests/check.h $(HEADER) $(LIB)
	$(CC) $(CPPFLAGS) $(CFLAGS) $(LDFLAGS) -Iinclude $< $(LIB) $(LDLIBS) -o $@

test: $(TESTS)
	@set -e; for program in $(TESTS); do \
		printf '\n=== %s ===\n' "$$program"; \
		"./$$program"; \
	done
	@printf '\n=== Expected runtime errors ===\n'
	@pass=PASS; fail=FAIL; \
	if test -t 1 && test "$${NO_COLOR+x}" != x; then \
		pass=$$(printf '\033[32mPASS\033[0m'); fail=$$(printf '\033[31mFAIL\033[0m'); \
	fi; \
	for case in divide remainder real-divide empty nth nth-real non-ascii stale; do \
		status=0; output=$$(./test_cpu_numeric "$$case" 2>&1) || status=$$?; \
		if test "$$status" -eq 1 && printf '%s\n' "$$output" | grep -q '^ASC runtime error: '; then \
			printf '%s  %s (expected exit 1)\n' "$$pass" "$$case"; \
			printf '%s\n' "$$output" | sed -n '/^ASC runtime error: /s/^/      /p'; \
		else \
			printf '%s  %s (exit %s)\n%s\n' "$$fail" "$$case" "$$status" "$$output" >&2; \
			exit 1; \
		fi; \
	done
	@printf '\nAll direct CPU runtime checks passed.\n'

frontend-test:
	@$(MAKE) -C ../../tests PYTHON="$(PYTHON)" frontend-test

conformance:
	@$(MAKE) -C ../../tests PYTHON="$(PYTHON)" test

clean:
	$(RM) $(TESTS) $(LIBDIR)/asc_runtime.o $(LIB)
