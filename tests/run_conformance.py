"""Check the ASC v0.2 source corpus through the compiler's public CLI."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parent.parent
COMPILER = ROOT / "src" / "compiler" / "ascc.py"


def run_command(command, directory, input_data=""):
    return subprocess.run(
        command, cwd=directory, input=input_data, text=True, capture_output=True,
        timeout=30, check=False,
    )


def check_case(source: Path, category: str, frontend_only: bool) -> str | None:
    with TemporaryDirectory(prefix="asc-conformance-") as temporary:
        directory = Path(temporary)
        executable = directory / "program"
        command = [sys.executable, str(COMPILER), "--target=cpu"]
        check_only = frontend_only or category == "reject"
        if check_only:
            command.append("--check")
        else:
            command.extend(["-o", str(directory / "program.ll"), "--exe", str(executable)])
        compiled = run_command([*command, str(source)], directory)

        if category == "reject":
            if compiled.returncode != 1 or not compiled.stderr.strip() or "Traceback" in compiled.stderr:
                return "expected a compiler diagnostic and exit status 1"
            diagnostic = source.with_suffix(".stderr")
            if diagnostic.is_file():
                expected = f"{source}:" + diagnostic.read_text(encoding="utf-8")
                if compiled.stdout or compiled.stderr != expected:
                    return (f"expected empty stdout and stderr {expected!r}; "
                            f"received stdout {compiled.stdout!r} and stderr {compiled.stderr!r}")
            return None
        if compiled.returncode:
            return compiled.stderr.strip() or f"compiler exited with status {compiled.returncode}"
        if check_only:
            return None

        input_path = source.with_suffix(".stdin")
        result = run_command(
            [str(executable)], directory,
            input_path.read_text(encoding="utf-8") if input_path.exists() else "",
        )
        if category == "fatal":
            diagnostic = source.with_suffix(".stderr")
            if diagnostic.is_file():
                expected = diagnostic.read_text(encoding="utf-8")
                if result.returncode != 1 or result.stdout or result.stderr != expected:
                    return (f"expected exit 1, empty stdout and stderr {expected!r}; "
                            f"received exit {result.returncode}, stdout {result.stdout!r} "
                            f"and stderr {result.stderr!r}")
                return None
            if result.returncode <= 0 or not result.stderr.strip() or "UNREACHABLE" in result.stdout:
                return "expected a runtime diagnostic, failure status, and no UNREACHABLE output"
            return None
        if result.returncode:
            return result.stderr.strip() or f"executable exited with status {result.returncode}"
        expected = source.with_suffix(".stdout").read_text(encoding="utf-8")
        actual = result.stdout
        if source.stem in {"collective_streams", "collective_eof"}:
            def normalize(output):
                lines = output.splitlines(keepends=True)
                return "".join(sorted(lines[:2]) + lines[2:])
            expected, actual = normalize(expected), normalize(actual)
        if expected != actual:
            return f"stdout differs (expected {expected!r}, received {actual!r})"
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frontend-only", action="store_true",
                        help="check accept/reject behavior without generating executables")
    parser.add_argument("--legacy", action="store_true",
                        help="check the adapted historical programs")
    args = parser.parse_args()
    color = sys.stdout.isatty() and "NO_COLOR" not in os.environ
    pass_label = "\033[32mPASS\033[0m" if color else "PASS"
    fail_label = "\033[31mFAIL\033[0m" if color else "FAIL"
    sections = {
        "run": "Programs that should compile and run",
        "fatal": "Programs that should report runtime errors",
        "reject": "Programs the compiler should reject",
        "legacy": "Adapted historical programs",
    }
    if args.frontend_only:
        sections["run"] = "Runnable programs the frontend should accept"
        sections["fatal"] = "Runtime-error programs the frontend should accept"
    if args.legacy:
        sections = {"legacy": sections["legacy"]}
    print("ASC frontend checks" if args.frontend_only else "ASC native conformance (CPU)")
    total_passed = total = 0
    for category, title in sections.items():
        print(f"\n=== {title} ({category}/) ===")
        cases = sorted((ROOT / "tests" / category).rglob("*.asc"))
        passed = 0
        for source in cases:
            try:
                error = check_case(source, category, args.frontend_only)
            except (OSError, subprocess.TimeoutExpired) as exc:
                error = str(exc)
            if error:
                print(f"{fail_label}  {source.name}")
                for line in error.splitlines():
                    print(f"      {line}")
            else:
                print(f"{pass_label}  {source.name}")
                passed += 1
        total_passed += passed
        total += len(cases)
        print(f"{category}: {passed}/{len(cases)} passed")
    status = pass_label if total_passed == total else fail_label
    print(f"\n{status}  Total: {total_passed}/{total} passed")
    return int(total_passed != total)


if __name__ == "__main__":
    raise SystemExit(main())
