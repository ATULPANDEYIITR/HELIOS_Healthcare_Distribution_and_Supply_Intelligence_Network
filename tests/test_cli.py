from __future__ import annotations

import contextlib
import io
import json
import sqlite3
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


    def test_cli_accepts_backdated_receipt_date(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            database = str(Path(temporary) / "cli.db")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--db", database, "init-db"]), 0)
            product_out = io.StringIO()
            with contextlib.redirect_stdout(product_out):
                self.assertEqual(main(["--db", database, "add-product", "--sku", "MED-CLI",
                                       "--name", "Saline"]), 0)
            product_id = json.loads(product_out.getvalue())["id"]
            site_out = io.StringIO()
            with contextlib.redirect_stdout(site_out):
                self.assertEqual(main(["--db", database, "add-site", "--code", "WH-CLI",
                                       "--name", "CLI warehouse"]), 0)
            site_id = json.loads(site_out.getvalue())["id"]

            receipt_out = io.StringIO()
            with contextlib.redirect_stdout(receipt_out):
                self.assertEqual(main([
                    "--db", database, "receive",
                    "--product-id", str(product_id), "--site-id", str(site_id),
                    "--lot", "LOT-CLI", "--quantity", "4",
                    "--received-at", "2026-10-15",
                ]), 0)
            received = json.loads(receipt_out.getvalue())
            self.assertEqual(received["received_at"], "2026-10-15")


    def test_cli_creates_database_backup(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            database = str(Path(temporary) / "live.db")
            destination = str(Path(temporary) / "backups" / "live-snapshot.db")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--db", database, "init-db"]), 0)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(main(["--db", database, "backup", "--destination", destination]), 0)
            result = json.loads(output.getvalue())
            self.assertEqual(result["status"], "created")
            self.assertEqual(result["integrity"], "ok")
            self.assertTrue(Path(destination).is_file())


    def test_cli_audit_reports_clean_database(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            database = str(Path(temporary) / "audit.db")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--db", database, "init-db"]), 0)
                self.assertEqual(main([
                    "--db", database, "add-product", "--sku", "MED-AUDIT", "--name", "Audit item",
                ]), 0)
                self.assertEqual(main([
                    "--db", database, "add-site", "--code", "WH-AUDIT", "--name", "Audit warehouse",
                ]), 0)
                self.assertEqual(main([
                    "--db", database, "receive", "--product-id", "1", "--site-id", "1",
                    "--lot", "LOT-AUDIT", "--quantity", "5",
                ]), 0)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(main(["--db", database, "audit"]), 0)
            report = json.loads(output.getvalue())
            self.assertEqual(report["status"], "clean")
            self.assertEqual(report["batch_count"], 1)
            self.assertEqual(report["movement_count"], 1)




    def test_cli_audit_returns_nonzero_when_issues_are_found(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            database = str(Path(temporary) / "audit-drift.db")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--db", database, "init-db"]), 0)
                self.assertEqual(main([
                    "--db", database, "add-product", "--sku", "MED-DRIFT", "--name", "Drift item",
                ]), 0)
                self.assertEqual(main([
                    "--db", database, "add-site", "--code", "WH-DRIFT", "--name", "Drift warehouse",
                ]), 0)
                self.assertEqual(main([
                    "--db", database, "receive", "--product-id", "1", "--site-id", "1",
                    "--lot", "LOT-DRIFT", "--quantity", "5",
                ]), 0)

            connection = sqlite3.connect(database)
            try:
                connection.execute(
                    "UPDATE inventory_batches SET quantity = quantity + 1 WHERE lot_number = 'LOT-DRIFT'"
                )
                connection.commit()
            finally:
                connection.close()

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                exit_status = main(["--db", database, "audit"])
            report = json.loads(output.getvalue())
            self.assertEqual(exit_status, 1)
            self.assertEqual(report["status"], "issues_found")
            self.assertEqual(len(report["batch_balance_mismatches"]), 1)



if __name__ == "__main__":
    unittest.main()
