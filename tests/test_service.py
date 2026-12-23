from __future__ import annotations

import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from pathlib import Path

from helios.db import Database
from helios.errors import ConflictError, InsufficientStockError, NotFoundError, ValidationError
from helios.service import HeliosService


class HeliosServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "helios.sqlite3"
        self.database = Database(self.db_path)
        self.service = HeliosService(self.database)
        self.service.initialize()
        self.product = self.service.add_product(
            "MED-001", "Sterile saline", category="consumable", unit="case",
            reorder_point=5, lead_time_days=4, safety_stock_days=2,
        )
        self.site = self.service.add_site("WH-01", "Central warehouse", location="North region")
        self.other_site = self.service.add_site("WH-02", "Regional warehouse")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_schema_initialization_is_idempotent(self) -> None:
        self.service.initialize()
        self.service.initialize()
        self.assertEqual(self.service.inventory(), [])

    def test_product_and_site_identifiers_are_case_insensitive(self) -> None:
        with self.assertRaises(ConflictError):
            self.service.add_product("med-001", "Duplicate SKU")
        with self.assertRaises(ConflictError):
            self.service.add_site("wh-01", "Duplicate site")

    def test_product_rejects_negative_reorder_policy(self) -> None:
        with self.assertRaises(ValidationError):
            self.service.add_product("BAD-1", "Bad product", reorder_point=-1)

    def test_receive_existing_lot_increments_quantity(self) -> None:
        first = self.service.receive_stock(self.product["id"], self.site["id"], "LOT-A", 10, expiry_date="2027-01-31")
        second = self.service.receive_stock(self.product["id"], self.site["id"], "LOT-A", 3, expiry_date="2027-01-31")
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(second["quantity"], 13)
        self.assertEqual(len(self.service.movement_history()), 2)

    def test_receive_same_lot_with_changed_expiry_is_rejected(self) -> None:
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-A", 10, expiry_date="2027-01-31")
        with self.assertRaises(ConflictError):
            self.service.receive_stock(self.product["id"], self.site["id"], "LOT-A", 2, expiry_date="2027-02-28")

    def test_receive_rejects_invalid_dates_and_quantities(self) -> None:
        with self.assertRaises(ValidationError):
            self.service.receive_stock(self.product["id"], self.site["id"], "LOT-A", 0)
        with self.assertRaises(ValidationError):
            self.service.receive_stock(self.product["id"], self.site["id"], "LOT-A", 1, expiry_date="31-12-2027")

    def test_dispense_uses_first_expiry_first_out(self) -> None:
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-LATE", 10, expiry_date="2027-06-30")
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-EARLY", 4, expiry_date="2027-01-31")
        allocations = self.service.dispense_stock(self.product["id"], self.site["id"], 7, as_of="2026-12-23")
        self.assertEqual([(item["lot_number"], item["quantity"]) for item in allocations],
                         [("LOT-EARLY", 4), ("LOT-LATE", 3)])
        quantities = {row["lot_number"]: row["quantity"] for row in self.service.inventory()}
        self.assertEqual(quantities, {"LOT-EARLY": 0, "LOT-LATE": 7})

    def test_expired_stock_is_not_dispensed(self) -> None:
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-OLD", 100, expiry_date="2026-12-22")
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-OK", 3, expiry_date="2027-01-01")
        allocations = self.service.dispense_stock(self.product["id"], self.site["id"], 3, as_of="2026-12-23")
        self.assertEqual([item["lot_number"] for item in allocations], ["LOT-OK"])
        stock = {row["lot_number"]: row for row in self.service.inventory(as_of="2026-12-23")}
        self.assertEqual(stock["LOT-OLD"]["status"], "EXPIRED")
        self.assertEqual(stock["LOT-OLD"]["quantity"], 100)

    def test_insufficient_dispense_rolls_back_without_partial_issue(self) -> None:
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-A", 4, expiry_date="2027-01-31")
        with self.assertRaises(InsufficientStockError):
            self.service.dispense_stock(self.product["id"], self.site["id"], 5)
        row = self.service.inventory()[0]
        self.assertEqual(row["quantity"], 4)
        self.assertEqual(len(self.service.movement_history()), 1)

    def test_transfer_preserves_lot_expiry_and_audit_pair(self) -> None:
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-A", 12, expiry_date="2027-03-31")
        result = self.service.transfer_stock(
            self.product["id"], self.site["id"], self.other_site["id"], 5, reference="MOVE-100"
        )
        self.assertEqual(result["quantity"], 5)
        inventory = self.service.inventory()
        source = next(row for row in inventory if row["site_code"] == "WH-01")
        destination = next(row for row in inventory if row["site_code"] == "WH-02")
        self.assertEqual((source["quantity"], destination["quantity"]), (7, 5))
        self.assertEqual(source["expiry_date"], destination["expiry_date"])
        transfers = [row for row in self.service.movement_history() if row["movement_type"].startswith("TRANSFER")]
        self.assertEqual({row["movement_type"] for row in transfers}, {"TRANSFER_IN", "TRANSFER_OUT"})
        self.assertEqual({row["reference"] for row in transfers}, {"MOVE-100"})
        transfer_ids = {row["transfer_id"] for row in transfers}
        self.assertEqual(len(transfer_ids), 1)
        self.assertTrue(next(iter(transfer_ids)).startswith("transfer-"))
        self.assertTrue(result["transfer_id"].startswith("transfer-"))

    def test_transfer_rejects_same_site_and_insufficient_stock(self) -> None:
        with self.assertRaises(ValidationError):
            self.service.transfer_stock(self.product["id"], self.site["id"], self.site["id"], 1)
        with self.assertRaises(InsufficientStockError):
            self.service.transfer_stock(self.product["id"], self.site["id"], self.other_site["id"], 1)

    def test_transfer_conflict_rolls_back_entire_multi_lot_transfer(self) -> None:
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-A", 2, expiry_date="2027-01-31")
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-B", 2, expiry_date="2027-02-28")
        self.service.receive_stock(self.product["id"], self.other_site["id"], "LOT-B", 1, expiry_date="2027-03-31")
        with self.assertRaises(ConflictError):
            self.service.transfer_stock(self.product["id"], self.site["id"], self.other_site["id"], 4)
        quantities = {(row["site_code"], row["lot_number"]): row["quantity"] for row in self.service.inventory()}
        self.assertEqual(quantities[("WH-01", "LOT-A")], 2)
        self.assertEqual(quantities[("WH-01", "LOT-B")], 2)
        self.assertEqual(quantities[("WH-02", "LOT-B")], 1)
        self.assertEqual(len(self.service.movement_history()), 3)

    def test_replenishment_uses_dispense_history_and_policy(self) -> None:
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-A", 5, expiry_date="2027-12-31")
        self.service.dispense_stock(self.product["id"], self.site["id"], 2)
        recommendations = self.service.recommendations(lookback_days=30)
        main_site = next(item for item in recommendations if item["site_code"] == "WH-01")
        self.assertEqual(main_site["available_quantity"], 3)
        self.assertEqual(main_site["recommended_order_quantity"], 3)
        self.assertEqual(main_site["average_daily_dispense"], round(2 / 30, 3))

    def test_recommendation_excludes_expired_stock(self) -> None:
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-OLD", 100, expiry_date="2020-01-01")
        recommendations = self.service.recommendations(as_of="2026-12-23")
        main_site = next(item for item in recommendations if item["site_code"] == "WH-01")
        self.assertEqual(main_site["available_quantity"], 0)
        self.assertEqual(main_site["recommended_order_quantity"], 5)

    def test_movement_ledger_rejects_updates_and_deletes(self) -> None:
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-A", 1)
        connection = self.database.connect()
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute("UPDATE stock_movements SET note = 'tampered' WHERE id = 1")
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute("DELETE FROM stock_movements WHERE id = 1")
        finally:
            connection.close()

    def test_unknown_product_or_site_is_reported(self) -> None:
        with self.assertRaises(NotFoundError):
            self.service.receive_stock(999, self.site["id"], "LOT-A", 1)
        with self.assertRaises(NotFoundError):
            self.service.receive_stock(self.product["id"], 999, "LOT-A", 1)

    def test_expiry_date_is_eligible_on_its_expiry_day(self) -> None:
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-TODAY", 2, expiry_date="2026-12-23")
        issued = self.service.dispense_stock(self.product["id"], self.site["id"], 2, as_of="2026-12-23")
        self.assertEqual(issued[0]["lot_number"], "LOT-TODAY")

    def test_undated_lots_are_used_after_dated_lots(self) -> None:
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-UNDATED", 5)
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-DATED", 2, expiry_date="2027-01-01")
        issued = self.service.dispense_stock(self.product["id"], self.site["id"], 3, as_of="2026-12-23")
        self.assertEqual([item["lot_number"] for item in issued], ["LOT-DATED", "LOT-UNDATED"])

    def test_existing_lot_quantity_cannot_overflow_sqlite_integer(self) -> None:
        self.service.receive_stock(self.product["id"], self.site["id"], "LOT-MAX", 2**63 - 1)
        with self.assertRaises(ValidationError):
            self.service.receive_stock(self.product["id"], self.site["id"], "LOT-MAX", 1)
        self.assertEqual(self.service.inventory()[0]["quantity"], 2**63 - 1)

    def test_large_and_boolean_quantities_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.service.receive_stock(self.product["id"], self.site["id"], "LOT-LARGE", 2**63)
        with self.assertRaises(ValidationError):
            self.service.receive_stock(self.product["id"], self.site["id"], "LOT-BOOL", True)

    def test_invalid_as_of_date_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.service.inventory(as_of="2026-02-30")

    def test_in_memory_database_is_rejected_explicitly(self) -> None:
        with self.assertRaises(ValueError):
            Database(":memory:")


    def test_backdated_dispense_uses_business_date_in_replenishment(self) -> None:
        self.service.receive_stock(
            self.product["id"], self.site["id"], "LOT-HIST", 10,
            expiry_date="2027-12-31", received_at="2026-12-01",
        )
        self.service.dispense_stock(
            self.product["id"], self.site["id"], 5, as_of="2026-12-01",
        )

        history = self.service.movement_history()
        self.assertEqual(history[0]["effective_date"], "2026-12-01")
        recommendation = next(
            item for item in self.service.recommendations(as_of="2026-12-01", lookback_days=30)
            if item["site_code"] == "WH-01"
        )
        self.assertEqual(recommendation["available_quantity"], 5)
        self.assertEqual(recommendation["average_daily_dispense"], round(5 / 30, 3))
        self.assertEqual(recommendation["recommended_order_quantity"], 1)

    def test_recommendations_do_not_overflow_on_large_aggregate_values(self) -> None:
        maximum = 2**63 - 1
        self.service.receive_stock(
            self.product["id"], self.site["id"], "LOT-HUGE-A", maximum,
            expiry_date="2027-12-31",
        )
        self.service.receive_stock(
            self.product["id"], self.site["id"], "LOT-HUGE-B", maximum,
            expiry_date="2027-12-31",
        )

        # Two valid lot quantities can exceed SQLite's integer SUM range.
        initial_recommendations = self.service.recommendations(as_of="2026-12-23")
        self.assertNotIn("WH-01", [item["site_code"] for item in initial_recommendations])

        # The same applies to aggregated dispense movement quantities.
        self.service.dispense_stock(
            self.product["id"], self.site["id"], maximum, as_of="2026-12-23",
        )
        self.service.dispense_stock(
            self.product["id"], self.site["id"], maximum, as_of="2026-12-23",
        )
        recommendation = next(
            item for item in self.service.recommendations(as_of="2026-12-23", lookback_days=30)
            if item["site_code"] == "WH-01"
        )
        self.assertEqual(recommendation["available_quantity"], 0)
        expected_target = 5 + ((2 * maximum * 6 + 29) // 30)
        self.assertEqual(recommendation["target_quantity"], expected_target)
        self.assertGreater(recommendation["recommended_order_quantity"], 0)

    def test_legacy_movement_ledger_migrates_to_business_dates(self) -> None:
        legacy_path = self.db_path.parent / "legacy.sqlite3"
        connection = sqlite3.connect(legacy_path)
        try:
            connection.executescript("""
                CREATE TABLE stock_movements (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    movement_type TEXT NOT NULL,
                    product_id INTEGER NOT NULL,
                    batch_id INTEGER NOT NULL,
                    site_id INTEGER NOT NULL,
                    quantity INTEGER NOT NULL,
                    reference TEXT NOT NULL DEFAULT '',
                    transfer_id TEXT,
                    note TEXT NOT NULL DEFAULT '',
                    occurred_at TEXT NOT NULL
                );
                INSERT INTO stock_movements
                    (movement_type, product_id, batch_id, site_id, quantity, occurred_at)
                VALUES ('DISPENSE', 1, 1, 1, 2, '2026-11-15T10:30:00+00:00');

                CREATE TRIGGER stock_movements_no_update
                BEFORE UPDATE ON stock_movements
                BEGIN
                    SELECT RAISE(ABORT, 'stock movement ledger is append-only');
                END;
                CREATE TRIGGER stock_movements_no_delete
                BEFORE DELETE ON stock_movements
                BEGIN
                    SELECT RAISE(ABORT, 'stock movement ledger is append-only');
                END;
            """)
            connection.commit()
        finally:
            connection.close()

        legacy_database = Database(legacy_path)
        legacy_database.initialize()
        connection = legacy_database.connect()
        try:
            migrated = connection.execute(
                "SELECT effective_date FROM stock_movements WHERE id = 1"
            ).fetchone()
            self.assertEqual(migrated["effective_date"], "2026-11-15")
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute("UPDATE stock_movements SET note = 'tampered' WHERE id = 1")
        finally:
            connection.close()

    def test_database_file_permissions_are_owner_only_on_posix(self) -> None:
        import os
        import stat

        if os.name != "posix":
            self.skipTest("POSIX file permission semantics are not available")
        mode = stat.S_IMODE(self.db_path.stat().st_mode)
        self.assertEqual(mode, 0o600)


    def test_online_backup_is_consistent_verified_and_never_overwritten(self) -> None:
        self.service.receive_stock(
            self.product["id"], self.site["id"], "LOT-BACKUP", 9,
            expiry_date="2027-12-31",
        )
        destination = self.db_path.parent / "backups" / "helios-snapshot.sqlite3"
        result = self.service.backup_database(destination)
        self.assertEqual(result["status"], "created")
        self.assertEqual(result["integrity"], "ok")
        self.assertEqual(result["foreign_key_violations"], 0)
        self.assertTrue(destination.is_file())
        import os
        import stat
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(destination.stat().st_mode), 0o600)

        backup_connection = sqlite3.connect(destination)
        try:
            quantity = backup_connection.execute(
                "SELECT quantity FROM inventory_batches WHERE lot_number = 'LOT-BACKUP'"
            ).fetchone()[0]
            self.assertEqual(quantity, 9)
            self.assertEqual(backup_connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        finally:
            backup_connection.close()

        with self.assertRaises(ConflictError):
            self.service.backup_database(destination)
        with self.assertRaises(ValidationError):
            self.service.backup_database(self.db_path)

    def test_concurrent_dispenses_cannot_oversell_inventory(self) -> None:
        self.service.receive_stock(
            self.product["id"], self.site["id"], "LOT-CONCURRENT", 10,
            expiry_date="2027-12-31",
        )
        start = Barrier(2)

        def attempt_issue() -> str:
            start.wait(timeout=5)
            try:
                self.service.dispense_stock(self.product["id"], self.site["id"], 7)
                return "issued"
            except InsufficientStockError:
                return "insufficient"

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(lambda _: attempt_issue(), range(2)))

        self.assertCountEqual(outcomes, ["issued", "insufficient"])
        remaining = next(
            item["quantity"] for item in self.service.inventory()
            if item["lot_number"] == "LOT-CONCURRENT"
        )
        self.assertEqual(remaining, 3)
        self.assertEqual(len(self.service.movement_history()), 2)


    def test_inventory_audit_is_clean_after_stock_operations(self) -> None:
        self.service.receive_stock(
            self.product["id"], self.site["id"], "LOT-AUDIT", 12,
            expiry_date="2027-12-31",
        )
        self.service.dispense_stock(self.product["id"], self.site["id"], 2)
        self.service.transfer_stock(
            self.product["id"], self.site["id"], self.other_site["id"], 3,
        )

        report = self.service.audit_inventory()
        self.assertEqual(report["status"], "clean")
        self.assertEqual(report["integrity_check"], ["ok"])
        self.assertEqual(report["foreign_key_violations"], [])
        self.assertEqual(report["batch_count"], 2)
        self.assertEqual(report["movement_count"], 4)
        self.assertEqual(report["batch_balance_mismatches"], [])
        self.assertEqual(report["batch_metadata_issues"], [])
        self.assertEqual(report["transfer_issues"], [])

    def test_inventory_audit_detects_balance_drift_and_unpaired_transfer(self) -> None:
        batch = self.service.receive_stock(
            self.product["id"], self.site["id"], "LOT-DRIFT", 10,
            expiry_date="2027-12-31",
        )
        connection = self.database.connect()
        try:
            connection.execute(
                "UPDATE inventory_batches SET quantity = quantity + 1 WHERE id = ?",
                (batch["id"],),
            )
            connection.execute(
                """INSERT INTO stock_movements
                   (movement_type, product_id, batch_id, site_id, quantity,
                    transfer_id, effective_date, occurred_at)
                   VALUES ('TRANSFER_OUT', ?, ?, ?, 1, ?, '2026-12-23', '2026-12-23T00:00:00+00:00')""",
                (self.product["id"], batch["id"], self.site["id"], "transfer-broken"),
            )
        finally:
            connection.close()

        report = self.service.audit_inventory()
        self.assertEqual(report["status"], "issues_found")
        self.assertEqual(len(report["batch_balance_mismatches"]), 1)
        self.assertEqual(report["batch_balance_mismatches"][0]["expected_quantity"], 9)
        self.assertEqual(report["batch_balance_mismatches"][0]["recorded_quantity"], 11)
        self.assertEqual(len(report["transfer_issues"]), 1)
        self.assertIn("exactly one outgoing and one incoming", report["transfer_issues"][0]["reason"])



if __name__ == "__main__":
    unittest.main()
