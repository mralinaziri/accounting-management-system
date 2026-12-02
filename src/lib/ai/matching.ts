import type { Customer, Payment, Sale } from '../../db/types'
import { toEnDigits } from '../format'
import { jalaliInputValue, parseJalali, jalaliToMs } from '../jalali'
import { normalizeJalaliText } from './extract'

const TITLES = ['آقای', 'خانم', 'جناب', 'سرکار', 'حاجی', 'حاج', 'آقا', 'خانوم', 'مهندس', 'دکتر']

/** نرمال‌سازی نام برای تطبیق: حذف القاب، فاصله‌های اضافه و یکسان‌سازی حروف */
export function normalizePersonName(name: string): string {
  let normalized = toEnDigits(name ?? '')
    .toLowerCase()
    .replace(/[يى]/g, 'ی')
    .replace(/ك/g, 'ک')
    .replace(/[^\p{L}\p{N}\s]/gu, ' ')
  for (const title of TITLES) {
    normalized = normalized.split(title).join(' ')
  }
  return normalized.replace(/\s+/g, ' ').trim()
}

function levenshtein(a: string, b: string): number {
  if (a === b) return 0
  if (!a.length) return b.length
  if (!b.length) return a.length
  let previous = Array.from({ length: b.length + 1 }, (_, index) => index)
  for (let i = 1; i <= a.length; i += 1) {
    const current = [i]
    for (let j = 1; j <= b.length; j += 1) {
      current[j] = Math.min(
        previous[j] + 1,
        current[j - 1] + 1,
        previous[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1),
      )
    }
    previous = current
  }
  return previous[b.length]
}

export function nameSimilarity(left: string, right: string): number {
  const a = normalizePersonName(left)
  const b = normalizePersonName(right)
  if (!a || !b) return 0
  if (a === b) return 1
  if (a.includes(b) || b.includes(a)) return 0.85
  const distance = levenshtein(a, b)
  return Math.max(0, 1 - distance / Math.max(a.length, b.length))
}

export interface CustomerMatch {
  customer: Customer
  score: number
  kind: 'exact' | 'similar'
}

export function suggestCustomers(
  name: string,
  customers: Customer[],
  limit = 4,
): CustomerMatch[] {
  if (!normalizePersonName(name)) return []
  return customers
    .map((customer) => {
      const score = nameSimilarity(name, customer.name)
      return {
        customer,
        score,
        kind: score >= 0.999 ? ('exact' as const) : ('similar' as const),
      }
    })
    .filter((match) => match.score >= 0.6)
    .sort((a, b) => b.score - a.score)
    .slice(0, limit)
}

export interface DuplicateResult {
  duplicate: boolean
  reason: string
}

/** بررسی تکرار پیش از ثبت ردیف استخراجی */
export function findDuplicate(params: {
  kind: 'sale' | 'payment'
  amount: number | null
  dateText: string
  customerId?: number
  customerName: string
  sales: Sale[]
  payments: Payment[]
  customers: Customer[]
}): DuplicateResult {
  if (!params.amount || params.amount <= 0) {
    return { duplicate: false, reason: '' }
  }
  const normalizedDate = normalizeJalaliText(params.dateText)
  if (!normalizedDate) return { duplicate: false, reason: '' }
  const parsed = parseJalali(normalizedDate)
  if (!parsed) return { duplicate: false, reason: '' }
  const target = jalaliInputValue(jalaliToMs(parsed.jy, parsed.jm, parsed.jd, 12, 0))

  const customerNameById = new Map<number, string>()
  for (const customer of params.customers) {
    if (customer.id) customerNameById.set(customer.id, customer.name)
  }
  const nameMatches = (id: number) => {
    if (params.customerId) return params.customerId === id
    return normalizePersonName(customerNameById.get(id) ?? '') === normalizePersonName(params.customerName)
  }
  const sameAmount = (value: number) => Math.abs(value - (params.amount ?? 0)) < 0.01

  if (params.kind === 'sale') {
    const duplicate = params.sales.find(
      (sale) =>
        !sale.deletedAt &&
        nameMatches(sale.customerId) &&
        sameAmount(sale.total) &&
        jalaliInputValue(sale.saleDate) === target,
    )
    if (duplicate) {
      return {
        duplicate: true,
        reason: `فاکتور ${duplicate.invoiceNo} با همین مشتری، مبلغ و تاریخ قبلاً ثبت شده است`,
      }
    }
  } else {
    const duplicate = params.payments.find(
      (payment) =>
        !payment.deletedAt &&
        nameMatches(payment.customerId) &&
        sameAmount(payment.amount) &&
        jalaliInputValue(payment.paymentDate) === target,
    )
    if (duplicate) {
      return {
        duplicate: true,
        reason: 'پرداختی با همین مشتری، مبلغ و تاریخ قبلاً ثبت شده است',
      }
    }
  }
  return { duplicate: false, reason: '' }
}

/** مقایسه دو ردیف استخراجی با هم برای هشدار تکرار داخل یک صفحه */
export function rowsLookDuplicate(
  a: { kind: string | null; amount: number | null; dateText: string; customerName: string },
  b: { kind: string | null; amount: number | null; dateText: string; customerName: string },
): boolean {
  if (!a.amount || !b.amount) return false
  if (a.kind !== b.kind) return false
  if (Math.abs(a.amount - b.amount) >= 0.01) return false
  if (normalizeJalaliText(a.dateText) !== normalizeJalaliText(b.dateText)) return false
  return normalizePersonName(a.customerName) === normalizePersonName(b.customerName)
}
