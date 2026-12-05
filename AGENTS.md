# AGENTS.md — working in this repository

Hesabdar is a single-user, offline-first accounting application for an
appliance store: Django 5.1 + SQLite, Persian RTL UI, Jalali dates, Toman
currency. Read `README.md` for the feature map and `docs/architecture.md` for the
layering before changing code.

## Non-negotiable rules

1. **Money is computed in one place.** `ledger/services.py` owns every amount,
   rate, rounding and balance; use `Decimal`, never `float`. Views, forms,
   templates and the AI layer must never do financial arithmetic.
2. **The AI never calculates money.** It may extract or draft data; the value is
   computed in the backend and confirmed by the user. Do not add a code path
   where a model response becomes a stored amount without confirmation.
3. **No personal or real store data.** No real names, phones, addresses,
   customers, invoices, screenshots or tokens in code, tests, fixtures, docs or
   commit messages. Use neutral defaults from `ledger/defaults.py`. Demo data
   (`manage.py seed_demo`) must stay clearly labelled as demo.
4. **No secrets in the repository.** API keys and bot tokens live in the local
   database (masked) or in an untracked `.env`. Never log them, never commit
   them, never put them in tests as anything but an obviously fake placeholder.
5. **Every rule change gets a test.** Money, commission, installments, cheques,
   trust account, imports and backup/restore are covered; keep that true.

## Layout

| Path | Content |
| --- | --- |
| `ledger/models.py` | data model and per-record invariants |
| `ledger/services.py` | calculation, transactions, audit log |
| `ledger/forms.py` | input validation only |
| `ledger/views.py` | request/response coordination |
| `ledger/ai.py` | optional OpenAI-compatible client |
| `ledger/import_service.py` | photo import pipeline |
| `ledger/backup.py` | ZIP backup / restore |
| `ledger/templates/` | presentation, no authoritative math |
| `config/` | settings, URLs, WSGI |
| `desktop.py`, `installer/` | Windows desktop shell and setup |

## Commands (Git Bash on Windows)

```bash
# one-time
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt

# checks and tests (use a throwaway data directory; never touch real data)
export HESABDAR_DATA_DIR="$TEMP/hesabdar-dev" HESABDAR_DEBUG=1 PYTHONIOENCODING=utf-8
.venv/Scripts/python.exe manage.py check
.venv/Scripts/python.exe manage.py makemigrations --check --dry-run
.venv/Scripts/python.exe manage.py test ledger

# run locally
.venv/Scripts/python.exe manage.py runserver 127.0.0.1:8000
```

- `PYTHONIOENCODING=utf-8` is required: Persian output breaks on the Windows
  console encoding otherwise.
- `migrate` on an existing database creates a backup first in the desktop build;
  when testing do not point `HESABDAR_DATA_DIR` at the user's real data folder.
- Enable the local security hook once per clone:
  `git config core.hooksPath .githooks && chmod +x .githooks/pre-commit`.
  It blocks sensitive paths and secret-like values, and uses `gitleaks` when
  installed.

## Conventions

- Code and comments in English; user-facing strings in Persian. Keep numbers,
  dates and currency formatting through the existing `toman` / `jalali` filters.
- Keep the layering: a view may call a service, a service never renders HTML, a
  model never calls another service.
- New settings go through `AppSettings` (or a `HESABDAR_*` variable when they are
  install-time only) — never hardcode a store, seller, account, provider or key.
- Database changes always ship with a migration; `makemigrations --check` must
  stay clean and existing databases must keep a consistent migration history.
- One topic per branch against `main`; a commit explains *why*. Do not commit
  generated build output, `data/`, backups or screenshots of real data.

## Before opening a pull request

`manage.py check`, `makemigrations --check --dry-run`, `manage.py test ledger`
all pass, and `git status` shows only the intended files. CI runs the same
commands plus a dependency audit and a secret scan.
