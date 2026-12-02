import type { PaymentMethod } from '../../db/types'
import type { Currency } from '../format'
import { toEnDigits } from '../format'
import { formatJalali, parseJalali } from '../jalali'
import {
  AiError,
  chatCompletion,
  visionModelFor,
  type AiUsage,
  type ChatResult,
} from './client'
import type { AiProfile } from '../../db/types'

export interface ExtractedLedgerRow {
  kind: 'sale' | 'payment' | null
  personName: string
  customerName: string
  productName: string
  model: string
  amount: number | null
  amountText: string
  currency: Currency | null
  percent: number | null
  dateText: string
  timeText: string
  posName: string
  confidence: number | null
  unclear: string[]
}

export interface LedgerExtraction {
  rows: ExtractedLedgerRow[]
  raw: string
  usage: AiUsage
}

export interface ExtractedReceipt {
  amount: number | null
  amountText: string
  currency: Currency | null
  dateText: string
  timeText: string
  bankName: string
  posName: string
  referenceNo: string
  confidence: number | null
  unclear: string[]
}

export interface ReceiptExtraction {
  receipt: ExtractedReceipt
  raw: string
  usage: AiUsage
}

export interface ExtractedQuickEntry {
  kind: 'sale' | 'payment' | null
  customerName: string
  sellerSelf: boolean | null
  items: Array<{ name: string; model: string; quantity: number; unitPrice: number | null }>
  amount: number | null
  amountText: string
  dateText: string
  timeText: string
  method: PaymentMethod | null
  posName: string
  percent: number | null
  confidence: number | null
  unclear: string[]
}

export interface QuickEntryExtraction {
  entry: ExtractedQuickEntry
  raw: string
  usage: AiUsage
}

/* ---------------------------- کمکی‌های متنی ---------------------------- */

export function extractJsonValue(text: string): unknown {
  let cleaned = (text ?? '').trim()
  if (!cleaned) throw new AiError('badResponse', 'پاسخ مدل خالی بود.')
  cleaned = cleaned.replace(/^```(?:json)?/i, '').replace(/```$/i, '').trim()

  const firstBrace = cleaned.indexOf('{')
  const firstBracket = cleaned.indexOf('[')
  const start =
    firstBrace === -1
      ? firstBracket
      : firstBracket === -1
        ? firstBrace
        : Math.min(firstBrace, firstBracket)
  if (start === -1) throw new AiError('badResponse', 'پاسخ مدل ساختار JSON نداشت.')

  const lastBrace = cleaned.lastIndexOf('}')
  const lastBracket = cleaned.lastIndexOf(']')
  const end = Math.max(lastBrace, lastBracket)
  if (end <= start) throw new AiError('badResponse', 'پاسخ مدل JSON ناقص بود.')

  const candidate = cleaned.slice(start, end + 1)
  try {
    return JSON.parse(candidate)
  } catch {
    throw new AiError(
      'badResponse',
      'پاسخ مدل JSON معتبر نبود؛ ممکن است ناقص یا خراب باشد. دوباره تلاش کنید.',
    )
  }
}

function asString(value: unknown): string {
  if (typeof value === 'string') return value.trim()
  if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  return ''
}

function normalizeConfidence(value: unknown): number | null {
  const number = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(number)) return null
  const normalized = number > 1 ? number / 100 : number
  return Math.max(0, Math.min(1, normalized))
}

export interface ParsedAmount {
  value: number | null
  ambiguous: boolean
  reason: string
  currency: Currency | null
}

/**
 * تفسیر مبالغ دست‌نویس: «۲ م»، «۲ ملیون»، «۲/۵۰۰»، ارقام فارسی و انگلیسی.
 * اگر مبلغ مبهم باشد مقدار null برمی‌گردد تا هرگز حدس زده نشود.
 */
