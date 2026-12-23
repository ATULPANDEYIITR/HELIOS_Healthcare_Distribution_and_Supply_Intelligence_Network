# HELIOS progress

## Completed

- Confirmed owner/admin/push permissions and the default branch, main.
- Created the backup-before-agent branch at untouched starting commit 723016d00490d0fa041963d150f79c984937b785 before editing.
- Reviewed the initial repository tree, all existing source/configuration files, both original commits, branch settings, issues, and pull requests. The initial repository had five scaffold files, two commits, no workflows, no issues or pull requests, and no branch protection.
- Replaced the initialization-only placeholder with a Python inventory service and JSON CLI.
- Added product/site registration, lot receipts, FEFO dispense, atomic inter-site transfer, inventory reporting, append-only stock history, and baseline reorder recommendations.
- Added domain validation for identifiers, dates, quantities, duplicate lots, missing records, expiry, insufficient stock, and SQLite integer bounds.
- Added a C++17 FEFO reference allocator, Gregorian leap-year date validation, and native tests.
- Added 25 Python unit and CLI tests.
- Added GitHub Actions CI for Python 3.11/3.12/3.13, C++17 build and CTest, and a Docker image build. Added Dependabot configuration.
- Added README, architecture guide, plan, changelog, environment example, Dockerfile, Compose configuration, and this progress record.

## Key commits

- e5b723545fa569e4c1538682c32d21decd3d913f — Python package, SQLite schema, and CLI.
- 017d9b1ba00325a79914294dc5140c67e6a16062 — inventory operations, FEFO allocator, and tests.
- f1232c1d550d3e0e81835d4d911f21134572143f — operator documentation, CI, and deployment configuration.
- 24fdf3a68fa53dcb6daddc9458d429be058bf193 — native calendar validation fix and leap-year regression tests.
- 870cfd87f01dcbb3741c96ecda6c6b0be5ed4bba — clarify CI matrix job label.
- 82e1a667e70f868bc4495e4ffbe72ada1d0e776d — first final-verification record.
- 7ca8f608e020da5dda558cca9ce7279c60c7d2e0 — correct the Python matrix expression in CI.
- 90910b73a04bc0832b9469156c7935638deeb753 — document CI diagnosis and correction.

## Decisions

- main is the target because it is the default branch and is not protected.
- SQLite is the local persistence layer. The Python runtime has no third-party dependencies.
- HELIOS handles inventory operations only. Do not store patient information or use it for clinical decisions.
- Transfers carry a generated transfer ID separate from the optional operator reference.
- The backup branch substitutes for the requested backup tag because tag creation is not exposed by the connected GitHub interface.

## Local verification

- 33 Python service and CLI tests are defined, including migration, backdated business dates, large aggregate quantities, file permissions, CLI receipt dates, online backup, and concurrent stock issues. The latest completed full run passed before backup/concurrency tests were added.
- Python bytecode compilation passes.
- CMake configuration and C++ build pass.
- CTest passes (1/1 test target), including FEFO ordering, expired-lot exclusion, insufficient-stock handling, and leap-year validation.
- Native FEFO demonstration executable runs successfully.
- Package installation into an isolated target directory and the installed module version command pass.
- An end-to-end CLI flow completed against a temporary SQLite database: initialize, register product/sites, receive a lot, transfer stock, dispense stock, and inspect inventory/history.
- Whitespace review and a basic accidental-secret pattern scan found no issues.

## GitHub Actions verification

- Run 51228115592 passed on application-code commit 24fdf3a68fa53dcb6daddc9458d429be058bf193: Python 3.11, 3.12, and 3.13; C++17 configure/build/CTest; and Docker image build all passed.
- Run 51228321475 failed in setup-python because a workflow edit introduced a literal backslash before the Python matrix expression. The Python tests were skipped; the C++ job passed.
- Corrected the workflow expression in commit 7ca8f608e020da5dda558cca9ce7279c60c7d2e0.
- Run 51228506122 passed on the corrected workflow and application code.
- Run 51228565354 passed on commit 90910b73a04bc0832b9469156c7935638deeb753. All five jobs passed: Python 3.11, Python 3.12, Python 3.13, C++17 build/CTest, and container image build.

