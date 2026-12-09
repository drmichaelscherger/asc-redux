# asc-redux
ASC Parallel Programming Language

## Use `ascc` from any directory

Add the checkout's `bin/` directory to your shell's PATH. For example, if
you cloned the repository into `~/src/asc-redux`, add this to `~/.zshrc`
or `~/.bashrc`:

```sh
export PATH="$HOME/src/asc-redux/bin:$PATH"
```

The `ascc` entry point uses the first `python3` on your PATH and requires
Python 3.10 or later. With a compatible Python active, run `ascc --help`.

Native compilation requires `make` and `clang`. The compiler builds
the CPU runtime as needed and links it automatically.

## Repository layout

| Path | Contents |
|---|---|
| `bin/ascc` | Compiler entry point |
| `src/compiler/` | Compiler source |
| `src/runtime/` | Runtime source and direct C tests |
| `tests/` | ASC language conformance suite |
| `tests/legacy/` | ASC examples adapted from the original test suite |
| `archive/` | Historical ASC material |

The legacy examples use the current `procedure main()` entry syntax
and explicit declarations for block-bound row selectors. The conformance
suite includes them in the default test run.

## Check the version

`bin/ascc -v` and `bin/ascc --version` report the distribution, compiler,
language specification, and CPU runtime source versions, plus the Clang
detected on PATH. They run without a source file. Running `bin/ascc` by itself
reports `ascc: error: no input files`.
`make --no-print-directory -C src/runtime version` prints the runtime source
version without building it. C and C++ callers can include `asc_runtime.h` and
call `asc_runtime_version()` to query the RTE version embedded in the linked library.

## Versioning and releases

| Version | Source |
|---|---|
| ASC Redux distribution | `VERSION` |
| ASC compiler | `src/compiler/VERSION` |
| ASC Runtime Environment (RTE) | `src/runtime/VERSION` |
| ASC language specification | [ASC Language Specification v0.1](docs/ASC-Language-Specification-v0.1.md) |

The compiler and RTE follow semantic versioning independently. The RTE
version applies to all runtime backends. Both components start at `0.1.2`,
the value each reported from the shared version file in the `v0.1.2`
distribution. The language specification remains at v0.1.

ASC Redux uses one repository and one Git tag per distribution release.
The tag is `v` followed by the root `VERSION` (for example, `v0.1.2`). The
tagged commit records the included component versions in their version files.
Group changes by component under the distribution release in `CHANGELOG.md`.

## Dump an AST

Run the compiler front end with Python 3.10 or later. If your default
`python3` is older, use a versioned executable such as `python3.14`.

```sh
python3 src/compiler/ascc.py --dump-ast src/compiler/example.asc
```

An ASC v0.1 program starts execution in `procedure main()`, whose body
ends with `endprocedure;`. Use `--check` in place of `--dump-ast` to
check the source without printing the AST.

## Build and test the CPU runtime

```sh
make -C src/runtime
make -C src/runtime test
```

The build puts the archive and object files in `src/runtime/lib/`. The public
header is in `src/runtime/include/`, and the C test executables are built directly
in `src/runtime/`. The test target runs the direct C runtime checks and reports
each result. Terminal output uses color unless `NO_COLOR` is set.

To compile the ASC example directly, run:

```sh
bin/ascc --target=cpu \
  -o /tmp/asc-search.ll --exe /tmp/asc-search tests/run/cpu_search.asc
/tmp/asc-search
```

The CPU backend supports scalar programs and programs with multiple
associations sharing a pool of 1,024 rows. Native lowering includes scalar
arrays, procedure calls, masked expressions, responder selection and iteration,
value and index reductions, and scalar and collective stream I/O.

## Test the compiler and language

| Command from the repository root | What it checks |
|---|---|
| `make -C tests PYTHON=python3.14 test` | Runs the full native conformance suite, including the adapted historical programs, and checks compiler and runtime diagnostics. |
| `make -C tests PYTHON=python3.14 legacy-test` | Compiles and runs the adapted historical programs and compares their output against the fixtures. |
| `make -C tests PYTHON=python3.14 frontend-test` | Checks syntax and semantics through the compiler's `--check` mode. |

The commands report each case and show totals by category. Set
`NO_COLOR=1` for plain output. See the [test suite guide](tests/README.md)
for fixture conventions and coverage.
