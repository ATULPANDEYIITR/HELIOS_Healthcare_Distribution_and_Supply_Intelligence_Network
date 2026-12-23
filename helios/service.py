"""Transactional inventory, lot traceability, and replenishment operations."""

from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterator

from .db import Database
from .errors import ConflictError, InsufficientStockError, NotFoundError, ValidationError


MAX_SQLITE_INTEGER = 9_223_372_036_854_775_807


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _text(value: str, field: str, maximum: int = 120, *, required: bool = True) -> str:
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be text")
    cleaned = value.strip()
    if required and not cleaned:
        raise ValidationError(f"{field} is required")
    if len(cleaned) > maximum:
        raise ValidationError(f"{field} must be at most {maximum} characters")
    if any(ord(character) < 32 for character in cleaned):
        raise ValidationError(f"{field} contains unsupported control characters")
    return cleaned


def _positive_integer(value: int, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValidationError(f"{field} must be a positive integer")
    if value > MAX_SQLITE_INTEGER:
        raise ValidationError(f"{field} exceeds the supported SQLite integer range")
    return value


def _nonnegative_integer(value: int, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValidationError(f"{field} must be a non-negative integer")
    if value > MAX_SQLITE_INTEGER:
        raise ValidationError(f"{field} exceeds the supported SQLite integer range")
    return value


def _date(value: str | date | None, field: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    try:
        if isinstance(value, datetime):
            raise ValueError("datetime is not accepted; provide a calendar date")
        parsed = value if isinstance(value, date) else date.fromisoformat(str(value))
    except (TypeError, ValueError) as error:
        raise ValidationError(f"{field} must be a valid ISO date (YYYY-MM-DD)") from error
    if isinstance(value, str) and parsed.isoformat() != value:
        raise ValidationError(f"{field} must use YYYY-MM-DD format")
    return parsed.isoformat()


class HeliosService:
    """Application service; each mutation is committed as one SQLite transaction."""

    def __init__(self, database: Database):
        self.database = database

    def initialize(self) -> None:
        self.database.initialize()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _require_id(connection: sqlite3.Connection, table: str, record_id: int) -> sqlite3.Row:
        if (isinstance(record_id, bool) or not isinstance(record_id, int) or
                record_id <= 0 or record_id > MAX_SQLITE_INTEGER):
            raise ValidationError(f"{table.rstrip('s')} id must be a supported positive integer")
        row = connection.execute(f"SELECT * FROM {table} WHERE id = ?", (record_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"{table.rstrip('s').capitalize()} {record_id} was not found")
        return row

    def add_product(
        self,
        sku: str,
        name: str,
        *,
        category: str = "general",
        unit: str = "each",
        reorder_point: int = 0,
        lead_time_days: int = 0,
        safety_stock_days: int = 0,
    ) -> dict:
        sku = _text(sku, "SKU", 64).upper()
        name = _text(name, "product name", 120)
        category = _text(category, "category", 80)
        unit = _text(unit, "unit", 24)
        reorder_point = _nonnegative_integer(reorder_point, "reorder point")
        lead_time_days = _nonnegative_integer(lead_time_days, "lead time")
        safety_stock_days = _nonnegative_integer(safety_stock_days, "safety stock days")
        with self._transaction() as connection:
            try:
                cursor = connection.execute(
                    """INSERT INTO products
                    (sku, name, category, unit, reorder_point, lead_time_days, safety_stock_days, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (sku, name, category, unit, reorder_point, lead_time_days, safety_stock_days, _now()),
                )
            except sqlite3.IntegrityError as error:
                raise ConflictError(f"Product SKU '{sku}' already exists or violates a database constraint") from error
            return dict(connection.execute("SELECT * FROM products WHERE id = ?", (cursor.lastrowid,)).fetchone())

    def add_site(self, code: str, name: str, *, location: str = "") -> dict:
        code = _text(code, "site code", 48).upper()
        name = _text(name, "site name", 120)
        location = _text(location, "site location", 160, required=False)
        with self._transaction() as connection:
            try:
                cursor = connection.execute(
                    "INSERT INTO sites(code, name, location, created_at) VALUES (?, ?, ?, ?)",
                    (code, name, location, _now()),
                )
            except sqlite3.IntegrityError as error:
                raise ConflictError(f"Site code '{code}' already exists or violates a database constraint") from error
            return dict(connection.execute("SELECT * FROM sites WHERE id = ?", (cursor.lastrowid,)).fetchone())

    def receive_stock(
        self,
        product_id: int,
        site_id: int,
        lot_number: str,
        quantity: int,
        *,
        expiry_date: str | date | None = None,
        reference: str = "",
        note: str = "",
        received_at: str | date | None = None,
    ) -> dict:
        quantity = _positive_integer(quantity, "quantity")
        lot_number = _text(lot_number, "lot number", 80)
        expiry = _date(expiry_date, "expiry date", optional=True)
        received_day = _date(received_at, "received date") if received_at is not None else _today()
        reference = _text(reference, "reference", 120, required=False)
        note = _text(note, "note", 500, required=False)
        with self._transaction() as connection:
            self._require_id(connection, "products", product_id)
            self._require_id(connection, "sites", site_id)
            batch = connection.execute(
                "SELECT * FROM inventory_batches WHERE product_id = ? AND site_id = ? AND lot_number = ?",
                (product_id, site_id, lot_number),
            ).fetchone()
            if batch and batch["expiry_date"] != expiry:
                raise ConflictError("The same lot cannot be received with a different expiry date")
            if batch:
                if batch["quantity"] > MAX_SQLITE_INTEGER - quantity:
                    raise ValidationError("resulting lot quantity exceeds the supported SQLite integer range")
                batch_id = batch["id"]
                connection.execute(
                    "UPDATE inventory_batches SET quantity = quantity + ? WHERE id = ?",
                    (quantity, batch_id),
                )
            else:
                cursor = connection.execute(
                    """INSERT INTO inventory_batches
                    (product_id, site_id, lot_number, quantity, expiry_date, received_at)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                    (product_id, site_id, lot_number, quantity, expiry, received_day),
                )
                batch_id = cursor.lastrowid
            connection.execute(
                """INSERT INTO stock_movements
                (movement_type, product_id, batch_id, site_id, quantity, reference, note, effective_date, occurred_at)
                VALUES ('RECEIPT', ?, ?, ?, ?, ?, ?, ?, ?)""",
                (product_id, batch_id, site_id, quantity, reference, note, received_day, _now()),
            )
            return dict(connection.execute("SELECT * FROM inventory_batches WHERE id = ?", (batch_id,)).fetchone())

    @staticmethod
    def _allocatable_batches(
        connection: sqlite3.Connection, product_id: int, site_id: int, as_of: str
    ) -> list[sqlite3.Row]:
        return connection.execute(
            """SELECT * FROM inventory_batches
            WHERE product_id = ? AND site_id = ? AND quantity > 0
              AND (expiry_date IS NULL OR expiry_date >= ?)
            ORDER BY CASE WHEN expiry_date IS NULL THEN 1 ELSE 0 END,
                     expiry_date ASC, received_at ASC, lot_number ASC""",
            (product_id, site_id, as_of),
        ).fetchall()

    @staticmethod
    def _plan_allocation(batches: list[sqlite3.Row], quantity: int) -> list[tuple[sqlite3.Row, int]]:
        remaining = quantity
        allocation: list[tuple[sqlite3.Row, int]] = []
        for batch in batches:
            taken = min(batch["quantity"], remaining)
            if taken:
                allocation.append((batch, taken))
                remaining -= taken
            if remaining == 0:
                return allocation
        raise InsufficientStockError(f"Insufficient unexpired stock: short by {remaining} unit(s)")

    def dispense_stock(
        self,
        product_id: int,
        site_id: int,
        quantity: int,
        *,
        reference: str = "",
        note: str = "",
        as_of: str | date | None = None,
    ) -> list[dict]:
        quantity = _positive_integer(quantity, "quantity")
        day = _date(as_of, "as-of date") if as_of is not None else _today()
        reference = _text(reference, "reference", 120, required=False)
        note = _text(note, "note", 500, required=False)
        with self._transaction() as connection:
            self._require_id(connection, "products", product_id)
            self._require_id(connection, "sites", site_id)
            batches = self._allocatable_batches(connection, product_id, site_id, day)
            allocation = self._plan_allocation(batches, quantity)
            result = []
            for batch, taken in allocation:
                connection.execute("UPDATE inventory_batches SET quantity = quantity - ? WHERE id = ?", (taken, batch["id"]))
                connection.execute(
                    """INSERT INTO stock_movements
                    (movement_type, product_id, batch_id, site_id, quantity, reference, note, effective_date, occurred_at)
                    VALUES ('DISPENSE', ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (product_id, batch["id"], site_id, taken, reference, note, day, _now()),
                )
                result.append({"lot_number": batch["lot_number"], "quantity": taken, "batch_id": batch["id"]})
            return result

    def transfer_stock(
        self,
        product_id: int,
        source_site_id: int,
        destination_site_id: int,
        quantity: int,
        *,
        reference: str = "",
        as_of: str | date | None = None,
    ) -> dict:
        quantity = _positive_integer(quantity, "quantity")
        if source_site_id == destination_site_id:
            raise ValidationError("source and destination sites must be different")
        day = _date(as_of, "as-of date") if as_of is not None else _today()
        reference = _text(reference, "reference", 120, required=False)
        transfer_id = f"transfer-{uuid.uuid4().hex}"
        with self._transaction() as connection:
            self._require_id(connection, "products", product_id)
            self._require_id(connection, "sites", source_site_id)
            self._require_id(connection, "sites", destination_site_id)
            batches = self._allocatable_batches(connection, product_id, source_site_id, day)
            allocation = self._plan_allocation(batches, quantity)
            moved = []
            for source_batch, taken in allocation:
                destination_batch = connection.execute(
                    """SELECT * FROM inventory_batches
                    WHERE product_id = ? AND site_id = ? AND lot_number = ?""",
                    (product_id, destination_site_id, source_batch["lot_number"]),
                ).fetchone()
                if destination_batch and destination_batch["expiry_date"] != source_batch["expiry_date"]:
                    raise ConflictError("Destination contains the same lot with a different expiry date")
                if destination_batch and destination_batch["quantity"] > MAX_SQLITE_INTEGER - taken:
                    raise ValidationError("destination lot quantity exceeds the supported SQLite integer range")
                connection.execute(
                    "UPDATE inventory_batches SET quantity = quantity - ? WHERE id = ?",
                    (taken, source_batch["id"]),
                )
                if destination_batch:
                    destination_batch_id = destination_batch["id"]
                    connection.execute(
                        "UPDATE inventory_batches SET quantity = quantity + ? WHERE id = ?",
                        (taken, destination_batch_id),
                    )
                else:
                    cursor = connection.execute(
                        """INSERT INTO inventory_batches
                        (product_id, site_id, lot_number, quantity, expiry_date, received_at)
                        VALUES (?, ?, ?, ?, ?, ?)""",
                        (product_id, destination_site_id, source_batch["lot_number"], taken,
                         source_batch["expiry_date"], source_batch["received_at"]),
                    )
                    destination_batch_id = cursor.lastrowid
                for movement_type, batch_id, site_id in (
                    ("TRANSFER_OUT", source_batch["id"], source_site_id),
                    ("TRANSFER_IN", destination_batch_id, destination_site_id),
                ):
                    connection.execute(
                        """INSERT INTO stock_movements
                        (movement_type, product_id, batch_id, site_id, quantity, reference, transfer_id, effective_date, occurred_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (movement_type, product_id, batch_id, site_id, taken, reference, transfer_id, day, _now()),
                    )
                moved.append({"lot_number": source_batch["lot_number"], "quantity": taken})
            return {"reference": reference, "transfer_id": transfer_id, "quantity": quantity, "lots": moved}

    def inventory(self, *, as_of: str | date | None = None) -> list[dict]:
        day = _date(as_of, "as-of date") if as_of is not None else _today()
        with closing(self.database.connect()) as connection:
            rows = connection.execute(
                """SELECT b.id AS batch_id, p.sku, p.name AS product_name, p.unit,
                          s.code AS site_code, s.name AS site_name, b.lot_number,
                          b.quantity, b.expiry_date, b.received_at
                   FROM inventory_batches b
                   JOIN products p ON p.id = b.product_id
                   JOIN sites s ON s.id = b.site_id
                   ORDER BY p.sku, s.code,
                     CASE WHEN b.expiry_date IS NULL THEN 1 ELSE 0 END,
                     b.expiry_date, b.received_at, b.lot_number"""
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            if item["quantity"] == 0:
                item["status"] = "DEPLETED"
            elif item["expiry_date"] is not None and item["expiry_date"] < day:
                item["status"] = "EXPIRED"
            else:
                item["status"] = "AVAILABLE"
            result.append(item)
        return result

    def recommendations(self, *, as_of: str | date | None = None, lookback_days: int = 30) -> list[dict]:
        day = date.fromisoformat(_date(as_of, "as-of date") if as_of is not None else _today())
        lookback_days = _positive_integer(lookback_days, "lookback days")
        start = date.fromordinal(max(1, day.toordinal() - lookback_days + 1)).isoformat()
        day_string = day.isoformat()

        # Load each source once and aggregate with Python integers. SQLite SUM()
        # can overflow when individually valid lot or movement quantities exceed
        # the signed 64-bit range in aggregate.
        with closing(self.database.connect()) as connection:
            pairs = connection.execute(
                """SELECT p.id AS product_id, p.sku, p.name AS product_name, p.unit,
                          p.reorder_point, p.lead_time_days, p.safety_stock_days,
                          s.id AS site_id, s.code AS site_code, s.name AS site_name
                   FROM products p CROSS JOIN sites s ORDER BY p.sku, s.code"""
            ).fetchall()

            available_by_pair: dict[tuple[int, int], int] = {}
            batch_rows = connection.execute(
                """SELECT product_id, site_id, quantity
                   FROM inventory_batches
                   WHERE quantity > 0 AND (expiry_date IS NULL OR expiry_date >= ?)""",
                (day_string,),
            ).fetchall()
            for row in batch_rows:
                key = (row["product_id"], row["site_id"])
                available_by_pair[key] = available_by_pair.get(key, 0) + row["quantity"]

            consumed_by_pair: dict[tuple[int, int], int] = {}
            movement_rows = connection.execute(
                """SELECT product_id, site_id, quantity
                   FROM stock_movements
                   WHERE movement_type = 'DISPENSE'
                     AND effective_date >= ? AND effective_date <= ?""",
                (start, day_string),
            ).fetchall()
            for row in movement_rows:
                key = (row["product_id"], row["site_id"])
                consumed_by_pair[key] = consumed_by_pair.get(key, 0) + row["quantity"]

        result = []
        for pair in pairs:
            key = (pair["product_id"], pair["site_id"])
            available = available_by_pair.get(key, 0)
            consumed = consumed_by_pair.get(key, 0)
            average_daily = round(consumed / lookback_days, 3)
            coverage_days = pair["lead_time_days"] + pair["safety_stock_days"]
            projected_usage = (consumed * coverage_days + lookback_days - 1) // lookback_days
            target = pair["reorder_point"] + projected_usage

            if available <= pair["reorder_point"]:
                result.append({
                    "sku": pair["sku"], "product_name": pair["product_name"],
                    "unit": pair["unit"], "site_code": pair["site_code"],
                    "site_name": pair["site_name"], "available_quantity": available,
                    "reorder_point": pair["reorder_point"],
                    "average_daily_dispense": average_daily,
                    "lead_time_days": pair["lead_time_days"],
                    "safety_stock_days": pair["safety_stock_days"],
                    "target_quantity": target,
                    "recommended_order_quantity": max(0, target - available),
                })
        return result


    def audit_inventory(self) -> dict:
        """Check database integrity, lot balances, movement links, and transfer pairs."""
        with closing(self.database.connect()) as connection:
            integrity_results = [
                row[0] for row in connection.execute("PRAGMA integrity_check").fetchall()
            ]
            foreign_key_violations = [
                dict(row) for row in connection.execute("PRAGMA foreign_key_check").fetchall()
            ]
            batch_rows = connection.execute(
                """SELECT id, product_id, site_id, lot_number, quantity
                   FROM inventory_batches ORDER BY id"""
            ).fetchall()
            movement_rows = connection.execute(
                """SELECT m.id, m.movement_type, m.product_id, m.batch_id, m.site_id,
                          m.quantity, m.transfer_id, b.product_id AS batch_product_id,
                          b.site_id AS batch_site_id, b.lot_number
                   FROM stock_movements m
                   LEFT JOIN inventory_batches b ON b.id = m.batch_id
                   ORDER BY m.id"""
            ).fetchall()

        batches = {row["id"]: dict(row) for row in batch_rows}
        expected_balances = {batch_id: 0 for batch_id in batches}
        seen_movements: set[int] = set()
        batch_metadata_issues: list[dict] = []
        transfer_pairs: dict[tuple[str, int, str], dict[str, list[dict]]] = {}
        transfer_issues: list[dict] = []

        for row in movement_rows:
            movement = dict(row)
            batch_id = movement["batch_id"]
            if batch_id not in batches:
                batch_metadata_issues.append({
                    "movement_id": movement["id"],
                    "reason": "movement references a missing inventory batch",
                })
            else:
                seen_movements.add(batch_id)
                if (
                    movement["product_id"] != movement["batch_product_id"]
                    or movement["site_id"] != movement["batch_site_id"]
                ):
                    batch_metadata_issues.append({
                        "movement_id": movement["id"],
                        "batch_id": batch_id,
                        "reason": "movement product or site does not match its batch",
                    })
                direction = {
                    "RECEIPT": 1,
                    "TRANSFER_IN": 1,
                    "DISPENSE": -1,
                    "TRANSFER_OUT": -1,
                }[movement["movement_type"]]
                expected_balances[batch_id] += direction * movement["quantity"]

            movement_type = movement["movement_type"]
            transfer_id = movement["transfer_id"]
            if movement_type in ("TRANSFER_OUT", "TRANSFER_IN"):
                if not transfer_id:
                    transfer_issues.append({
                        "movement_id": movement["id"],
                        "reason": "transfer movement is missing its transfer ID",
                    })
                else:
                    key = (transfer_id, movement["product_id"], movement["lot_number"] or "")
                    group = transfer_pairs.setdefault(key, {"out": [], "in": []})
                    group["out" if movement_type == "TRANSFER_OUT" else "in"].append(movement)
            elif transfer_id is not None:
                transfer_issues.append({
                    "movement_id": movement["id"],
                    "reason": "non-transfer movement contains a transfer ID",
                })

        for batch_id in batches:
            if batch_id not in seen_movements:
                batch_metadata_issues.append({
                    "batch_id": batch_id,
                    "reason": "inventory batch has no stock movement history",
                })

        balance_mismatches = []
        for batch_id, batch in batches.items():
            expected = expected_balances[batch_id]
            recorded = batch["quantity"]
            if expected != recorded:
                balance_mismatches.append({
                    "batch_id": batch_id,
                    "lot_number": batch["lot_number"],
                    "expected_quantity": expected,
                    "recorded_quantity": recorded,
                })

        for (transfer_id, product_id, lot_number), group in transfer_pairs.items():
            outgoing = group["out"]
            incoming = group["in"]
            if len(outgoing) != 1 or len(incoming) != 1:
                transfer_issues.append({
                    "transfer_id": transfer_id,
                    "product_id": product_id,
                    "lot_number": lot_number,
                    "outgoing_rows": len(outgoing),
                    "incoming_rows": len(incoming),
                    "reason": "transfer must have exactly one outgoing and one incoming row per lot",
                })
                continue
            source = outgoing[0]
            destination = incoming[0]
            if source["quantity"] != destination["quantity"]:
                transfer_issues.append({
                    "transfer_id": transfer_id,
                    "product_id": product_id,
                    "lot_number": lot_number,
                    "reason": "transfer quantities do not match",
                })
            if source["site_id"] == destination["site_id"]:
                transfer_issues.append({
                    "transfer_id": transfer_id,
                    "product_id": product_id,
                    "lot_number": lot_number,
                    "reason": "transfer source and destination sites are identical",
                })

        clean = (
            integrity_results == ["ok"]
            and not foreign_key_violations
            and not balance_mismatches
            and not batch_metadata_issues
            and not transfer_issues
        )
        return {
            "status": "clean" if clean else "issues_found",
            "integrity_check": integrity_results,
            "foreign_key_violations": foreign_key_violations,
            "batch_count": len(batches),
            "movement_count": len(movement_rows),
            "batch_balance_mismatches": balance_mismatches,
            "batch_metadata_issues": batch_metadata_issues,
            "transfer_issues": transfer_issues,
        }

    def backup_database(self, destination: str | Path) -> dict:
        """Create a non-overwriting, integrity-checked SQLite online backup."""
        if not isinstance(destination, (str, Path)):
            raise ValidationError("backup destination must be a filesystem path")
        destination_text = str(destination).strip()
        if not destination_text or any(ord(character) < 32 for character in destination_text):
            raise ValidationError("backup destination must be a valid filesystem path")

        destination_path = Path(destination_text).expanduser().resolve()
        source_path = Path(self.database.path).expanduser().resolve()
        if destination_path == source_path:
            raise ValidationError("backup destination must differ from the live database path")
        try:
            if destination_path.exists() and os.path.samefile(destination_path, source_path):
                raise ValidationError("backup destination must not refer to the live database file")
        except OSError:
            # A broken symlink or inaccessible existing path will be rejected
            # by the exclusive destination creation below.
            pass

        destination_path.parent.mkdir(parents=True, exist_ok=True)
        created = False
        target: sqlite3.Connection | None = None
        try:
            # Exclusive creation prevents accidental replacement of a prior backup.
            try:
                if os.name == "posix":
                    descriptor = os.open(
                        destination_path,
                        os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                        0o600,
                    )
                    created = True
                    os.close(descriptor)
                else:
                    with destination_path.open("xb"):
                        created = True
            except FileExistsError as error:
                raise ConflictError("backup destination already exists; choose a new path") from error

            target = sqlite3.connect(str(destination_path), timeout=5.0)
            with closing(self.database.connect()) as source:
                source.backup(target, pages=256, sleep=0.01)

            target.execute("PRAGMA foreign_keys = ON")
            integrity = target.execute("PRAGMA integrity_check").fetchone()[0]
            foreign_key_violations = target.execute("PRAGMA foreign_key_check").fetchall()
            target.commit()
            if integrity != "ok" or foreign_key_violations:
                raise ValidationError(
                    "backup verification failed: "
                    f"integrity={integrity!r}, foreign_key_violations={len(foreign_key_violations)}"
                )
            target.close()
            target = None

            if os.name == "posix":
                os.chmod(destination_path, 0o600)
            return {
                "status": "created",
                "path": str(destination_path),
                "integrity": "ok",
                "foreign_key_violations": 0,
            }
        except Exception:
            if target is not None:
                target.close()
            if created:
                destination_path.unlink(missing_ok=True)
            raise

    def movement_history(self, *, limit: int = 100) -> list[dict]:
        limit = _positive_integer(limit, "limit")
        if limit > 1000:
            raise ValidationError("limit must not exceed 1000")
        with closing(self.database.connect()) as connection:
            rows = connection.execute(
                """SELECT m.id, m.movement_type, p.sku, s.code AS site_code,
                          b.lot_number, m.quantity, m.reference, m.transfer_id, m.note,
                          m.effective_date, m.occurred_at
                   FROM stock_movements m
                   JOIN products p ON p.id = m.product_id
                   JOIN sites s ON s.id = m.site_id
                   JOIN inventory_batches b ON b.id = m.batch_id
                   ORDER BY m.id DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]