export function parseAmountText(text: string | null | undefined): ParsedAmount {
  const raw = toEnDigits(String(text ?? '')).trim()
  if (!raw) {
    return { value: null, ambiguous: true, reason: 'مبلغ خالی است', currency: null }
  }

  const currency: Currency | null = /ریال/.test(raw)
    ? 'rial'
    : /تومان|تومن/.test(raw)
      ? 'toman'
      : null

  const compact = raw
    .replace(/[٬,،\s]/g, '')
    .replace(/تومان|تومن|ریال/g, '')
    .trim()

  const billion = /(?:میلیارد|میلیاردی)/.test(compact)
  const million = /(?:میلیون|ملیون|م)$/.test(compact)
  const thousand = /(?:هزار|ه)$/.test(compact)

  const numericMatch = compact.match(/\d+(?:[./]\d+)?/)
  if (!numericMatch) {
    return { value: null, ambiguous: true, reason: 'عدد مبلغ پیدا نشد', currency }
  }

  const numericText = numericMatch[0]
  if (numericText.includes('/') || numericText.includes('.')) {
    const [whole, fraction] = numericText.split(/[./]/)
    // «۲/۵۰۰» می‌تواند ۲۵۰۰ یا ۲٫۵ میلیون باشد؛ حدس نمی‌زنیم
    if (fraction && fraction.length === 3 && whole.length <= 2) {
      return {
        value: null,
        ambiguous: true,
        reason: 'شکل مبلغ (مثل ۲/۵۰۰) مبهم است؛ لطفاً مبلغ را کامل وارد کنید',
        currency,
      }
    }
    const value = Number(`${whole}.${fraction ?? '0'}`)
    if (!Number.isFinite(value)) {
      return { value: null, ambiguous: true, reason: 'مبلغ قابل خواندن نبود', currency }
    }
    return { value, ambiguous: false, reason: '', currency }
  }

  const base = Number(numericText)
  if (!Number.isFinite(base)) {
    return { value: null, ambiguous: true, reason: 'مبلغ قابل خواندن نبود', currency }
  }

  const multiplier = billion ? 1_000_000_000 : million ? 1_000_000 : thousand ? 1_000 : 1
  return { value: base * multiplier, ambiguous: false, reason: '', currency }
}

/** نرمال‌سازی تاریخ شمسی؛ تاریخ ناخوانا خالی می‌ماند */
export function normalizeJalaliText(text: string | null | undefined): string {
  const raw = toEnDigits(String(text ?? '')).trim()
  if (!raw) return ''
  const parsed = parseJalali(raw)
  if (!parsed) return ''
  return `${parsed.jy}/${String(parsed.jm).padStart(2, '0')}/${String(parsed.jd).padStart(2, '0')}`
}

export function normalizeTimeText(text: string | null | undefined): string {
  const raw = toEnDigits(String(text ?? '')).trim()
  if (!raw) return ''
  const match = raw.match(/(\d{1,2})\s*[:.]\s*(\d{1,2})/)
  if (match) {
    const hour = Math.min(23, Number(match[1]))
    const minute = Math.min(59, Number(match[2]))
    return `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`
  }
  const hourOnly = raw.match(/^(\d{1,2})$/)
  if (hourOnly) {
    const hour = Number(hourOnly[1])
    if (hour >= 0 && hour <= 23) return `${String(hour).padStart(2, '0')}:00`
  }
  return ''
}

export function normalizePercent(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null
  const normalized = toEnDigits(String(value)).replace(/[٪%\s]/g, '').replace('/','.')
  const number = Number(normalized)
  if (!Number.isFinite(number) || number < 0) return null
  return number
}

function normalizeKind(value: unknown): 'sale' | 'payment' | null {
  const text = asString(value).toLowerCase()
  if (!text) return null
  if (text === 'sale' || text.includes('فروش')) return 'sale'
  if (text === 'payment' || text.includes('پرداخت') || text.includes('قسط')) return 'payment'
  return null
}

