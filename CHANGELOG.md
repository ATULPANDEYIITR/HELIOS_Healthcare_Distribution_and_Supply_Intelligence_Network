# Changelog

## 1.3.0 - 2026-12-23

### Added

- A read-only inventory audit command for SQLite integrity, foreign keys, lot-balance reconciliation, movement-to-batch identity, and paired transfer validation.
- Service and CLI regression tests for clean audits and deliberately inconsistent inventory/transfer records.

### Improved

- Operators can now identify stock-balance drift and incomplete transfer events without modifying the database.
- Audit findings return a non-zero CLI exit code for reliable shell and CI automation.


## 1.2.0 - 2026-12-23

### Added

- A non-overwriting SQLite online-backup command with integrity and foreign-key verification.
- Concurrent-dispense regression coverage to prove transaction locking prevents overselling.
- Backup CLI and service tests, including refusal to replace existing backup files.

### Improved

- Backup snapshots include committed WAL content through SQLite's online backup API.
- Failed partial backup files are removed, and POSIX backup files are restricted to owner read/write permissions.


## 1.1.0 - 2026-12-23

### Added

- Separate effective business dates from actual UTC movement recording timestamps, including migration for existing SQLite databases.
- Support backdated receipt dates through the CLI and use effective dates in replenishment lookbacks.
- Restrict SQLite database file permissions to owner read/write on POSIX systems.

### Improved

- Use batched reads instead of per-product/site replenishment queries.
- Aggregate quantities with Python integers to avoid SQLite signed-integer SUM overflow.
- Calculate projected usage with exact integer ceiling arithmetic.
- Add migration, backdated-operation, aggregate-overflow, file-permission, and CLI regression tests.

## 1.0.0 - 2026-12-23

### Added

- Transactional Python inventory service with product/site registration, lot receipts, FEFO dispense, inter-site transfers, and stock history.
- Append-only stock movement ledger and site-level replenishment recommendations.
- JSON command-line interface and environment-based SQLite path configuration.
- C++17 FEFO reference allocator with native test coverage.
- Python unit/CLI tests and GitHub Actions automation for Python, C++, and container builds.
- Dockerfile, Docker Compose configuration, architecture notes, setup and operations guidance, deployment notes, troubleshooting, plan, and progress tracking.

### Security and scope

- Input validation and parameterized SQL throughout the service layer.
- Foreign keys, write transactions, and database triggers preventing movement-ledger updates/deletes.
- Explicit exclusion of expired batches from dispense and transfer allocation.
- No patient data, clinical decision support, network listener, or unverified external integration.
