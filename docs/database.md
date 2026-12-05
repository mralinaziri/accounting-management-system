# Database

## Engine

- **SQLite** through Django's built-in backend; one file, no server to install.
- Path: `<DATA_DIR>/hesabdar.sqlite3` (`data/hesabdar.sqlite3` for a normal clone).
- `TIME_ZONE = "Asia/Tehran"`, `USE_TZ = True`; dates shown to the user are Jalali.

## Setup from scratch

```bash
python manage.py migrate
python manage.py seed_demo      # optional, clearly labelled demo rows
```

There is no default username, password, API key or seeded customer. A fresh
database contains no personal data; only neutral defaults are created on first run
(one app-settings row, one trust account, one "my" seller and one partner seller).

## Models

| Model | Purpose |
| --- | --- |
| `AppSettings` | single row (pk=1): store identity, currency, operating mode, commission rates/mode/base, bot tokens, follow-up window |
| `Seller` | salesperson; `is_self` marks "my own" sales |
| `Customer` | name, phone, national code, optional postal code, address, note, soft delete |
| `Product` | catalog: name, brand, model, category, default price |
| `Sale` | invoice header: customer, seller, multi-item totals, discount, `payment_type`, `status`, down payment, `operating_mode`, commission snapshot, `installments_owner`, invoice number |
| `SaleItem` | invoice line: product name/model, quantity, unit price, discount, line total |
| `Payment` | receipt: customer, optional sale, amount, Jalali datetime, method, POS/account, reference, attachment, void flag |
| `Cheque` | received cheque: number, bank, amount, cheque date, linked sale, deposit account, status |
| `Installment` | per-sale schedule row: number, due date, amount, paid amount |
| `InstallmentAllocation` | unique (payment, installment) allocation; prevents double counting |
| `MyInstallment` | debts the owner pays to others (installments I owe), with paid amount and status |
| `InstallmentFollowUp` | reminder log for a due/overdue installment |
| `CommissionSettlement` | legacy incoming commission/revenue settlements |
| `CommissionPayout` / `CommissionPayoutLine` | actual commission receipt and its allocation to sales |
| `MoneyAccount` | shared trust account (money in / money moved out) |
| `MoneyMovement` | one movement on the trust account: customer deposit, transfer, receivable |
| `PeriodLock` | closed/settled Jalali month that must not change silently |
| `DayClose` | end-of-day snapshot |
| `PosDevice` | card-terminal list (e.g. "POS A", "POS B") |
| `ImportPage` / `ImportRow` | photo import page and its extracted, reviewable rows |
| `AiProfile` | optional AI endpoint: base URL, key, model, vision model, transcription model, extra prompt |
| `TrashEntry` | records removed from the UI, recoverable from the trash |
| `AuditLog` | who/what changed a record, before/after, timestamp |

## Invariants

- Amounts are `Decimal` (`max_digits=18`, `decimal_places=2`), never `float`.
- Commission is recalculated only for the sale it belongs to; a rate change never
  rewrites an old invoice.
- `InstallmentAllocation` has a unique constraint on `(payment, installment)`;
  over-allocation beyond a sale's remaining balance raises `LedgerError`.
- `CommissionPayoutLine` has a unique constraint on `(payout, sale)`.
- Payments and sales are soft-referenced: deleting a customer/product is blocked
  (`PROTECT`) or moved to the trash, never destructive by accident.
- `PeriodLock` is checked before a settled month is written.
- Every multi-record write is wrapped in `transaction.atomic()` and journaled in
  `AuditLog`.

## Migrations

`ledger/migrations/0001…0024`. Notable ones:

- `0009` invoice discount and invoice lines.
- `0010` migrate single-item sales into `SaleItem` rows.
- `0013`/`0015` bot tokens.
- `0016` normalize the trust-account name.
- Seller names are normalized at startup by `ledger/bootstrap.py` (no name-based
  migration, so updating an existing database keeps a consistent history).
- `0019`/`0023` commission payout and outstanding settlements.
- `0020`/`0024` installment owner (`self` / `partner`) with a data conversion of
  the legacy stored value.
- `0021`/`0022` operating mode, commission-mode labels and Friday commission.

Run `python manage.py makemigrations --check --dry-run` before a pull request; the
project should report no pending model changes.

## Backup and restore

`ledger/backup.py` writes a ZIP with `db.sqlite3`, the whole `media/` folder and a
read-me note. A restore validates `db.sqlite3` inside the archive, takes a safety
copy of the current database (`before-restore-<timestamp>.sqlite3`) and only then
replaces the file. API keys and bot tokens can be stripped from the backup by
request. `MAX_BACKUP_KEEP` (7) old archives are kept.
