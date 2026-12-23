"""Command-line interface for the HELIOS inventory service."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from . import __version__
from .db import Database
from .errors import HeliosError
from .service import HeliosService


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="helios",
        description="Healthcare distribution inventory, lot traceability, and replenishment planning.",
    )
    parser.add_argument(
        "--db", default=os.environ.get("HELIOS_DB_PATH", "data/helios.db"),
        help="SQLite database path (default: HELIOS_DB_PATH or data/helios.db)",
    )
    parser.add_argument("--version", action="version", version=f"HELIOS {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("init-db", help="create or upgrade the local database schema")

    product = commands.add_parser("add-product", help="register a stock-keeping unit")
    product.add_argument("--sku", required=True)
    product.add_argument("--name", required=True)
    product.add_argument("--category", default="general")
    product.add_argument("--unit", default="each")
    product.add_argument("--reorder-point", type=int, default=0)
    product.add_argument("--lead-time-days", type=int, default=0)
    product.add_argument("--safety-stock-days", type=int, default=0)

    site = commands.add_parser("add-site", help="register a warehouse, clinic store, or distribution site")
    site.add_argument("--code", required=True)
    site.add_argument("--name", required=True)
    site.add_argument("--location", default="")

    receive = commands.add_parser("receive", help="receive stock against a supplier lot")
    receive.add_argument("--product-id", type=int, required=True)
    receive.add_argument("--site-id", type=int, required=True)
    receive.add_argument("--lot", required=True)
    receive.add_argument("--quantity", type=int, required=True)
    receive.add_argument("--expiry", default=None, help="expiry date in YYYY-MM-DD format")
    receive.add_argument("--received-at", default=None, help="business receipt date (YYYY-MM-DD)")
    receive.add_argument("--reference", default="")
    receive.add_argument("--note", default="")

    dispense = commands.add_parser("dispense", help="issue unexpired stock using FEFO allocation")
    dispense.add_argument("--product-id", type=int, required=True)
    dispense.add_argument("--site-id", type=int, required=True)
    dispense.add_argument("--quantity", type=int, required=True)
    dispense.add_argument("--reference", default="")
    dispense.add_argument("--note", default="")
    dispense.add_argument("--as-of", default=None, help="override business date (YYYY-MM-DD)")

    transfer = commands.add_parser("transfer", help="move unexpired stock between two sites")
    transfer.add_argument("--product-id", type=int, required=True)
    transfer.add_argument("--source-site-id", type=int, required=True)
    transfer.add_argument("--destination-site-id", type=int, required=True)
    transfer.add_argument("--quantity", type=int, required=True)
    transfer.add_argument("--reference", default="")
    transfer.add_argument("--as-of", default=None, help="override business date (YYYY-MM-DD)")

    inventory = commands.add_parser("inventory", help="show batch-level stock and expiry status")
    inventory.add_argument("--as-of", default=None, help="override business date (YYYY-MM-DD)")

    recommendation = commands.add_parser("recommend", help="calculate site-level replenishment suggestions")
    recommendation.add_argument("--as-of", default=None, help="override business date (YYYY-MM-DD)")
    recommendation.add_argument("--lookback-days", type=int, default=30)

    history = commands.add_parser("history", help="show the append-only stock movement ledger")
    history.add_argument("--limit", type=int, default=100)

    commands.add_parser("audit", help="verify database integrity, lot balances, and transfer pairs")

    backup = commands.add_parser("backup", help="create and verify a consistent SQLite database backup")
    backup.add_argument("--destination", required=True, help="new backup file path; existing files are not overwritten")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    exit_code = 0
    try:
        service = HeliosService(Database(Path(args.db).expanduser()))
        service.initialize()
        if args.command == "init-db":
            result = {"status": "initialized", "database": str(Path(args.db).expanduser())}
        elif args.command == "add-product":
            result = service.add_product(
                args.sku, args.name, category=args.category, unit=args.unit,
                reorder_point=args.reorder_point, lead_time_days=args.lead_time_days,
                safety_stock_days=args.safety_stock_days,
            )
        elif args.command == "add-site":
            result = service.add_site(args.code, args.name, location=args.location)
        elif args.command == "receive":
            result = service.receive_stock(
                args.product_id, args.site_id, args.lot, args.quantity,
                expiry_date=args.expiry, received_at=args.received_at,
                reference=args.reference, note=args.note,
            )
        elif args.command == "dispense":
            result = service.dispense_stock(
                args.product_id, args.site_id, args.quantity,
                reference=args.reference, note=args.note, as_of=args.as_of,
            )
        elif args.command == "transfer":
            result = service.transfer_stock(
                args.product_id, args.source_site_id, args.destination_site_id,
                args.quantity, reference=args.reference, as_of=args.as_of,
            )
        elif args.command == "inventory":
            result = service.inventory(as_of=args.as_of)
        elif args.command == "recommend":
            result = service.recommendations(as_of=args.as_of, lookback_days=args.lookback_days)
        elif args.command == "history":
            result = service.movement_history(limit=args.limit)
        elif args.command == "audit":
            result = service.audit_inventory()
            exit_code = 0 if result["status"] == "clean" else 1
        elif args.command == "backup":
            result = service.backup_database(args.destination)
        else:
            parser.error("unknown command")
            return 2
        print(json.dumps(result, indent=2, sort_keys=True))
        return exit_code
    except HeliosError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
