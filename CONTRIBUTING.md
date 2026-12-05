# Contributing

Thanks for taking the time to improve this accounting app. Please keep the money
rules intact: financial correctness matters more than new features.

## Development setup

```bash
git clone <your-repository-url>
cd accounting-management-system
python -m venv .venv
source .venv/Scripts/activate        # Git Bash on Windows
pip install -r requirements.txt
python manage.py migrate
HESABDAR_DEBUG=1 python manage.py runserver 127.0.0.1:8000
```

Use a separate data folder for experiments so real data is never touched:

```bash
HESABDAR_DATA_DIR="$HOME/hesabdar-dev" python manage.py migrate
HESABDAR_DATA_DIR="$HOME/hesabdar-dev" python manage.py seed_demo
```

## Branching (GitHub Flow)

- `main` — stable, always installable.
- `feature/<short-name>` and `fix/<short-name>` — one topic per branch.
- Open a pull request against `main`; keep it small and describe the accounting
  rule it changes.

## Before opening a pull request

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test ledger
```

All three must pass. The third command must report no pending model changes; a
schema change means a new migration file.

## Rules for financial code

1. **`Decimal` only.** No `float` anywhere on a money path; round with
   `ROUND_HALF_UP` and two decimals.
2. **Calculate in `services.py`.** Views and templates must not compute amounts.
3. **Snapshot, don't reinterpret.** A rate/base/commission amount is stored on the
   sale; changing settings later must not rewrite history.
4. **Atomic writes.** Anything that touches several records runs in
   `transaction.atomic()` and writes an `AuditLog` entry.
5. **Test the matrix.** A rules change needs a test for every seller/day/base
   combination it touches.
6. **Jalali dates.** Month and weekday decisions use `ledger/jalali.py`, not the
   Gregorian calendar.

## Style

- Python: PEP 8, type hints on new functions, Persian user-facing strings only.
- Templates: no authoritative calculation, escape user data by default.
- Keep the existing module boundaries; do not add a second calculation layer.

## Tests

- Add a regression test for every bug fix.
- Prefer the smallest test that proves the rule; name it after the behaviour
  (`test_partner_normal_day_is_one_percent`).
- Run the full suite before pushing; partial runs hide cross-feature breakage.

## Commits and secrets

- Write a short imperative subject plus a body explaining *why* the change exists.
- Never commit `.env`, real data, database files, screenshots with customer data,
  bot tokens, API keys or GitHub tokens.
- If you find a leak, report it privately as described in `SECURITY.md`.

## Security and privacy

- Do not add personal names, phone numbers, addresses, store details or real
  invoices to the source, fixtures, tests, docs or issues.
- Use neutral demo data in tests (`همکار`, `خانم احمدی`, `09120000000`).
- AI features are optional; never ship a key, base URL or model as a constant.
