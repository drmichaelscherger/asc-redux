PYTHON ?= python3

.PHONY: all test frontend-test legacy-test clean
all: test

test:
	@$(PYTHON) -u run_conformance.py

frontend-test:
	@$(PYTHON) -u run_conformance.py --frontend-only

legacy-test:
	@$(PYTHON) -u run_conformance.py --legacy

# The runner removes its temporary LLVM IR and executables after each case.
clean:
	$(RM) -r __pycache__
