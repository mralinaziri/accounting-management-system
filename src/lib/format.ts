const FA_DIGITS = '۰۱۲۳۴۵۶۷۸۹'
const AR_DIGITS = '٠١٢٣٤٥٦٧٨٩'

/** تبدیل ارقام لاتین به فارسی */
export function toFaDigits(input: string | number): string {
  return String(input).replace(/[0-9]/g, (d) => FA_DIGITS[Number(d)])
}

/** تبدیل ارقام فارسی/عربی به لاتین */
export function toEnDigits(input: string): string {
  return input
    .replace(/[۰-۹]/g, (c) => String(FA_DIGITS.indexOf(c)))
    .replace(/[٠-٩]/g, (c) => String(AR_DIGITS.indexOf(c)))
}

/** خواندن عدد از ورودی کاربر؛ ارقام فارسی، جداکننده هزارگان و فاصله پذیرفته می‌شود */
export function parseNumber(input: string | number | null | undefined): number {
  if (typeof input === 'number') return Number.isFinite(input) ? input : 0
  if (!input) return 0
  const cleaned = toEnDigits(String(input))
    .replace(/[,٬،\s]/g, '')
    .replace(/[^\d.-]/g, '')
  const value = Number(cleaned)
  return Number.isFinite(value) ? value : 0
}

export function formatNumber(value: number, maxFractionDigits = 2): string {
  const n = Number.isFinite(value) ? value : 0
  return new Intl.NumberFormat('fa-IR', {
    maximumFractionDigits: maxFractionDigits,
  }).format(n)
}

export type Currency = 'toman' | 'rial'

export function currencyLabel(currency: Currency | undefined): string {
  return currency === 'rial' ? 'ریال' : 'تومان'
}

export function formatMoney(value: number, currency: Currency | undefined = 'toman'): string {
  return `${formatNumber(value)} ${currencyLabel(currency)}`
}

export function formatPercent(value: number): string {
  return `${formatNumber(value, 2)}٪`
}

export function formatQty(value: number): string {
  return formatNumber(value, 2)
}
