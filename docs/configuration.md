# Configuration

## Two layers

1. **Environment variables** — process-level options (paths, debug, session key,
   neutral default identity for a fresh install).
2. **In-app settings** — everything a store owner should be able to change without
   touching code: store identity, currency, operating mode, commission rules, POS
   devices, sellers, bot tokens and the AI endpoint.

No store name, phone number, customer name, seller name, token or API key is
compiled into the source. Copy `.env.example` to `.env` (ignored by git) or set the
variables in the operating system.

## Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `HESABDAR_DATA_DIR` | `<project>/data` | database, media and backup folder |
| `HESABDAR_DEBUG` | `0` | `1` enables Django debug mode and live static files |
| `HESABDAR_SECRET_KEY` | generated | session signing key; if empty a random key is created once in `<DATA_DIR>/secret_key.txt` |
| `HESABDAR_DESKTOP` | `0` | `1` only for the packaged desktop window |
| `HESABDAR_STORE_NAME` | `فروشگاه لوازم خانگی` | neutral default store name for a fresh install |
| `HESABDAR_STORE_PHONE` | empty | neutral default store phone for a fresh install |
| `HESABDAR_STORE_ADDRESS` | empty | neutral default store address for a fresh install |
| `HESABDAR_OWNER_SELLER` | `فروشندهٔ من` | neutral name of the "my own" seller |
| `HESABDAR_PARTNER_SELLER` | `همکار` | neutral name of the partner seller |
| `HESABDAR_TRUST_ACCOUNT` | `حساب امانی مشترک` | neutral name of the shared trust account |
| `HESABDAR_AI_TIMEOUT` | `55` | seconds for a standard AI request |
| `HESABDAR_AI_QUICK_TIMEOUT` | `90` | seconds for a quick-entry AI request |

The identity variables only apply to a fresh database; after that the values in the
Settings screen are authoritative. Keep `.env` untracked and never paste real keys
into a commit, an issue or a screenshot.

## In-app settings

### Store identity and money

- Store name, phone, address.
- Currency: toman or rial (Rial conversion applies to AI/manual input).
- Receipt options, invoice numbering (automatic `<year>-<number>` or manual).

### Operating mode

- `seller` — the invoice amount is the store's turnover; the seller's income is only
  the commission.
- `owner` — the whole revenue belongs to the store owner.
- Changing the mode requires a confirmation tick, takes a full backup first, and is
  written to the audit log. Existing sales keep the mode they were recorded with.

### Commission

- Partner rate (`commission_normal`, default 1%).
- Own-sale rate (`commission_self`, default 3%).
- Mode (`replace` or `sum` for legacy compatibility) and base (total or collected).
- Due date: end of the Jalali month after the sale month.
- The confirmation checkbox clears the dashboard warning.
- `python manage.py recalc_commissions --dry-run` previews a recalculation of old
  records; nothing is written without `--dry-run` removed, and every change is
  audited.

### Messengers

| Channel | Setting |
| --- | --- |
| Rubika | bot token (from @BotFather) |
| Telegram | bot token |
| Bale | bot token |

Tokens are stored in the local database, displayed masked, never logged, and can be
excluded from a backup. A customer needs a `chat_id` in the customer form; the
customer must start the bot once before the bot can reply.

### Trust account

- Name of the shared account (default: the neutral `HESABDAR_TRUST_ACCOUNT`).
- Money movements: customer deposit, transfer out, receivable.

### AI (optional)

The built-in AI assistant, photo import, receipt scan and quick entry stay disabled
until an endpoint is configured. Everything is configured in **Settings → AI**:

| Field | Example | Notes |
| --- | --- | --- |
| Base URL | `https://api.openai.com/v1` | any OpenAI-compatible endpoint |
| API Key | your own key | required, masked after saving, never logged |
| Model Name | a chat model | used for text extraction |
| Vision Model | a multimodal model | required for photos/receipts |
| Transcription Model | `whisper-1` | used for voice quick entry |
| Extra prompt | optional | store-specific extraction hints |

The client calls `<base_url>/chat/completions` and `<base_url>/audio/transcriptions`
with a bearer token; responses are parsed as JSON. **Test connection** checks text
and vision separately and reports the exact failure (bad key, wrong model, no
vision support, timeout, no connection).

AI never calculates an amount or a commission: it only proposes text/fields that the
user reviews and confirms, and it is instructed never to return a full card number,
CVV2 or password.

## What must never be committed

- `.env` with real values, `data/secret_key.txt`, database files, media, backups.
- Store or customer data, real invoices, screenshots with real amounts.
- Bot tokens, AI keys, GitHub tokens, session cookies.

`.gitignore` already covers `.env*` (except `.env.example`), `data/*.sqlite3`,
`data/media/`, `data/backups/`, `data/secret_key.txt`, `.venv/`, `build/`, `dist/`
and `*.log`.
