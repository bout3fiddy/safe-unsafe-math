import argparse
from pathlib import Path

from safe_unsafe_math.transform import transform_file


def main() -> None:
    args = parse_args()
    source = args.source
    output = args.output or source.with_suffix(".unsafe.vy")
    output.write_text(transform_file(source), encoding="utf-8")
    print(output)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="safe-unsafe-math",
        description="Generate a Vyper source file with proven safe math rewritten to unsafe math.",
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    return parser.parse_args()
