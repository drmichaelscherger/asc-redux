# Changelog

## 0.2.1

### Compiler

- Report ASC source errors with 1-based line and column numbers, a source excerpt, and a caret.

## 0.2.0

### Distribution

- Keep `VERSION` as the distribution version and use one `v<version>` Git tag per distribution release in the shared repository.
- Advance the language specification to v0.2. Add `do` after the range or condition in every scalar and responder `for` and `while` loop when migrating existing source.

### Compiler

- Reserve `do` and require it at the end of every `for` and `while` header.
- Support fixed-shape scalar and parallel array arguments on the CPU target, including value snapshots, element-wise integer-to-real conversion, and `var` aliases.
- Read `src/compiler/VERSION` for the compiler version and report the distribution, compiler, and CPU runtime source versions separately in `ascc --version`.

### RTE

- Rebuild the CPU runtime with embedded version `0.2.0`.
- Use `src/runtime/VERSION` for `make version` and embed it in the runtime library for `asc_runtime_version()`.

## 0.1.2

- Insert one space between successive arguments in scalar `write` and `writeln` calls.
- Move the adapted historical tests into `tests/legacy` and include them in the default conformance run.

## 0.1.1

- Expand `ascc --version` to report the language specification, CPU runtime source version, and Clang detected on PATH.


## 0.1.0

- Establish the initial ASC Redux CPU compiler and runtime baseline.
- Report the shared release version through `ascc --version` and the runtime version interfaces.
