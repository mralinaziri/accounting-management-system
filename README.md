# Hesabdar — Accounting Management System for Appliance Stores

🌐 **Product page:** <https://mralinaziri.github.io/accounting-management-system/> (Persian RTL, source in `docs/index.html`)

The page is published by GitHub Actions (`.github/workflows/pages.yml`). Set
**Settings → Pages → Build and deployment → Source** to **GitHub Actions** once;
after that every push to `main` that changes `docs/` republishes the page, and it
can also be triggered by hand from the Actions tab (`Pages` → *Run workflow*).

[![CI](https://github.com/mralinaziri/accounting-management-system/actions/workflows/ci.yml/badge.svg)](https://github.com/mralinaziri/accounting-management-system/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-3da639.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab.svg)](https://www.python.org/)
[![Django 5.1](https://img.shields.io/badge/django-5.1-0c4b33.svg)](https://www.djangoproject.com/)

An offline-first, single-user accounting application for an appliance store:
sales invoices, commissions, installments, cheques, customer payments, a shared
trust account and reports — with a Persian right-to-left interface, Jalali dates,
Tehran time and Toman currency.

The optional AI assistant reads photos of a ledger page, scans payment receipts and
drafts a quick entry from text or voice. **Money is never calculated by the AI**:
every amount is computed in the backend with `Decimal`, reviewed and confirmed by
the user.

- Backend: Django 5.1 + SQLite (no separate server, no cloud account)
- Data: `<DATA_DIR>/hesabdar.sqlite3` and images in `<DATA_DIR>/media/`
- Without internet every manual feature works: sales, reports, commission,
  installments, backups
- Internet is needed only for the optional AI endpoint or for sending through a
  messaging bot

<div dir="ltr">

**Persian guide:** [README.fa.md](README.fa.md) · **Docs:** [architecture](docs/architecture.md) ·
[database](docs/database.md) · [installation](docs/installation.md) ·
[configuration](docs/configuration.md) · [roadmap](docs/development-roadmap.md)

</div>

> **Screenshots are intentionally not bundled.** The original captures contained a
> real store's amounts, so they are not published. Seed demo data and add your own
> screenshots after reading `docs/installation.md`.

## Features

### Sales and invoicing

- Register a sale with customer, phone, seller (mine/partner), product or free text,
  model, total, Jalali date and time, cash or installment plan and status
  (active / corrected / returned).
- Multi-item invoices: every line has a product, model, quantity, unit price and
  discount; the invoice has its own discount and an automatic
  `<Jalali year>-<number>` invoice number (or a manual one).
- Add a new customer inside the sale form (name, phone, national code, optional
  postal code, address); an existing name/phone is reused instead of duplicated.
- Save an unknown product once into the catalog and suggest its last selling price
  and catalog price, editable per line.
- A5 invoice print with two copies on A4: a filled buyer copy and an empty seller
  copy; a proforma version and a print-friendly commission statement.
- Send the invoice PDF to a customer through a Rubika bot when the customer has a
  `chat_id`; PDF rendering uses the installed Edge/Chrome.
- Partial or full sale return with commission reversal; a return never deletes the
  original document.

### Commissions

- Commission is calculated per sale and **stored on that sale**: rate, reason,
  base type and amount, reversed amount and the operating mode at registration.
- Two rates in Settings: partner sales (default 1%) and my own sales (default 3%);
  the rate depends only on the invoice seller, not on the weekday.
- Commission becomes due at the end of the month after the sale month and is
  reminded from that date; the current unfinished month is not reminded.
- Record a commission receipt fully or partially (`CommissionPayout` +
  `CommissionPayoutLine`); a payout line cannot exceed a sale's remaining amount.
- Always show total / received / outstanding commission; a rate change affects only
  future sales.

### Payments, installments and cheques

- Payments for a customer, linked or unlinked to a sale, with method (POS, cash,
  card-to-card, cheque, transfer), POS or receiving account, reference, note and
  receipt attachment.
- POS device list, and a daily POS reconciliation per terminal.
- Installment sales with a down payment, a monthly Jalali schedule and partial or
  full payment per installment, with manual or automatic allocation.
- Received cheques: number, bank, amount, cheque date, linked sale and deposit
  account; a cheque is not cash until deposited, and "deposit" creates a real
  payment with method *cheque*; return and cancel-deposit are supported.
- Owner debts (`MyInstallment`): installments I must pay, with creditor, amount,
  Jalali due date, paid amount and status.
- Duplicate-payment warning (same customer, amount and day), overpayment
  confirmation, and consistency warnings when the installment total does not match
  the sale balance.

### Shared trust account

- A shared account for money customers pay in and money moved out afterwards, with
  the balance after each movement and separate per-person balances.
- Customer deposits, transfers and receivables are kept apart from sale payments and
  commission settlements.
- Every movement is audited; deleting one requires confirmation.

### Optional AI

- **Batch photo import of ledger pages**: upload pages, extract structured JSON, and
  review with the photo on one side and editable rows on the other; zoom, duplicate
  detection, per-row or bulk confirmation, and a link from each created record back
  to its page.
- **Receipt scan** to prefill a payment (amount, date, time, bank/POS, reference),
  always confirmed by the user.
- **Quick entry from text or voice**: browser Persian speech recognition or the AI
  transcription endpoint turns speech into text, then a preview to confirm
  (e.g. "28 million for Mrs. Ahmadi, 10 million to POS, the rest in 2 installments").
- **Guarded self-healing assistant** that explains problems and proposes fixes.
- Prompts forbid returning a full card number, CVV2 or password, and the client
  strips those keys from responses.

### Messaging

- Optional bot broadcast through Rubika, then Telegram, then Bale; each channel has
  its own token in Settings and every customer needs a `chat_id`.
- Sends happen one by one with a short delay, report each result, stop after three
  consecutive failures, and log a summary in the audit history.

### Reporting and controls

- Dashboard: today's and this month's sales, commission total/received/outstanding,
  customer debt, overdue installments.
- Rule-based warnings without AI: payment without a sale, installment sale without a
  schedule or with an inconsistent total, overdue installments, probable duplicate
  payment.
- Reports filtered by Jalali range, seller, customer, product/model, POS and sale
  type; CSV export for sales, payments, customers and installments.
- Audit log, trash with explicit purge, period locks, day close and POS closing.

### Backup and restore

- ZIP backup with the database, every image and a note; API keys and bot tokens can
  be excluded on request.
- Restore validates `db.sqlite3` inside the archive, keeps a safety copy of the
  current database and requires full confirmation before replacing it.

## Technology stack

| Area | Technology |
| --- | --- |
| Language | Python 3.11+ |
| Web framework | Django 5.1 |
| Database | SQLite (Django ORM) |
| Dates | Jalali via `jdatetime`, Tehran timezone |
| Images | Pillow (compression before AI upload) |
| Desktop shell | pywebview / WebView2, packaged with PyInstaller |
| Frontend | Django templates, Jinja-like template tags, plain CSS/JS |
| Tests | Django test runner (`unittest`) |

## Requirements

- Python 3.11 or newer (developed on 3.12).
- Optional desktop build: Windows with WebView2, and Edge/Chrome for invoice PDFs.

## Quick start

```bash
git clone <your-repository-url> accounting-management-system
cd accounting-management-system

python -m venv .venv
# Windows Git Bash:      source .venv/Scripts/activate
# Windows PowerShell:    .venv\Scripts\Activate.ps1
# macOS / Linux:         source .venv/bin/activate

pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

Open <http://127.0.0.1:8000/>. On Windows without activating the environment,
replace `python` with `.venv/Scripts/python.exe`.

Optional demo data (every row is labelled "demo" and can be removed again):

```bash
python manage.py seed_demo
python manage.py seed_demo --purge
```

## Database setup

- The database is created by `python manage.py migrate`
  (`data/hesabdar.sqlite3` by default, or `<HESABDAR_DATA_DIR>/hesabdar.sqlite3`).
- A fresh database contains **no** customers, invoices, users or credentials; only
  neutral defaults (one settings row, one trust account, one "my" seller, one
  partner seller).
- Migrations `0001`–`0027` are versioned; `0024` converts the legacy installment
  owner value, `0025` aligns the commission-mode default and `0027` dates a tower
  commission's balance entry. A pending migration is
  preceded by an automatic backup in the desktop build.
- Demo data is always labelled, so it can be purged without touching real rows.

## Configuration

Configuration has two layers, and **nothing personal is compiled into the source**.

### Environment variables

Copy `.env.example` to `.env` (untracked) or set them in the operating system.
Full reference: `docs/configuration.md`.

| Variable | Purpose |
| --- | --- |
| `HESABDAR_DATA_DIR` | database, media and backup folder |
| `HESABDAR_DEBUG` | `1` for development (`0` by default) |
| `HESABDAR_SECRET_KEY` | session key; a random key is generated once when empty |
| `HESABDAR_DESKTOP` | `1` only for the packaged desktop window |
| `HESABDAR_STORE_NAME` / `_PHONE` / `_ADDRESS` | neutral store defaults for a fresh install |
| `HESABDAR_OWNER_SELLER` / `_PARTNER_SELLER` | neutral seller defaults for a fresh install |
| `HESABDAR_TRUST_ACCOUNT` | neutral trust-account name for a fresh install |
| `HESABDAR_AI_TIMEOUT` / `_AI_QUICK_TIMEOUT` | AI request timeouts in seconds |

### In-app settings

Everything a store should customize is in **Settings**:

- Store name, phone, address, logo/colours and invoice footer.
- Currency (Toman/Rial), date format (Jalali) and invoice numbering.
- Operating mode (`seller` or `owner`) with a confirmation tick and an audit entry.
- Commission rates, mode and base, plus the recalculation preview.
- Sellers (mark "my own" and add partners by their real names).
- POS devices, payment methods and cheque accounts.
- Follow-up/reminder window for due installments.
- Rubika, Telegram and Bale bot tokens (masked after saving).
- AI: **Base URL, API key, model name, vision model, transcription model,
  extra prompt**, with a "Test connection" button.

The AI endpoint must be OpenAI-compatible: the app calls
`<base_url>/chat/completions` and `<base_url>/audio/transcriptions` with a bearer
token. Any provider that follows that contract can be used; no key or model name
is hardcoded.

## Customization checklist

1. Settings → store identity and invoice footer.
2. Settings → operating mode and commission rates (tick the confirmation).
3. Settings → sellers: mark your own seller and add partners.
4. Settings → POS devices and cheque accounts.
5. Settings → AI (optional): Base URL, API key, model, vision model; test it.
6. Settings → messengers (optional): add a bot token per channel.

## Project structure

```
.
├── manage.py                  Django entry point
├── desktop.py                 desktop shell (loopback server + native window)
├── config/                    settings, URLs, WSGI
├── ledger/                    domain app
│   ├── models.py              data model and fixed per-record rules
│   ├── services.py            the only place that calculates money
│   ├── forms.py               input validation
│   ├── views.py               request/response coordination
│   ├── ai.py                  optional OpenAI-compatible client
│   ├── import_service.py       photo import pipeline
│   ├── backup.py              ZIP backup / restore
│   ├── selfheal.py            guarded self-repair
│   ├── jalali.py              Jalali calendar helpers
│   ├── migrations/            0001–0027
│   └── templates/             page templates
├── templates/                 base layout
├── static/                    CSS, JS, local fonts
├── installer/                 Windows setup / uninstall
├── scripts/                   maintenance helpers
├── docs/                      English documentation (fa/ = Persian notes)
├── requirements.txt
└── requirements-desktop.txt
```

## Documentation

| Document | Content |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | layers, non-negotiable money rules, flows |
| [docs/database.md](docs/database.md) | models, invariants, migrations, backup |
| [docs/installation.md](docs/installation.md) | install, run, desktop build, troubleshooting |
| [docs/configuration.md](docs/configuration.md) | environment variables and every setting |
| [docs/development-roadmap.md](docs/development-roadmap.md) | current state and next steps |
| [AGENTS.md](AGENTS.md) | rules and commands for coding agents |
| [README.fa.md](README.fa.md) | Persian guide |
| [docs/fa/](docs/fa/) | Persian technical notes |

## Testing

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test ledger
```

The suite has 239 tests covering money rounding, the commission matrix, operating
modes, installments, cheques, the trust account, imports, backup/restore, reports,
messaging and AI error handling.

## Desktop build (Windows)

```bash
pip install -r requirements-desktop.txt
python -m PyInstaller Hesabdar.spec --noconfirm --clean
```

Details, including the installer and uninstall commands, are in
`docs/installation.md`.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). In short: one topic per branch against
`main`, `Decimal` only on money paths, a test for every rule change, and no
personal or real store data in code, tests, docs or issues.

## Development status

Active single-user application; the accounting features are stable and covered by
tests. The roadmap (partial line-level returns, `.xlsx` export, optional
multi-user login, renaming the trust account from the UI) is tracked in
`docs/development-roadmap.md`. Features that were never implemented are listed
there instead of being claimed here.

## Security and privacy

- Local, single-user application: Django listens on `127.0.0.1` only; there is no
  public endpoint and no cloud account.
- `DEBUG` is off by default and `ALLOWED_HOSTS` is limited to localhost.
- The session key is generated per installation (`data/secret_key.txt` or
  `HESABDAR_SECRET_KEY`) — there is no fixed key in the repository.
- The AI key and bot tokens live in the local database, are shown masked, are never
  logged and can be excluded from backups.
- The source, fixtures and tests contain no real name, phone, address, customer,
  invoice or token. Card number, CVV2 and password are never requested or stored.
- Report a vulnerability privately as described in [SECURITY.md](SECURITY.md).

## License

Released under the [MIT License](LICENSE) — Copyright (c) 2026 Ali Naziri. You may
use, modify and redistribute the code, including commercially, provided the
copyright notice and permission notice are kept.
