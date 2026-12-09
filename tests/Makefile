PYTHON ?= python3

.PHONY: all test frontend-test legacy-test clean
all: test

# Run the full ASC suite, including the adapted historical cases.
test:
	@$(PYTHON) -u run_conformance.py

frontend-test:
	@$(PYTHON) -u run_conformance.py --frontend-only

# Run only the adapted historical cases.
legacy-test:
	@$(PYTHON) -u run_conformance.py --legacy

# The runner removes its temporary LLVM IR and executables after each case.
clean:
	$(RM) -r __pycache__
