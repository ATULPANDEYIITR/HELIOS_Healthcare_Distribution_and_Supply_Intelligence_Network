"""SQLite persistence, schema migrations, and immutable audit rows."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path


SCHEMA_VERSION = 2

# Table creation is separate from indexes/triggers so legacy rows can be
# migrated before the append-only trigger is installed again.
SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL COLLATE NOCASE UNIQUE,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    unit TEXT NOT NULL DEFAULT 'each',
    reorder_point INTEGER NOT NULL DEFAULT 0 CHECK (reorder_point >= 0),
    lead_time_days INTEGER NOT NULL DEFAULT 0 CHECK (lead_time_days >= 0),
    safety_stock_days INTEGER NOT NULL DEFAULT 0 CHECK (safety_stock_days >= 0),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sites (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL COLLATE NOCASE UNIQUE,
    name TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS inventory_batches (
    id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL REFERENCES products(id),
    site_id INTEGER NOT NULL REFERENCES sites(id),
    lot_number TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    expiry_date TEXT,
    received_at TEXT NOT NULL,
    UNIQUE(product_id, site_id, lot_number),
    CHECK (expiry_date IS NULL OR (length(expiry_date) = 10 AND date(expiry_date) = expiry_date))
);

CREATE TABLE IF NOT EXISTS stock_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    movement_type TEXT NOT NULL CHECK (movement_type IN ('RECEIPT', 'DISPENSE', 'TRANSFER_IN', 'TRANSFER_OUT')),
    product_id INTEGER NOT NULL REFERENCES products(id),
    batch_id INTEGER NOT NULL REFERENCES inventory_batches(id),
    site_id INTEGER NOT NULL REFERENCES sites(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    reference TEXT NOT NULL DEFAULT '',
    transfer_id TEXT,
    note TEXT NOT NULL DEFAULT '',
    effective_date TEXT NOT NULL CHECK (
        length(effective_date) = 10 AND date(effective_date) = effective_date
    ),
    occurred_at TEXT NOT NULL
);
"""

INDEXES_AND_TRIGGERS = """
CREATE INDEX IF NOT EXISTS idx_batches_product_site_expiry
    ON inventory_batches(product_id, site_id, expiry_date, received_at);

CREATE INDEX IF NOT EXISTS idx_movements_product_site_time
    ON stock_movements(product_id, site_id, movement_type, occurred_at);

CREATE INDEX IF NOT EXISTS idx_movements_effective_date
    ON stock_movements(movement_type, effective_date, product_id, site_id);

CREATE INDEX IF NOT EXISTS idx_movements_transfer_id
    ON stock_movements(transfer_id) WHERE transfer_id IS NOT NULL;

CREATE TRIGGER IF NOT EXISTS stock_movements_no_update
BEFORE UPDATE ON stock_movements
BEGIN
    SELECT RAISE(ABORT, 'stock movement ledger is append-only');
END;

CREATE TRIGGER IF NOT EXISTS stock_movements_no_delete
BEFORE DELETE ON stock_movements
BEGIN
    SELECT RAISE(ABORT, 'stock movement ledger is append-only');
END;
"""


class Database:
    """Owns the SQLite path and creates independently managed connections."""

    def __init__(self, path: str | Path):
        raw_path = str(path)
        if raw_path == ":memory:":
            raise ValueError("HELIOS requires a file-backed SQLite database; :memory: is not supported")
        if not raw_path.strip():
            raise ValueError("database path is required")
        self.path = str(Path(raw_path).expanduser())
        Path(self.path).resolve().parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 5000")
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
            # Inventory and supplier-lot details should not be readable by
            # other local users on POSIX systems. Windows ACLs are external.
            if os.name == "posix":
                os.chmod(self.path, 0o600)
            return connection
        except Exception:
            connection.close()
            raise

    def initialize(self) -> None:
        with closing(self.connect()) as connection:
            connection.executescript(SCHEMA)
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(stock_movements)").fetchall()
            }

            if "effective_date" not in columns:
                # Backfill the business date before reinstalling the immutable
                # ledger trigger. This one-time schema migration is atomic.
                connection.execute("BEGIN IMMEDIATE")
                try:
                    connection.execute("DROP TRIGGER IF EXISTS stock_movements_no_update")
                    connection.execute("ALTER TABLE stock_movements ADD COLUMN effective_date TEXT")
                    connection.execute(
                        "UPDATE stock_movements SET effective_date = substr(occurred_at, 1, 10)"
                    )
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise

            connection.executescript(INDEXES_AND_TRIGGERS)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
