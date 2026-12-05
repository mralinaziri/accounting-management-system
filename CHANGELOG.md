# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses a
simple `MAJOR.MINOR.PATCH` version.

## [Unreleased] — publication preparation

### Added

- `ledger/defaults.py`: neutral, environment-overridable defaults held in one place.
- `.env.example` documenting every environment variable without real values.
- English documentation: `README.md`, `docs/architecture.md`, `docs/database.md`,
  `docs/installation.md`, `docs/configuration.md`, `docs/development-roadmap.md`,
  `CONTRIBUTING.md`, `SECURITY.md`, `CHANGELOG.md`.
- Persian guide kept as `README.fa.md`; the Persian technical notes moved to
  `docs/fa/`.
- `LICENSE` (MIT) and the license section in `README.md`.
- `AGENTS.md`: the money, privacy and testing rules plus the commands a coding
  agent needs before touching the project.
- Repository hygiene files: `.gitattributes` (line endings and binary handling
  without a renormalisation commit), `.gitleaks.toml` (scoped allowlist for the
  fake test placeholders) and `.githooks/pre-commit` (blocks sensitive paths and
  secret-like values, runs `gitleaks` when installed).

### Changed

- Seller names, trust-account name and store identity no longer live in the source;
  they are neutral defaults overridable with `HESABDAR_*` variables and editable in
  the Settings screen.
- The installment owner is now `self` / `partner` instead of a personal name;
  migration `0024` converts the legacy stored value.
- Migrations `0016` and `0020` contain neutral names only; seller names are
  normalized at startup by `ledger/bootstrap.py`, so no name-based migration is
  needed and existing databases keep a consistent migration history.
- The session key is generated per installation (`data/secret_key.txt` or
  `HESABDAR_SECRET_KEY`) instead of a fixed fallback in `config/settings.py`.
- `DEBUG` now defaults to off; development must opt in with `HESABDAR_DEBUG=1`.
- The navigation and dashboard show the configured trust-account name instead of a
  hardcoded personal name.

### Removed

- Real customer/transaction import helpers and UI screenshots containing real data
  were moved out of the repository (kept locally, never published).

## [1.0.0] — first working release

### Added

- Sales with multiple items, invoice discount, cash/cheque/installment plans and an
  A5 invoice with buyer and seller copies.
- Commission per invoice with stored rate/base/amount, partner and own-sale rates,
  the two operating modes and monthly due dates.
- Commission payouts with allocation to individual sales, partial receipts and
  outstanding tracking.
- Installments with allocation, partial payment, overdue tracking and owner debts.
- Received cheques with deposit, return and cancel-deposit flows.
- Shared trust account with per-person balances, separate from sale payments.
- POS devices and daily POS reconciliation.
- Payments with POS/cash/card-to-card/cheque/transfer methods, duplicate warnings
  and overpayment confirmation.
- Optional AI: photo import of ledger pages, receipt scan, text/voice quick entry
  and a guarded self-healing assistant.
- Bot broadcasting through Rubika, Telegram and Bale with per-customer chat IDs.
- Reports and CSV exports, audit log, trash, period locks, day close.
- ZIP backup/restore with a pre-restore safety copy and optional secret removal.
- Labelled demo data (`manage.py seed_demo`) and a Windows desktop build.

### Security

- All money is `Decimal`; every multi-record write is atomic and audited.
- AI keys and bot tokens are masked, never logged and excluded from backups on
  request.