function normalizeCurrency(value: unknown, fallback: Currency | null): Currency | null {
  const text = asString(value).toLowerCase()
  if (text === 'rial' || text.includes('ریال')) return 'rial'
  if (text === 'toman' || text.includes('تومان') || text.includes('تومن')) return 'toman'
  return fallback
}

function asStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.map((item) => asString(item)).filter(Boolean)
}

/* ------------------------------ عکس دفتر ------------------------------- */

export function normalizeLedgerRow(raw: unknown): ExtractedLedgerRow {
  const row = (raw ?? {}) as Record<string, unknown>
  const kind = normalizeKind(row.kind ?? row.type ?? row.rowType)
  const amountText = asString(row.amountText ?? row.amount_text ?? row.mablagh)
  const numericAmount =
    typeof row.amount === 'number' && Number.isFinite(row.amount)
      ? row.amount
      : Number(toEnDigits(asString(row.amount))) || null

  const parsedAmount = parseAmountText(amountText)
  let amount: number | null = null
  const unclear = asStringArray(row.unclear).map((item) => item.trim()).filter(Boolean)

  if (amountText) {
    amount = parsedAmount.ambiguous ? null : parsedAmount.value
    if (parsedAmount.ambiguous) unclear.push(parsedAmount.reason || 'مبلغ مبهم است')
    else if (amount !== null && amount <= 0) {
      amount = null
      unclear.push('مبلغ نامعتبر است')
    }
  } else if (numericAmount && numericAmount > 0) {
    amount = numericAmount
  } else {
    unclear.push('مبلغ خوانده نشد')
  }

  const dateText = normalizeJalaliText(asString(row.date ?? row.saleDate ?? row.dateText))
  const timeText = normalizeTimeText(asString(row.time ?? row.timeText))
  const currency = normalizeCurrency(row.currency, parsedAmount.currency)
  const confidence = normalizeConfidence(row.confidence)
  const customerName = asString(row.customerName ?? row.customer ?? row.name)
  const productName = asString(row.productName ?? row.product ?? row.item)
  const model = asString(row.model)
  const personName = asString(row.personName ?? row.person ?? row.seller)
  const posName = asString(row.posName ?? row.pos ?? row.bank)

  const result: ExtractedLedgerRow = {
    kind,
    personName,
    customerName,
    productName,
    model,
    amount,
    amountText,
    currency,
    percent: normalizePercent(row.percent ?? row.commissionPercent),
    dateText,
    timeText,
    posName,
    confidence,
    unclear: Array.from(new Set(unclear)),
  }

  if (!kind) result.unclear.push('نوع ردیف مشخص نیست')
  if (!customerName) result.unclear.push('نام مشتری خوانده نشد')
  if (!dateText) result.unclear.push('تاریخ خوانده نشد')
  if (kind === 'sale' && !productName) result.unclear.push('نام کالا خوانده نشد')
  if (kind === 'sale' && !currency) result.unclear.push('واحد پول نامشخص است')
  if (!currency) result.unclear.push('واحد پول نامشخص است')
  if (kind === 'payment' && !timeText) result.unclear.push('ساعت خوانده نشد')
  if (confidence !== null && confidence < 0.7) result.unclear.push('اطمینان پایین')
  result.unclear = Array.from(new Set(result.unclear))
  return result
}

export function parseLedgerResponse(text: string): ExtractedLedgerRow[] {
  const parsed = extractJsonValue(text)
  let rawRows: unknown[] = []
  if (Array.isArray(parsed)) rawRows = parsed
  else if (parsed && typeof parsed === 'object') {
    const object = parsed as Record<string, unknown>
    const maybeRows = object.rows ?? object.items ?? object.data
    if (Array.isArray(maybeRows)) rawRows = maybeRows
  }
  if (!rawRows.length) throw new AiError('badResponse', 'هیچ ردیفی در پاسخ مدل پیدا نشد.')
  return rawRows.map(normalizeLedgerRow)
}

