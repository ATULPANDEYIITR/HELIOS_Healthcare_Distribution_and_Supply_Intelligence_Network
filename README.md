# HELIOS | Healthcare Distribution and Supply Intelligence Network

HELIOS is a local-first inventory and replenishment tool for healthcare distribution operations. It tracks products, storage sites, supplier lots, expiry dates, stock movements, and site-level reorder recommendations. Its stock issue and transfer rule is first-expiry-first-out (FEFO): the earliest-expiring eligible lot is allocated first, and expired stock is never issued.

The repository contains a dependency-free Python command-line application backed by SQLite, plus a C++17 FEFO reference allocator. The Python service is the source of truth for inventory persistence and the append-only stock movement ledger.

## Scope and safety

HELIOS is an inventory operations tool, not a clinical application. Do not enter patient names, patient identifiers, clinical notes, prescriptions, or other protected health information. HELIOS does not provide diagnosis, treatment recommendations, regulatory certification, supplier verification, or live integration with ERP, hospital, or government systems. Validate local operating procedures and regulatory obligations before production use.

## Features

- Register products and sites with case-insensitive unique identifiers.
- Track stock by product, site, lot number, quantity, receipt date, and optional expiry date.
- Receive supplier lots and record every receipt as a stock movement.
- Dispense and transfer stock atomically using FEFO allocation.
- Exclude expired lots from issue and transfer operations.
- Preserve lot and expiry identity across site transfers.
- Pair each transfer-out and transfer-in event with a generated unique transfer ID.
- Protect the movement ledger from updates and deletes through SQLite triggers.
- Audit database integrity, foreign keys, lot balances, and paired transfer events.
- Report available, expired, and depleted stock.
- Calculate site-level reorder suggestions using stock, reorder points, recent dispense history, lead time, and safety stock.
- Emit JSON for scripting and later integration.
- Run a C++17 reference implementation of the FEFO allocation rule.

## Requirements

- Python 3.11 or newer. Runtime uses the standard library only.
- CMake 3.20 or newer and a C++17 compiler for the native reference executable and tests.
- Docker is optional.

## Quick start

Run these commands from the repository root:

~~~powershell
python -m helios --db data/helios.db init-db
python -m helios --db data/helios.db add-product --sku MED-001 --name "Sterile saline" --category consumable --unit case --reorder-point 20 --lead-time-days 7 --safety-stock-days 3
python -m helios --db data/helios.db add-site --code WH-01 --name "Central warehouse" --location "North region"
python -m helios --db data/helios.db receive --product-id 1 --site-id 1 --lot LOT-2027-01 --quantity 100 --expiry 2027-01-31 --received-at 2026-12-23 --reference PO-1001
python -m helios --db data/helios.db inventory
python -m helios --db data/helios.db dispense --product-id 1 --site-id 1 --quantity 12 --reference ISSUE-1001
python -m helios --db data/helios.db recommend --lookback-days 30
python -m helios --db data/helios.db history --limit 100
python -m helios --db data/helios.db backup --destination backups/helios-snapshot.db
~~~

Each command prints JSON. The add-product and add-site commands return database IDs; use those IDs for receiving, dispensing, and transferring stock. The first command creates the local database and schema. The database file is excluded from Git.

The compatibility entry point is also supported:

~~~powershell
python main.py --db data/helios.db inventory
~~~

Install the package to use the console command:

~~~powershell
python -m pip install .
helios --db data/helios.db inventory
~~~

## Command reference

| Command | Purpose |
|---|---|
| init-db | Create or initialize the local SQLite schema |
| add-product | Register a stock-keeping unit and reorder policy |
| add-site | Register a warehouse or distribution location |
| receive | Receive a supplier lot and add a receipt event |
| dispense | Issue an exact quantity using FEFO |
| transfer | Move a quantity between two sites with paired audit events |
| inventory | Show lot-level quantity and expiry status |
| recommend | Calculate reorder suggestions for product/site pairs |
| history | Show the append-only stock movement ledger |
| backup | Create and verify a consistent SQLite database snapshot |
| audit | Reconcile current lot balances against the movement ledger and check transfer pairs |

Use --help after any command for its options. The global --db argument can be supplied before the subcommand. HELIOS_DB_PATH provides the default database path.

## Stock operations

### Receive a supplier lot

~~~powershell
python -m helios --db data/helios.db receive --product-id 1 --site-id 1 --lot LOT-2027-01 --quantity 100 --expiry 2027-01-31 --reference PO-1001 --note "Sealed cartons"
~~~

Re-receiving the same product/site/lot increments its quantity and adds a receipt ledger row. The expiry date cannot be changed for an existing lot identity. Use --received-at YYYY-MM-DD to record a backdated business receipt date; the ledger also stores the actual UTC recording timestamp separately.

### Dispense stock

~~~powershell
python -m helios --db data/helios.db dispense --product-id 1 --site-id 1 --quantity 12 --reference ISSUE-1001
~~~

Dispense is all-or-nothing. If sufficient unexpired stock is unavailable, the transaction rolls back and no partial issue is recorded. Expiry dates are inclusive: a batch remains eligible through its expiry date. Use --as-of YYYY-MM-DD to set the business date for reproducible or backdated issues. The business date is retained in the ledger and used by replenishment lookbacks; the actual UTC recording time is retained separately.

### Transfer stock between sites

~~~powershell
python -m helios --db data/helios.db transfer --product-id 1 --source-site-id 1 --destination-site-id 2 --quantity 25 --reference MOVE-1001
~~~

