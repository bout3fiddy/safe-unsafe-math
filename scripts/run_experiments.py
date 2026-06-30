#!/usr/bin/env python3

import json
import shutil
import subprocess
import sys
from argparse import ArgumentParser, Namespace
from dataclasses import dataclass
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]
CONTRACTS = (
    ROOT_DIR / "contracts" / "get_p_safe_assumed.vy",
    ROOT_DIR / "contracts" / "get_p_transform.vy",
    ROOT_DIR / "contracts" / "get_p_transform.unsafe.vy",
    ROOT_DIR / "contracts" / "get_p_unsafe.vy",
)
ARTIFACT_DIR = ROOT_DIR / "artifacts" / "latest"
VYPER = ROOT_DIR / ".venv" / "bin" / "vyper"
VYPER_REPO = ROOT_DIR / ".deps" / "vyper"

OUTPUT_FORMATS = {
    "bytecode_runtime": "bytecode_runtime.hex",
    "opcodes_runtime": "opcodes_runtime.txt",
    "ir_runtime": "ir_runtime.venom",
    "cfg_runtime": "cfg_runtime.dot",
    "settings": "settings.json",
}

SAFETY_IR_NEEDLES = (
    " assert ",
    "\tassert ",
    " revert ",
    "\trevert ",
    " iszero ",
    " lt ",
    " gt ",
)


@dataclass
class CompileResult:
    contract: str
    opt_level: str
    runtime_bytes: int
    assert_count: int
    assume_count: int
    safeadd_mentions: int
    safesub_mentions: int
    overflow_guard_ops: int
    output_dir: Path


