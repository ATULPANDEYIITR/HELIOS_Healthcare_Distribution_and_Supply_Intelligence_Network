# Changelog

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
