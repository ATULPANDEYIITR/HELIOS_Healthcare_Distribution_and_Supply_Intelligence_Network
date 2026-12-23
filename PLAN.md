# HELIOS implementation plan

## Definition of done

- [x] Replace initialization-only entry points with a working inventory and supply operations application.
- [x] Register products and distribution sites with unique identifiers.
- [x] Receive supplier lots and track lot-level quantity and expiry.
- [x] Dispense stock using FEFO and reject expired or insufficient stock.
- [x] Transfer stock atomically while preserving lot identity and writing paired audit events.
- [x] Maintain an append-only stock movement ledger.
- [x] Report inventory status and baseline site-level replenishment recommendations.
- [x] Validate dates, identifiers, quantities, and SQLite numeric bounds.
- [x] Add Python unit and command-line tests.
- [x] Add a C++17 FEFO reference allocator and native tests.
- [x] Add automated CI for Python, C++, and container image builds.
- [x] Document setup, commands, configuration, architecture, deployment, and troubleshooting.
- [x] Record business-effective dates separately from UTC audit timestamps and migrate existing databases safely.
- [x] Optimize replenishment reads and prevent aggregate integer overflow.
- [x] Add a consistent SQLite online backup command with integrity verification.
- [x] Verify concurrent stock issues cannot oversell a batch.
- [x] Add read-only ledger-to-balance reconciliation and transfer-pair audit.
- [ ] Verify a fresh clone and install/build/test solely from the README in a network-enabled environment.
- [ ] Build and run the container image on a Docker-enabled host.
- [ ] Add production deployment controls (operator authentication, access roles, encrypted backups, restore drills, and centralized audit retention) before multi-user use.
- [ ] Create a Git release tag when a tag-creation interface is available.

## Prioritized milestones

1. Core operations: product/site master data, batch receipt, FEFO issue, transfers, and replenishment.
2. Integrity and testing: transactional rollback, immutable movement events, validation, Python and C++ tests.
3. Delivery: packaging, CI, container image, environment example, and operator documentation.
4. Production hardening: identity/access management, backup and recovery, monitoring, and external-system reconciliation.

## Scope decisions

- HELIOS focuses on healthcare distribution inventory and supply operations, not patient care or clinical decision support.
- Python standard library plus SQLite keeps local installation small and avoids paid services.
- The C++17 code is a reference implementation of FEFO allocation, not a second persistence layer.
- No claim is made of live ERP integration, regulatory certification, cryptographic custody proof, multi-user authorization, or validated supplier data.