Transfers preserve the lot number and expiry date. Paired TRANSFER_OUT and TRANSFER_IN events are committed in the same transaction and share a generated transfer ID. The optional operator reference is stored separately. Source and destination sites must differ.

### Replenishment calculation

Recommendations are calculated for each registered product/site pair using batched inventory and movement reads. Lot and movement quantities are summed with Python integers to avoid SQLite aggregate overflow. Average daily dispense uses movement business dates in the lookback window, divided by the number of days in that window. Target quantity is reorder point plus projected usage over lead time and safety-stock days. A recommendation is emitted when unexpired available stock is at or below the reorder point.

This is a transparent baseline heuristic, not a demand-forecasting model. Validate recommendations against supplier constraints, local demand patterns, cold-chain requirements, and operational policy before ordering.

## Inventory audit

Run a read-only integrity and reconciliation check:

~~~powershell
python -m helios --db data/helios.db audit
~~~

The audit checks SQLite integrity and foreign keys, recomputes each lot balance from receipt, dispense, and transfer events, verifies movement-to-batch identity, and checks that every transfer has matching outgoing and incoming rows. It returns a JSON report with either `clean` or `issues_found`; the CLI exits with status 0 for a clean audit and status 1 when issues are found. Investigate every reported mismatch before relying on the affected inventory. The audit does not repair records or establish cryptographic tamper evidence.

## Database backup

Create a consistent online backup while HELIOS is in use:

~~~powershell
python -m helios --db data/helios.db backup --destination backups/helios-snapshot.db
~~~

The backup command uses SQLite's online backup API, validates the resulting database with integrity and foreign-key checks, and refuses to overwrite an existing destination. The destination directory is created when needed. On POSIX systems, the completed backup file is restricted to owner read/write permissions (0600). Store backups on a separate protected device and test restore procedures regularly; a local backup on the same disk is not disaster recovery.

## Configuration

| Setting | Default | Purpose |
|---|---|---|
| HELIOS_DB_PATH | data/helios.db | SQLite database path; overridden by global --db |

On POSIX systems, HELIOS restricts the SQLite database file to owner read/write permissions (0600) when a connection is opened. On Windows, protect the data directory with filesystem ACLs. The .env.example file is a reference only. The application does not load .env files automatically. Export the variable in your shell or pass --db explicitly.

PowerShell example:

~~~powershell
$env:HELIOS_DB_PATH = "data/helios.db"
python -m helios init-db
~~~

## Architecture

- helios/cli.py parses arguments, dispatches commands, and prints JSON.
- helios/service.py validates domain inputs and owns FEFO, transfer, and replenishment transactions.
- helios/db.py defines the SQLite schema, indexes, foreign keys, and append-only ledger triggers.
- inventory_batches stores current quantity by product, site, and lot.
- stock_movements records each receipt, dispense, and transfer leg as a positive-quantity event. Movement type defines direction. effective_date records the business date; occurred_at records the actual UTC ingestion timestamp.
- cpp/include/helios/fefo.hpp contains the native FEFO reference allocator.

See docs/ARCHITECTURE.md for data model details, transaction boundaries, and operating limitations.

## Tests and native build

Run the Python unit and CLI tests:

~~~powershell
python -m unittest discover -s tests -v
python -m compileall -q helios main.py tests
~~~

Build and test the C++17 reference implementation:

~~~powershell
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
ctest --test-dir build --output-on-failure
~~~

GitHub Actions runs Python tests on Python 3.11, 3.12, and 3.13, builds and tests the C++ reference allocator, and builds the container image without publishing it.

## Docker

Build the image and initialize the persistent database volume:

~~~powershell
docker compose build
docker compose run --rm helios init-db
~~~

Use the same persistent volume for subsequent commands:

~~~powershell
docker compose run --rm helios inventory
docker compose run --rm helios recommend --lookback-days 30
~~~

The container runs as a non-root user and stores data in the named helios-data volume at /data.

## Deployment guidance

HELIOS currently ships as a single-user/local-first CLI, not a network service. For a controlled deployment, use a managed host with encrypted storage and backups, restrict filesystem access to authorized operators, monitor disk capacity, and test restore procedures. SQLite WAL mode and a five-second busy timeout support local readers and short writes, but SQLite is not a substitute for a server database in a high-write, multi-host deployment. Do not place the database on an unsupported network filesystem.

Before connecting live operational systems, add authenticated APIs, role-based access, centralized audit retention, backup/restore automation, external-system reconciliation, and organization-specific validation. Those integrations are not included in this release.

## Troubleshooting

- **No module named helios:** run commands from the repository root or install the package with python -m pip install .
- **Database is locked:** check for long-running processes or network-mounted database files. HELIOS waits up to five seconds for a write lock.
- **Insufficient unexpired stock:** inspect inventory for expired, depleted, or incorrectly received lots. HELIOS does not issue expired inventory.
- **Duplicate SKU or site code:** identifiers are unique regardless of letter case. Use the existing record instead of creating a duplicate.
- **Native build failure:** verify CMake 3.20+ and a compiler with C++17 support.
- **Docker permission or storage issue:** confirm Docker is running and the named volume is available.

## Project status

This release provides a tested foundation for inventory, lot traceability, FEFO issue, and baseline replenishment. It is not a certified medical-device, quality-management, or regulatory-compliance system. Refer to PLAN.md and PROGRESS.md for scope, validation status, and remaining operational hardening.