def run_checked(cmd: list[str], cwd: Path = ROOT_DIR) -> str:
    completed = subprocess.run(
        cmd,
        cwd=cwd,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if completed.returncode != 0:
        sys.stderr.write(completed.stderr)
        raise SystemExit(f"command failed: {' '.join(cmd)}")
    return completed.stdout


def require_bootstrap() -> None:
    if not VYPER.exists():
        raise SystemExit("missing .venv/bin/vyper; run scripts/bootstrap-vyper.sh first")
    if not VYPER_REPO.exists():
        raise SystemExit("missing .deps/vyper; run scripts/bootstrap-vyper.sh first")
    for contract in CONTRACTS:
        if not contract.exists():
            raise SystemExit(f"missing {contract.relative_to(ROOT_DIR)}")


def current_vyper_info() -> dict[str, str]:
    version = run_checked([str(VYPER), "--version"]).strip()
    commit = run_checked(["git", "-C", str(VYPER_REPO), "rev-parse", "HEAD"]).strip()
    commit_subject = run_checked(["git", "-C", str(VYPER_REPO), "log", "-1", "--oneline"]).strip()
    return {
        "version": version,
        "commit": commit,
        "commit_subject": commit_subject,
    }


def compile_output(contract: Path, opt_level: str, output_format: str) -> str:
    return run_checked(
        [
            str(VYPER),
            "--experimental-codegen",
            "--disable-bytecode-metadata",
            "-O",
            opt_level,
            "-f",
            output_format,
            str(contract),
        ]
    )


def runtime_size(bytecode_hex: str) -> int:
    cleaned = bytecode_hex.strip()
    if cleaned.startswith("0x"):
        cleaned = cleaned[2:]
    return len(cleaned) // 2


def count_overflow_guard_ops(ir_text: str) -> int:
    # A coarse signal for remaining checked arithmetic machinery in final Venom IR.
    guard_ops = 0
    for needle in (" assert ", "\nassert ", " revert ", "\nrevert ", "lt ", "gt ", "iszero "):
        guard_ops += ir_text.count(needle)
    return guard_ops


def safety_ir_lines(ir_text: str) -> list[str]:
    lines: list[str] = []
    for line_no, line in enumerate(ir_text.splitlines(), start=1):
        padded = f" {line.strip()} "
        if any(needle in padded for needle in SAFETY_IR_NEEDLES):
            lines.append(f"{line_no:>4}: {line}")
    return lines


def compile_contract(contract: Path, opt_level: str) -> CompileResult:
    contract_name = contract.stem
    output_dir = ARTIFACT_DIR / contract_name / f"O{opt_level}"
    output_dir.mkdir(parents=True, exist_ok=True)

    outputs: dict[str, str] = {}
    for output_format, file_name in OUTPUT_FORMATS.items():
        text = compile_output(contract, opt_level, output_format)
        outputs[output_format] = text
        (output_dir / file_name).write_text(text, encoding="utf-8")

    ir_text = outputs["ir_runtime"]
    return CompileResult(
        contract=contract_name,
        opt_level=f"O{opt_level}",
        runtime_bytes=runtime_size(outputs["bytecode_runtime"]),
        assert_count=ir_text.count(" assert ") + ir_text.count("\nassert "),
        assume_count=ir_text.count(" assume ") + ir_text.count("\nassume "),
        safeadd_mentions=ir_text.count("safeadd"),
        safesub_mentions=ir_text.count("safesub"),
        overflow_guard_ops=count_overflow_guard_ops(ir_text),
        output_dir=output_dir.relative_to(ROOT_DIR),
    )


def write_summary(vyper_info: dict[str, str], results: list[CompileResult]) -> None:
    summary = {
        "vyper": vyper_info,
        "results": [
            {
                "contract": result.contract,
                "opt_level": result.opt_level,
                "runtime_bytes": result.runtime_bytes,
                "final_ir_assert_count": result.assert_count,
                "final_ir_assume_count": result.assume_count,
                "safeadd_mentions": result.safeadd_mentions,
                "safesub_mentions": result.safesub_mentions,
                "coarse_guard_op_count": result.overflow_guard_ops,
                "output_dir": str(result.output_dir),
            }
            for result in results
        ],
    }
    (ARTIFACT_DIR / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
    )


def print_table(vyper_info: dict[str, str], results: list[CompileResult]) -> None:
    print(f"Vyper: {vyper_info['version']}")
    print(f"Commit: {vyper_info['commit_subject']}")
    print()
    print(
        "contract                         opt  bytes  asserts  assumes  safeadd  safesub  guard-ish"
    )
    print("-" * 90)
    for result in results:
        print(
            f"{result.contract:<32} "
            f"{result.opt_level:<4} "
            f"{result.runtime_bytes:>5} "
            f"{result.assert_count:>8} "
            f"{result.assume_count:>8} "
            f"{result.safeadd_mentions:>8} "
            f"{result.safesub_mentions:>8} "
            f"{result.overflow_guard_ops:>10}"
        )
    print()
    print(f"Wrote artifacts to {ARTIFACT_DIR.relative_to(ROOT_DIR)}")


def print_ir(results: list[CompileResult], full: bool) -> None:
    print()
    if full:
        print("Final Runtime IR")
        print("================")
    else:
        print("Final Runtime IR Safety Lines")
        print("=============================")
    for result in results:
        ir_path = ROOT_DIR / result.output_dir / "ir_runtime.venom"
        ir_text = ir_path.read_text(encoding="utf-8")
        print(f"\n=== {result.contract} {result.opt_level} ===")
        if full:
            print(ir_text.rstrip())
        else:
            lines = safety_ir_lines(ir_text)
            if lines:
                print("\n".join(lines))
            else:
                print("(no assert/revert/iszero/lt/gt lines found)")


def parse_args() -> Namespace:
    parser = ArgumentParser(description="Compile Vyper safe/unsafe math experiments.")
    parser.add_argument(
        "--no-print-ir",
        action="store_true",
        help="Only print the summary table; full artifacts are still written.",
    )
    parser.add_argument(
        "--print-full-ir",
        action="store_true",
        help="Print the complete final runtime Venom IR for every contract.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    require_bootstrap()
    if ARTIFACT_DIR.exists():
        shutil.rmtree(ARTIFACT_DIR)
    ARTIFACT_DIR.mkdir(parents=True)

    vyper_info = current_vyper_info()
    results: list[CompileResult] = []
    for contract in CONTRACTS:
        for opt_level in ("2", "3"):
            results.append(compile_contract(contract, opt_level))

    write_summary(vyper_info, results)
    print_table(vyper_info, results)
    if not args.no_print_ir:
        print_ir(results, full=args.print_full_ir)


if __name__ == "__main__":
    main()
