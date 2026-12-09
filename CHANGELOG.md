# Changelog

## Unreleased

### Distribution

- Keep `VERSION` as the distribution version and use one `v<version>` Git tag per distribution release in the shared repository.
- Initialize the compiler and RTE versions at `0.1.2`, matching the versions both reported in the `v0.1.2` release. The language specification remains at v0.1.

### Compiler

- Read `src/compiler/VERSION` for the compiler version and report the distribution, compiler, and CPU runtime source versions separately in `ascc --version`.

### RTE

- Use `src/runtime/VERSION` for `make version` and embed it in the runtime library for `asc_runtime_version()`.

## 0.1.2

- Insert one space between successive arguments in scalar `write` and `writeln` calls.
- Move the adapted historical tests into `tests/legacy` and include them in the default conformance run.

## 0.1.1

- Expand `ascc --version` to report the language specification, CPU runtime source version, and Clang detected on PATH.


## 0.1.0

- Establish the initial ASC Redux CPU compiler and runtime baseline.
- Report the shared release version through `ascc --version` and the runtime version interfaces.
