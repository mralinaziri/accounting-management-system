# Security Policy

## Supported versions

The project is under active development on the `main` branch. Security fixes are
applied there; if you run an older copy, update to the latest commit.

## Security model

- **Local, single-user application.** Django listens on `127.0.0.1` only; there is
  no public deployment, no remote account and no cloud database.
- **Data stays on the machine.** SQLite, images and backups live in `DATA_DIR`;
  nothing is uploaded unless you enable the optional AI or messaging features.
- **Secrets are runtime data.** The session key is generated per installation
  (`data/secret_key.txt` or `HESABDAR_SECRET_KEY`), the AI key and bot tokens are
  entered in the Settings screen and stored in the local database masked.
- **No hardcoded credentials.** No store name, phone, customer record, API key or
  bot token is compiled into the source, fixtures, tests or documentation.

## Reporting a vulnerability

Please do not open a public issue for a security problem. Contact the maintainer
privately, for example through GitHub's *Security → Report a vulnerability*
feature, and include:

- the affected version or commit,
- the steps to reproduce,
- the impact (data exposure, data loss, token recovery, etc.).

Do not include real customer data, real invoices, API keys, bot tokens or session
cookies in the report. Redact anything sensitive.

## What is in scope

- Money calculations that can be manipulated (negative amounts, overpayment,
  double allocation, commission over-payout).
- Backup/restore paths that could overwrite or leak data.
- Token/key handling, masking and logging.
- Import/AI paths that could lose or corrupt confirmed records.
- Anything that would expose one store's data to another party.

## Hardening already in place

- `DEBUG` is off by default (`HESABDAR_DEBUG=0`).
- `ALLOWED_HOSTS` is limited to `127.0.0.1`, `localhost` and `testserver`.
- CSRF protection is enabled for every form; all state-changing views require POST.
- Uploads are size-limited; amounts are validated with `Decimal` and min/max rules.
- Each AI error message avoids echoing the key; card number, CVV2 and password are
  stripped from AI responses.
- `.gitignore` excludes `.env*` (except `.env.example`), the SQLite file, media,
  backups and `secret_key.txt`.

## Security checklist for contributors

- [ ] No secret, token or real customer data added to code, tests, docs or issues.
- [ ] New environment variables documented in `.env.example` with empty values.
- [ ] `python manage.py check --deploy` reviewed for new warnings.
- [ ] `git log -p` searched for the new secret before pushing.
