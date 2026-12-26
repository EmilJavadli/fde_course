"""Entry point: read → check → summarize → write."""
import argparse
import sys
from pathlib import Path

from reader import read_journals
from summary import is_balanced, total_by_gl
from writer import write_summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize journal lines per GL account")
    parser.add_argument("input_csv", type=Path)
    parser.add_argument("output_csv", type=Path)
    args = parser.parse_args(argv)

    if not args.input_csv.exists():
        print(f"Input file not found: {args.input_csv}", file=sys.stderr)
        return 1

    lines = read_journals(args.input_csv)
    if not is_balanced(lines):
        print("Journals do not balance - no summary written", file=sys.stderr)
        return 2

    totals = total_by_gl(lines)
    write_summary(totals, args.output_csv)
    print(f"Wrote {len(totals)} GL accounts to {args.output_csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())