const LEDGER_SYSTEM_PROMPT = `تو یک دستیار دقیق برای خواندن عکس دفتر فروشگاه لوازم خانگی هستی.
فقط JSON معتبر برگردان و هیچ متن اضافه یا Markdown ننویس.
ساختار خروجی:
{"rows":[{"kind":"sale"|"payment","personName":"...","customerName":"...","productName":"...","model":"...","amount":عدد یا null,"amountText":"متن مبلغ همان‌طور که نوشته شده","currency":"toman"|"rial"|null,"percent":عدد یا null,"date":"YYYY/MM/DD" یا null,"time":"HH:mm" یا null,"posName":"...","confidence":0تا1,"unclear":["موارد نامشخص"]}]}

قواعد مهم:
- هر ردیف یا «فروش» است یا «پرداخت/قسط».
- ارقام فارسی را به لاتین و اعداد را بدون جداکننده برگردان.
- عبارت‌های «۲ م»، «۲ ملیون»، «۲ میلیون» یعنی ۲٬۰۰۰٬۰۰۰. «۲/۵۰۰» و شکل‌های مبهم را حدس نزن: amount=null و در unclear بنویس شکل مبلغ مبهم است.
- اگر واحد پول نوشته نشده، currency=null باشد؛ حدس نزن.
- تاریخ شمسی را به صورت YYYY/MM/DD و ساعت را HH:mm برگردان. اگر ناخوانا بود null بگذار.
- هیچ نام، عدد یا تاریخ حدسی نساز. فیلد ناخوانا باید null و در unclear ذکر شود.
- شماره کارت را استخراج نکن.
- confidence را بر اساس خوانایی و اطمینان واقعی بده.`

export async function extractLedgerFromImage(
  profile: AiProfile,
  imageDataUrl: string,
  deps: { fetchImpl?: typeof fetch; timeoutMs?: number } = {},
): Promise<LedgerExtraction> {
  const result: ChatResult = await chatCompletion({
    profile,
    modelOverride: visionModelFor(profile),
    messages: [
      { role: 'system', content: LEDGER_SYSTEM_PROMPT },
      {
        role: 'user',
        content: [
          {
            type: 'text',
            text: `این عکس یک صفحه از دفتر فروشگاه است (امروز ${formatJalali(Date.now(), 'long')}). همه ردیف‌ها را بخوان و JSON بده.`,
          },
          { type: 'image_url', image_url: { url: imageDataUrl } },
        ],
      },
    ],
    temperature: 0,
    maxTokens: 4000,
    timeoutMs: deps.timeoutMs ?? 60000,
    fetchImpl: deps.fetchImpl,
  })
  return { rows: parseLedgerResponse(result.content), raw: result.content, usage: result.usage }
}

/* ------------------------------ رسید پوز ------------------------------- */

/** حذف شماره کارت از هر متن استخراج‌شده */
export function stripCardNumbers(text: string): string {
  return text
    .replace(/\b(?:\d[ -]?){16}\b/g, '')
    .replace(/\b\d{16,}\b/g, '')
    .replace(/\s{2,}/g, ' ')
    .trim()
}

