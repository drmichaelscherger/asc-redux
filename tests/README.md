# ASC v0.2 conformance programs

Each ASC source is a standalone compilation unit. Run `make -C tests test` for native compilation, execution, and diagnostics across the full suite, including the adapted programs in `tests/legacy/`. Run `make -C tests frontend-test` for syntax and semantic checks across the same cases, or `make -C tests legacy-test` to compile and run only the adapted programs against their expected output. Set `PYTHON=python3.14` if the default `python3` is older than 3.10. The runner reports each case and colors terminal output unless `NO_COLOR` is set. The direct C runtime tests live in `src/runtime/tests/` and run separately with `make -C src/runtime test`.

| Directory | Expected outcome |
|---|---|
| `run/` | Compiles, exits successfully, and matches the sibling `.stdout` file. Use the sibling `.stdin` file when present and empty standard input otherwise. |
| `reject/` | Fails compilation with a diagnostic for the condition named by the file. Specific diagnostic wording is implementation-defined. |
| `fatal/` | Compiles, then reports a run-time diagnostic and exits with failure. The final `"UNREACHABLE"` line must never be printed. When a sibling `.stderr` exists, require an exact diagnostic, exit status 1, and empty stdout. |

Run each program in a fresh working directory. `files_and_append` and `evaluation_order` each create a file in that directory. Normalize the implementation's line terminators to LF before comparing output. In `collective_streams` and `collective_eof`, compare the first two lines as an unordered pair and compare the remaining lines in order. No other test relies on a particular association visitation order. Apply the same expectations to each available backend.

The native runner invokes `src/compiler/ascc.py --target=cpu`. The driver emits LLVM IR and uses Clang to link each executable against `src/runtime/lib/libasc_cpu.a`. A nonzero suite exit status means at least one case failed. The frontend-only target uses `--check` and skips native compilation and execution. The runtime Makefile's `conformance` and `frontend-test` targets delegate to these compiler test targets.

`run/null.asc` checks that an empty entry procedure compiles, links, exits successfully, and emits no output. Its `null.stdout` fixture is intentionally empty.

## Direct runtime checks

The C suite exercises context setup, association allocation and reuse, nested responder masks, arithmetic, reductions, and runtime diagnostics through the public runtime API. The Makefile builds the test executables in `src/runtime/` and places the archive and object files in `src/runtime/lib/`.

The runtime build embeds the version from `src/runtime/VERSION` in the archive.
`asc_runtime_version()` reports the version of the linked archive, while
`make --no-print-directory -C src/runtime version` reports the source version.

## Coverage map

| Specification area | Programs |
|---|---|
| UTF-8, nested comments, case, longest-token matching, long lines and identifiers, base-prefixed and real literals, string escapes, all four constant forms | `lexical_literals` and lexical rejects |
| Storage modes, primitive types, index bindings, compile-time dimension expressions, scalar and parallel subscripts | `arrays_and_calls`, `allocation_and_release`, and array and dimension failures |
| Arithmetic, bitwise and logical operators, comparisons, grouping, sequencing, scalar and masked short-circuiting, integer wrapping and binary64 behavior | `scalar_operators`, `parallel_operators`, `real_arithmetic`, `evaluation_order`, and operator failures |
| Scalar and parallel branching, ordered scalar effects, masked assignments, scalar broadcast, scope restoration and existence tests | `masked_control`, `parallel_operators` |
| Inclusive scalar loops, scalar pre-test and post-test loops, responder snapshots and reevaluation, both parallel post-test conditions, stable `get` and consuming `next` | `scalar_loops`, `selection_and_iteration`, and traversal rejects |
| Associations, atomic row initialization, projected writes, allocation under an existing scope, release and exclusive membership | `allocation_and_release` and association rejects |
| Procedures, scalar-returning functions, value and `var` parameters, direct recursion, returns and call validation | `arrays_and_calls`, `parallel_parameters`, and routine rejects |
| Entry procedure, earlier helper calls, early exit, and entry declaration and call restrictions | `entry_procedure` and entry procedure rejects |
| Mathematical, character and conversion built-ins, scalar/parallel mode propagation, responder counts and value reductions | `builtins`, `value_reductions`, and the corresponding fatal tests |
| Standard input and output, stream inquiries, files, transactional scalar reads, collective transfers, failure handling and output formatting | `scalar_streams`, `eof_and_eoln`, `files_and_append`, `collective_streams`, `collective_eof` |

The legacy suite covers projection through indexes returned by `mindex`, `maxdex`, and `nthdex` in `masked_reductions_return_values_and_row_indexes.asc`. It also exercises allocation, nested selection, and collective I/O across multiple associations.

## Specification boundaries

- Text output verifies `nan`. Checking the canonical NaN bit pattern requires observing the compiler or runtime representation because ASC has no `real` bit-reinterpretation operation.
- Reserved spellings without productions, such as `stack` and `ifany`, have no positive syntax tests. Allocation failure and host I/O errors that depend on resource exhaustion require fault injection or a documented implementation limit.
