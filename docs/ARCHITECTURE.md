# HELIOS architecture

## Runtime boundary

The Python application is a local command-line program. cli.py parses arguments and emits JSON; HeliosService validates domain input and owns business transactions; Database configures the SQLite connection and schema. No HTTP listener, external API, patient record, or cloud service is part of the current runtime.

## Data model

- products: SKU, description, unit, reorder point, lead time, and safety-stock policy.
- sites: warehouse or distribution location identity.
- inventory_batches: current quantity for one product/site/lot tuple, plus lot expiry and receipt date.
- stock_movements: append-only event log for receipt, dispense, transfer-out, and transfer-in events.

Product SKUs and site codes use case-insensitive uniqueness. A batch is unique by product, site, and lot number. Foreign keys are enabled on every connection. Database triggers reject updates and deletes from the movement ledger.

## Transaction rules

Every mutating service method starts BEGIN IMMEDIATE. Inventory quantity updates and corresponding movement rows commit together. An insufficient dispense or transfer, invalid destination lot, or other domain failure rolls back the entire operation. Transfers write one source event and one destination event per lot, sharing a generated unique transfer ID. An optional operator reference is stored separately.

## FEFO policy

Stock eligible for issue or transfer must have positive quantity and either no expiry date or an expiry date on or after the selected business date. Eligible batches sort by expiry date, receipt date, then lot number. Lots without expiry dates sort after dated lots. This policy is implemented in Python and mirrored by the C++17 reference allocator.

## Replenishment calculation

For each product/site pair, HELIOS sums current positive, unexpired batch quantities. Recent dispense history is summed over the requested lookback window. Average daily dispense is dispensed units divided by lookback days. Target quantity is:

    reorder_point + ceil(average_daily_dispense * (lead_time_days + safety_stock_days))

A recommendation is emitted when available stock is less than or equal to the reorder point. Recommended order quantity is the greater of zero and target quantity minus available quantity. This is a transparent baseline heuristic, not a demand forecast model.

## Operational limitations

The CLI does not authenticate users or enforce operator roles. The append-only ledger protects rows against updates and deletes through this application database, but it does not provide cryptographic tamper evidence, remote audit export, or protection against an administrator replacing the database file. SQLite is intended for one host and modest write concurrency. Backups, encryption at rest, access control, retention, monitoring, and disaster recovery remain deployment responsibilities.