export function normalizeReceipt(raw: unknown): ExtractedReceipt {
  const row = (raw ?? {}) as Record<string, unknown>
  const amountText = asString(row.amountText ?? row.amount_text)
  const parsed = parseAmountText(amountText)
  let amount: number | null = null
  const unclear = asStringArray(row.unclear)

  if (amountText) {
    amount = parsed.ambiguous ? null : parsed.value
    if (parsed.ambiguous) unclear.push(parsed.reason || 'مبلغ مبهم است')
  } else {
    const numeric = Number(toEnDigits(asString(row.amount)))
    amount = Number.isFinite(numeric) && numeric > 0 ? numeric : null
    if (!amount) unclear.push('مبلغ خوانده نشد')
  }

  const dateText = normalizeJalaliText(asString(row.date ?? row.dateText))
  if (!dateText) unclear.push('تاریخ خوانده نشد')

  return {
    amount,
    amountText,
    currency: normalizeCurrency(row.currency, parsed.currency),
    dateText,
    timeText: normalizeTimeText(asString(row.time ?? row.timeText)),
    bankName: stripCardNumbers(asString(row.bankName ?? row.bank)),
    posName: stripCardNumbers(asString(row.posName ?? row.pos ?? row.bankName ?? row.bank)),
    referenceNo: stripCardNumbers(asString(row.referenceNo ?? row.reference ?? row.traceNo)),
    confidence: normalizeConfidence(row.confidence),
    unclear: Array.from(new Set(unclear)),
  }
}

export function parseReceiptResponse(text: string): ExtractedReceipt {
  const parsed = extractJsonValue(text)
  if (Array.isArray(parsed)) {
    if (!parsed.length) throw new AiError('badResponse', 'رسیدی در پاسخ مدل پیدا نشد.')
    return normalizeReceipt(parsed[0])
  }
  if (!parsed || typeof parsed !== 'object') {
    throw new AiError('badResponse', 'پاسخ مدل ساختار رسید نداشت.')
  }
  return normalizeReceipt(parsed)
}

const RECEIPT_SYSTEM_PROMPT = `تو رسیدهای کارت‌خوان بانکی فارسی را می‌خوانی.
فقط JSON معتبر بدون Markdown برگردان:
{"amount":عدد یا null,"amountText":"متن مبلغ","currency":"toman"|"rial"|null,"date":"YYYY/MM/DD" یا null,"time":"HH:mm" یا null,"bankName":"...","posName":"...","referenceNo":"...","confidence":0تا1,"unclear":["..."]}
- مبلغ، تاریخ شمسی، ساعت، نام بانک/پوز و شماره پیگیری را استخراج کن.
- هرگز شماره کارت، CVV2، رمز یا شماره حساب کامل را استخراج یا تکرار نکن.
- اگر فیلدی ناخوانا بود null بگذار و در unclear بنویس؛ حدس نزن.`

export async function extractReceiptFromImage(
  profile: AiProfile,
  imageDataUrl: string,
  deps: { fetchImpl?: typeof fetch; timeoutMs?: number } = {},
): Promise<ReceiptExtraction> {
  const result = await chatCompletion({
    profile,
    modelOverride: visionModelFor(profile),
    messages: [
      { role: 'system', content: RECEIPT_SYSTEM_PROMPT },
      {
        role: 'user',
        content: [
          { type: 'text', text: 'مبلغ، تاریخ، ساعت، نام پوز/بانک و شماره پیگیری این رسید را بخوان.' },
          { type: 'image_url', image_url: { url: imageDataUrl } },
        ],
      },
    ],
    temperature: 0,
    maxTokens: 800,
    timeoutMs: deps.timeoutMs ?? 45000,
    fetchImpl: deps.fetchImpl,
  })
  return { receipt: parseReceiptResponse(result.content), raw: result.content, usage: result.usage }
}

/* ---------------------------- ثبت سریع متنی ---------------------------- */