## Remaining limitations

- Outbound DNS in this execution environment cannot resolve github.com, so a standalone fresh clone and local clean-room checkout could not be performed. GitHub Actions performed a clean checkout and ran the same install, test, build, and image-build commands.
- Docker is not installed locally. The image build passed on GitHub Actions, but a local container run was not performed.
- No live deployment target or credentials were supplied. HELIOS is a local CLI, not a hosted service, so there is no live URL.
- A Git release tag could not be created with the GitHub actions exposed in this session.
- Authentication, operator roles, a managed database, encrypted backups, disaster recovery, monitoring, and external-system integration remain future production-hardening work. Do not use this local-first build as a multi-user production service until those controls are implemented and validated.


## Second refinement pass

- Added schema version 2 with a migration that backfills movement business dates from existing UTC timestamps before restoring append-only triggers.
- Receipt, dispense, and transfer events now retain an effective business date separately from the actual UTC recording timestamp.
- Added CLI support for backdated receipts through --received-at.
- Replenishment lookbacks now use effective business dates, not the later recording time.
- Replaced per-product/site aggregate queries with batched reads and Python integer aggregation, avoiding SQLite SUM overflow on totals beyond the signed 64-bit range.
- Replaced floating-point projected-usage ceiling with exact integer arithmetic.
- Restricted the SQLite database file to owner read/write permissions (0600) on POSIX systems.
- Added regression tests for old-database migration, historical replenishment, huge aggregate values, POSIX permissions, and CLI backdated receipt handling.
- Bumped package and CMake project version to 1.1.0.

Validation for this refinement pass is pending the newly triggered GitHub Actions run. A local fresh-clone check remains unavailable in this environment.


## Test assertion correction

- The first 1.1.0 CI run exposed an incorrect test expectation: the overflow scenario also includes an unrelated empty warehouse, for which a valid reorder recommendation is expected.
- Narrowed the assertion to confirm that the warehouse with aggregate stock above the SQLite integer limit is not incorrectly recommended. The independent empty-warehouse recommendation remains valid.
- The aggregation implementation was not changed for this correction.


- A second incorrect test expectation was corrected: projected usage from two maximum-size movement rows is large but less than one maximum-size lot. The regression now checks the exact integer result rather than comparing it to the single-row limit.


## Third refinement pass

- Added a non-overwriting SQLite online backup service and CLI command.
- Backup creation uses SQLite's online backup API, validates integrity and foreign keys, removes partial output after failure, and restricts POSIX backup-file permissions.
- Added tests for backup contents, integrity, refusal to overwrite, and CLI backup invocation.
- Added concurrent dispense testing to verify BEGIN IMMEDIATE prevents two simultaneous issues from overselling the same stock.
- Bumped package and CMake project version to 1.2.0.

GitHub Actions runs #11 and #12 passed on the 1.2.0 code. Run #12 verified the final backup-permission change; all five jobs passed across Python 3.11/3.12/3.13, C++17 build/CTest, and Docker image build.


- Backup files are now created with POSIX mode 0600 from the initial file creation, not only chmodded after writing.
- Added a regression assertion for backup-file permissions.


## Fourth refinement pass

- Added a read-only `audit` CLI command.
- The audit checks SQLite integrity and foreign keys, recomputes lot balances from the append-only movement ledger, validates that each movement references the correct product/site batch, and verifies paired transfer-out/transfer-in events per lot.
- Added service tests for a clean receipt/dispense/transfer lifecycle and for intentionally corrupted balance and unpaired transfer data.
- Added CLI coverage and operator/architecture documentation.
- Bumped the Python package and CMake project version to 1.3.0.

GitHub Actions run #13 passed on commit 885c63b00a1725ed9123ee50b0e89f81cbc987e3. All five jobs passed: 36 Python unit/CLI tests on Python 3.11, 3.12, and 3.13; C++17 build/CTest; and Docker image build.


- Follow-up hardening: the audit command now exits with status 1 when findings are present while still printing the full JSON report. A CLI regression test covers this behavior; its validation is pending the next Actions run.
