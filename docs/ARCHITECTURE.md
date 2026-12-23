# HELIOS architecture

## Runtime boundary

The Python application is a local command-line program. cli.py parses arguments and emits JSON; HeliosService validates domain input and owns business transactions; Database configures the SQLite connection and schema. No HTTP listener, external API, patient record, or cloud service is part of the current runtime.

## Data model

- products: SKU, description, unit, reorder point, lead time, and safety-stock policy.
- sites: warehouse or distribution location identity.
- inventory_batches: current quantity for one product/site/lot tuple, plus lot expiry and receipt date.
- stock_movements: append-only event log for receipt, dispense, transfer-out, and transfer-in events. effective_date is the business date; occurred_at is the actual UTC recording timestamp.

Product SKUs and site codes use case-insensitive uniqueness. A batch is unique by product, site, and lot number. Foreign keys are enabled on every connection. Database triggers reject updates and deletes from the movement ledger.

## Transaction rules

Every mutating service method starts BEGIN IMMEDIATE. Inventory quantity updates and corresponding movement rows commit together. An insufficient dispense or transfer, invalid destination lot, or other domain failure rolls back the entire operation. Transfers write one source event and one destination event per lot, sharing a generated unique transfer ID. An optional operator reference is stored separately.

## FEFO policy

Stock eligible for issue or transfer must have positive quantity and either no expiry date or an expiry date on or after the selected business date. Eligible batches sort by expiry date, receipt date, then lot number. Lots without expiry dates sort after dated lots. This policy is implemented in Python and mirrored by the C++17 reference allocator.

## Replenishment calculation

For each product/site pair, HELIOS sums current positive, unexpired batch quantities. Recent dispense history is selected by effective_date, not the later recording timestamp. Three batched reads load product/site pairs, available batches, and dispense events; Python integer aggregation avoids SQLite signed-integer SUM overflow and eliminates per-pair query loops. Average daily dispense is dispensed units divided by lookback days. Target quantity is:

    reorder_point + ceil(average_daily_dispense * (lead_time_days + safety_stock_days))

A recommendation is emitted when available stock is less than or equal to the reorder point. Recommended order quantity is the greater of zero and target quantity minus available quantity. This is a transparent baseline heuristic, not a demand forecast model.

## Backup behavior

The backup command creates the destination exclusively and uses the SQLite online backup API to copy a consistent database snapshot, including committed WAL content. It runs PRAGMA integrity_check and foreign_key_check against the destination before reporting success. Existing backup files are never overwritten. Failed partial destinations are removed. POSIX backup files are restricted to mode 0600.

## Operational limitations

The CLI does not authenticate users or enforce operator roles. The append-only ledger protects rows against updates and deletes through this application database, but it does not provide cryptographic tamper evidence, remote audit export, or protection against an administrator replacing the database file. SQLite is intended for one host and modest write concurrency. Existing databases are upgraded during initialization: legacy movement rows receive effective_date values backfilled from occurred_at before the append-only update trigger is restored. On POSIX systems the main database file is restricted to mode 0600; Windows deployments must configure equivalent filesystem ACLs. Backups, encryption at rest, access control, retention, monitoring, and disaster recovery remain deployment responsibilities.


## Inventory audit

The read-only audit runs SQLite integrity and foreign-key checks, recomputes each lot's expected quantity from the signed movement directions, compares that value with the current batch balance, and validates movement-to-batch product/site identity. For every transfer ID and lot, exactly one transfer-out and one transfer-in row must exist with matching quantities and distinct sites. The report is informational and does not mutate or repair data; it is not a cryptographic signature or proof against a privileged database administrator.


The CLI exits with status 0 when the audit is clean and status 1 when the report contains any integrity, foreign-key, balance, metadata, or transfer finding. The JSON report is printed in both cases so operators and automation can inspect the exact findings.