export function normalizeQuickEntry(raw: unknown): ExtractedQuickEntry {
  const row = (raw ?? {}) as Record<string, unknown>
  const amountText = asString(row.amountText)
  const parsedAmount = parseAmountText(amountText)
  const rawItems = Array.isArray(row.items) ? row.items : []
  const items = rawItems.map((item) => {
    const entry = (item ?? {}) as Record<string, unknown>
    const quantity = Number(toEnDigits(asString(entry.quantity ?? entry.qty))) || 1
    const priceRaw = entry.unitPrice ?? entry.price
    const price = typeof priceRaw === 'number' ? priceRaw : parseAmountText(asString(priceRaw)).value
    return {
      name: asString(entry.name ?? entry.productName ?? entry.product),
      model: asString(entry.model),
      quantity: quantity > 0 ? quantity : 1,
      unitPrice: price && price > 0 ? price : null,
    }
  })
  const amount =
    parsedAmount.ambiguous
      ? null
      : parsedAmount.value ??
        (typeof row.amount === 'number' && Number.isFinite(row.amount) ? row.amount : null)

  const methodText = asString(row.method).toLowerCase()
  const method: PaymentMethod | null = methodText
    ? methodText.includes('pos') || methodText.includes('کارتخوان') || methodText.includes('پوز')
      ? 'pos'
      : methodText.includes('cardtocard') || methodText.includes('کارت به کارت')
        ? 'cardToCard'
        : methodText.includes('bank') || methodText.includes('واریز')
          ? 'bankTransfer'
          : methodText.includes('cheque') || methodText.includes('چک')
            ? 'cheque'
            : methodText.includes('cash') || methodText.includes('نقد')
              ? 'cash'
              : 'other'
    : null

  return {
    kind: normalizeKind(row.kind ?? row.type),
    customerName: asString(row.customerName ?? row.customer),
    sellerSelf:
      typeof row.sellerSelf === 'boolean'
        ? row.sellerSelf
        : asString(row.seller).includes('خودم')
          ? true
          : null,
    items,
    amount,
    amountText,
    dateText: normalizeJalaliText(asString(row.date ?? row.dateText)),
    timeText: normalizeTimeText(asString(row.time ?? row.timeText)),
    method,
    posName: asString(row.posName ?? row.pos),
    percent: normalizePercent(row.percent),
    confidence: normalizeConfidence(row.confidence),
    unclear: asStringArray(row.unclear),
  }
}

export function parseQuickEntryResponse(text: string): ExtractedQuickEntry {
  return normalizeQuickEntry(extractJsonValue(text))
}

const QUICK_ENTRY_SYSTEM_PROMPT = `جمله فارسی کاربر را به یک پیش‌نویس ساختاریافته تبدیل کن. هیچ چیزی را حدس نزن و چیزی ذخیره نکن.
فقط JSON بدون Markdown:
{"kind":"sale"|"payment"|null,"customerName":"...","sellerSelf":true|false|null,"items":[{"name":"...","model":"...","quantity":عدد,"unitPrice":عدد|null}],"amount":عدد|null,"amountText":"...","date":"YYYY/MM/DD"|null,"time":"HH:mm"|null,"method":"cash"|"pos"|"cardToCard"|"bankTransfer"|"cheque"|"other"|null,"posName":"...","percent":عدد|null,"confidence":0تا1,"unclear":["..."]}
- «۲ م» یعنی ۲٬۰۰۰٬۰۰۰ تومان. مقدار مبهم را null بگذار.
- تاریخ امروز شمسی: {{TODAY}}. «امروز» یعنی همان تاریخ، «دیروز» یک روز قبل.
- اگر بخشی از جمله نبود، null یا رشته خالی بگذار و در unclear ذکر کن.`

export async function parseQuickEntry(
  profile: AiProfile,
  text: string,
  deps: { fetchImpl?: typeof fetch } = {},
): Promise<QuickEntryExtraction> {
  const system = QUICK_ENTRY_SYSTEM_PROMPT.replace(
    '{{TODAY}}',
    formatJalali(Date.now(), 'long'),
  )
  const result = await chatCompletion({
    profile,
    messages: [
      { role: 'system', content: system },
      { role: 'user', content: text },
    ],
    temperature: 0,
    maxTokens: 700,
    timeoutMs: 30000,
    fetchImpl: deps.fetchImpl,
  })
  return {
    entry: parseQuickEntryResponse(result.content),
    raw: result.content,
    usage: result.usage,
  }
}
