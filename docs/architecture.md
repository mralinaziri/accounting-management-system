# Architecture

## Overview

Hesabdar (حساب‌درای) is a single-user, offline-first accounting application for an
appliance store. It is a Django 5.1 project that runs as a local website
(`manage.py runserver`) or as a desktop window (pywebview / WebView2). All business
logic lives in the `ledger` app; there is no separate API server, no cloud
dependency and no bundler step.

```
Django 5.1 (single user, local SQLite)
├── ledger/            domain: sales, payments, commission, installments, cheques,
│   │                  trust account, imports, AI helpers, reporting
│   ├── models.py      data model + immutable per-record rules
│   ├── services.py    the only place that calculates money (Decimal) and writes
│   ├── forms.py       input validation, no financial calculation
│   ├── views.py       request/response coordination, no money formulas
│   ├── ai.py          optional OpenAI-compatible client (text / vision / audio)
│   ├── import_service.py  photo import pipeline (extract → review → commit)
│   ├── backup.py      ZIP backup / restore with a safety copy
│   ├── selfheal.py    guarded self-repair of inconsistent records
│   ├── jalali.py      Jalali calendar helpers (jdatetime)
│   └── templates/     presentation only; no authoritative math
├── config/            settings, URLs, WSGI
├── templates/         base layout and shared markup
├── static/            CSS, JS, local fonts
├── desktop.py         desktop shell (loopback server + native window)
├── installer/         setup / uninstall scripts for the Windows build
└── data/              runtime data, ignored by git (database, media, backups)
```

## Layer responsibilities

| Layer | Responsibility | Forbidden |
| --- | --- | --- |
| `views.py` | parse input, render, messages | computing amounts, writing financial records directly |
| `services.py` | calculation, atomic transactions, audit log | HTML / templates |
| `models.py` | data structure, simple computed properties | calling other services |
| `forms.py` | validate the shape of input | deciding financial outcomes |

Every operation that touches several records (`create_sale`, `create_payment`,
`deposit_cheque`, `record_commission_payout`, `change_sale_status`,
`record_trust_movement`) runs inside `transaction.atomic()` and writes an entry to
`AuditLog` before/after the change.

## Non-negotiable rules

1. **Money is `Decimal` only.** There is no `float` on a financial path; rounding is
   `ROUND_HALF_UP` with two decimal places.
2. **A posted document never changes silently.** Rate, base and commission amount are
   stored *on the sale itself* (`commission_rate`, `commission_base_amount`,
   `commission_amount`, `commission_reason`, `operating_mode`). Changing settings
   later does not rewrite history.
3. **Every amount has an owner.** Money belongs to a sale/customer payment or to a
   movement on the trust (`MoneyAccount`) ledger; no orphan amounts are stored.
4. **Jalali dates drive decisions.** Weekday-sensitive rules and monthly due dates
   use `jdatetime` (`ledger/jalali.py`).
5. **Period locks hold.** `PeriodLock` stops a settled month from changing quietly
   (`ensure_period_open`).
6. **Backup before structural change.** Switching operating mode creates a full
   backup first, and pending migrations are preceded by an automatic backup.

## Flow of a sale

```
SaleForm → services.create_sale(...)
  ├── validate the payment plan (cash / cheque / installments)
  ├── create or find the customer and the product
  ├── Sale.create(... operating_mode, commission_rate, commission_reason)
  ├── SaleItem rows (multi-item invoices)
  ├── Payment for cash / down payment + allocate_payment
  ├── Cheque and Installment rows for the rest
  ├── recalculate_commission(sale)      ← Decimal only
  └── audit("sale", ..., before, after)
```

## Three separate commission concepts

| Concept | Stored in | Example |
| --- | --- | --- |
| Commission calculation | `Sale.commission_amount` | 80,000,000 × 3% = 2,400,000 |
| When it becomes due | `Sale.commission_due_date` | sold in Azar → due at end of Dey |
| Actual payout | `CommissionPayoutLine` | allocating a receipt to a specific sale |

## Optional integrations

The AI features are disabled until configured. Settings (Base URL, API key, model,
vision model, transcription model, extra prompt) are stored in `AiProfile` and are
sent as an OpenAI-compatible `Authorization: Bearer` header. No key is compiled
into the source, written to logs, or returned in full to the browser.

Messaging (Rubika, Telegram, Bale) uses per-store bot tokens stored in
`AppSettings`; tokens are displayed masked and are excluded from backups by
request.

## Data paths

| Data | Default path |
| --- | --- |
| Database | `<DATA_DIR>/hesabdar.sqlite3` |
| Images | `<DATA_DIR>/media/` |
| Backups | `<DATA_DIR>/backups/` |
| Session secret | `<DATA_DIR>/secret_key.txt` |
| Log | `<DATA_DIR>/hesabdar.log` |
| Static (collected) | `<DATA_DIR>/staticfiles/` |

For a normal clone `DATA_DIR` is the project's `data/` folder; the desktop build
points it at `%LOCALAPPDATA%\Hesabdar` so an update never deletes user data.

## Extending

- New payment method: add it to `Payment.Method` and write a migration.
- New commission rule: add the value in `services.py` and a matrix test in
  `ledger/test_dual_mode.py`.
- New import source: extend `import_service.py`, not `views.py`.
