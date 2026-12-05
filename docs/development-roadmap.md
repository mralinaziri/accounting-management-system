# Development Roadmap

## Current state

- Offline Django 5.1 + SQLite application with Persian, right-to-left UI and Jalali
  dates; runs as a local website or a Windows desktop window.
- Sales (multi-item, cash / cheque / installments), payments, commission with
  per-invoice snapshots, commission payouts, installments, received cheques,
  owner debts (`MyInstallment`), trust-account movements, POS reconciliation,
  reports/CSV, audit log, trash, period locks, day close, backup/restore with a
  safety copy, demo data seeding and an optional AI assistant.
- 234 automated tests: money, commission matrix, installments, cheques, trust,
  imports, backup/restore, reports, AI error handling and the two operating modes.

## Next

### Near term

- Partial sale returns (a single line, not only the whole invoice).
- Excel `.xlsx` export alongside the current CSV.
- Multi-user login with roles, if a store needs more than one operator.
- Rename the trust account from the UI (currently a neutral default created on
  first run).

### Later

- Optional recurring reminders for overdue installments through the configured bot.
- Interest/late fee on overdue installments (needs a clear store policy first).
- Read-only reporting account for an accountant.

## Explicit non-goals

- No cloud account, no mandatory internet connection, no forced telemetry.
- AI never computes money; calculations stay in `services.py` with `Decimal`.
- No central multi-tenant service: every store keeps its own local database.

## How to propose a feature

Open an issue describing the accounting rule, then add:

1. a migration if the data model changes;
2. the rule in `services.py` (calculation) and/or `forms.py` (validation);
3. a matrix test in `ledger/test_dual_mode.py` or `ledger/tests.py`;
4. a short note in `docs/` and a `CHANGELOG.md` entry.
