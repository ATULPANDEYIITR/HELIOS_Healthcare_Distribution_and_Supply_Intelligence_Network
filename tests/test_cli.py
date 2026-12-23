from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from helios.cli import main


class CliTests(unittest.TestCase):
    def test_cli_initialization_and_inventory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            database = str(Path(temporary) / "cli.db")
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(main(["--db", database, "init-db"]), 0)
            self.assertEqual(json.loads(stdout.getvalue())["status"], "initialized")
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(main(["--db", database, "inventory"]), 0)
            self.assertEqual(json.loads(stdout.getvalue()), [])

    def test_cli_reports_invalid_database_path_with_nonzero_status(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = main(["--db", ":memory:", "init-db"])
        self.assertEqual(code, 2)
        self.assertIn("file-backed SQLite database", stderr.getvalue())

    def test_cli_reports_domain_errors_with_nonzero_status(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = main(["--db", str(Path(temporary) / "cli.db"), "receive", "--product-id", "1",
                             "--site-id", "1", "--lot", "LOT", "--quantity", "1"])
            self.assertEqual(code, 2)
            self.assertIn("was not found", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
