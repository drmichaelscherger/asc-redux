#!/usr/bin/env python3
"""Command-line driver for the ASC compiler."""

import sys

if sys.version_info < (3, 10):
    print(
        "ascc: Python 3.10 or later is required "
        f"(found Python {sys.version.split()[0]}). "
        "Run ascc with a newer Python interpreter.",
        file=sys.stderr,
    )
    sys.exit(1)

import argparse
import subprocess
from pathlib import Path
from pprint import pprint

import ast_nodes as ast
from parallel_codegen import ParallelEmitter
from parser import parse_compilation_unit
from scalar_codegen import ScalarEmitter
from semantic import SemanticResult, analyze


class ShowVersion(argparse.Action):
    """Report the distribution, component, language, and Clang versions."""

    def __call__(self, parser, namespace, values, option_string=None):
        compiler_dir = Path(__file__).resolve().parent
        distribution_version = (compiler_dir.parents[1] / "VERSION").read_text(encoding="utf-8").strip()
        compiler_version = (compiler_dir / "VERSION").read_text(encoding="utf-8").strip()
        runtime_version = (compiler_dir.parent / "runtime" / "VERSION").read_text(encoding="utf-8").strip()

        try:
            result = subprocess.run(
                ["clang", "--version"],
                capture_output=True,
                text=True,
                check=True,
            )
            clang_version = next(
                (line.strip() for line in result.stdout.splitlines() if line.strip()),
                "version unavailable",
            )
        except FileNotFoundError:
            clang_version = "not found"
        except (OSError, subprocess.CalledProcessError):
            clang_version = "version unavailable"

        print(
            f"ASC Redux distribution version {distribution_version}\n"
            f"ASC Redux compiler version {compiler_version}\n"
            "ASC Redux language specification: v0.1\n"
            f"ASC CPU runtime (source): {runtime_version}\n"
            f"Clang (from PATH): {clang_version}"
        )
        parser.exit()


def emit_program(unit: SemanticResult, *, target: str, output: Path, executable: Path) -> None:
    """Emit LLVM IR and link it against the selected runtime."""
    uses_association = any(
        isinstance(declaration, ast.AssociationDeclaration)
        for routine in unit.unit.units
        for declaration in routine.declarations
    )
    emitter = ParallelEmitter if uses_association else ScalarEmitter
    ir = emitter(unit).emit()
    runtime = Path(__file__).resolve().parent.parent / "runtime"
    subprocess.run(["make", "-s", "-C", str(runtime), "all"], check=True)
    output.write_text(ir, encoding="utf-8")
    subprocess.run([
        "clang", "-Wno-override-module", "-x", "ir", str(output.resolve()),
        "-x", "none", str(runtime / "lib" / f"libasc_{target}.a"),
        "-lm", "-o", str(executable.resolve()),
    ], check=True)


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description="ASC Redux Compiler")
    cli.add_argument(
        "-v", "--version",
        action=ShowVersion,
        nargs=0,
        help="show distribution, compiler, language, runtime, and Clang versions",
    )
    cli.add_argument("source_file", nargs="?", type=Path, help="ASC source file")
    cli.add_argument("--target", default="cpu", choices=["cpu"], help="execution target")
    cli.add_argument("--output", "-o", type=Path, default=Path("a.ll"), help="LLVM IR output path")
    cli.add_argument("--exe", type=Path, default=Path("a.out"), help="executable output path")
    front_end = cli.add_mutually_exclusive_group()
    front_end.add_argument("--check", action="store_true", help="check lexical, syntax, and semantic rules")
    front_end.add_argument("--dump-ast", action="store_true", help="print the parsed compilation unit")
    args = cli.parse_args(argv)
    if args.source_file is None:
        print(f"{cli.prog}: error: no input files", file=sys.stderr)
        return 1

    try:
        unit = parse_compilation_unit(args.source_file.read_bytes())
    except (OSError, SyntaxError) as error:
        print(f"{args.source_file}: {error}", file=sys.stderr)
        return 1

    if args.dump_ast:
        pprint(unit)
        return 0
    try:
        checked = analyze(unit)
    except SyntaxError as error:
        print(f"{args.source_file}: {error}", file=sys.stderr)
        return 1

    if args.check:
        return 0

    try:
        emit_program(checked, target=args.target, output=args.output, executable=args.exe)
    except (NotImplementedError, OSError, subprocess.CalledProcessError) as error:
        print(f"{cli.prog}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
