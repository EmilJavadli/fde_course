"""INTEGRATION tests: reader + summary + writer + cli together, with real files."""
import csv
import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from cli import main

BALANCED_ROWS = [
    ["doc_id", "gl_account", "amount"],
    ["1", "0000110000", "100.10"],
    ["1", "0000310000", "-100.10"],
    ["2", "0000110000", "50.00"],
    ["2", "0000620000", "-50.00"],
]


class TestCliIntegration(unittest.TestCase):
    # ---------- helpers (ready to use) ----------
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.input_csv = self.tmp / "journals.csv"
        self.output_csv = self.tmp / "out" / "summary.csv"

    def write_input(self, rows):
        with open(self.input_csv, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(rows)

    def read_output(self):
        with open(self.output_csv, newline="", encoding="utf-8") as f:
            return list(csv.reader(f))

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    # ---------- your tasks ----------
    def test_task1_happy_path_writes_summary(self):
        # TODO: write BALANCED_ROWS, run the CLI
        #       check: exit code 0, the output CSV content (header + 3 GL rows, sorted),
        #       and that stdout mentions "Wrote 3 GL accounts"
        self.write_input(BALANCED_ROWS)

        code, out, _ = self.run_cli(self.input_csv, self.output_csv)

        self.assertEqual(code, 0)
        self.assertEqual(self.read_output(), [
            ["gl_account", "total"],
            ["0000110000", "150.10"],
            ["0000310000", "-100.10"],
            ["0000620000", "-50.00"],
        ])
        self.assertIn("Wrote 3 GL accounts", out)

    def test_task2_missing_input_returns_1(self):
        # TODO: run the CLI on a file that doesn't exist
        #       check: exit code 1, "not found" in stderr, and NO output file
        ...

    def test_task3_unbalanced_returns_2_and_writes_nothing(self):
        # TODO: copy BALANCED_ROWS, change one amount so it doesn't balance
        #       check: exit code 2, "do not balance" in stderr, and NO output file
        ...

    def test_task4_creates_missing_output_folder(self):
        # TODO: use an output path inside folders that don't exist yet (e.g. tmp/a/b/summary.csv)
        #       check: exit code 0 and the file exists
        ...

    def test_task5_keeps_leading_zeros(self):
        # TODO: run the CLI, then check every GL account in the output is still 10 characters
        ...

    def test_task7_real_command_line(self):
        # TODO (harder): run cli.py as a real separate program with subprocess.run
        #       using sys.executable, capture_output=True, text=True, timeout=30
        #       check: returncode 0 and the output file exists
        ...


if __name__ == "__main__":
    unittest.main()