import type { PaymentMethod } from '../db/types'

export interface SalePrefill {
  customerName?: string
  itemName?: string
  model?: string
  amount?: number | null
  sellerSelf?: boolean | null
  dateText?: string
  timeText?: string
  note?: string
  percent?: number | null
}

export interface PaymentPrefill {
  customerName?: string
  amount?: number | null
  dateText?: string
  timeText?: string
  method?: PaymentMethod
  posName?: string
  referenceNo?: string
  note?: string
  attachmentId?: number
}

const SALE_KEY = 'hesabdar:salePrefill'
const PAYMENT_KEY = 'hesabdar:paymentPrefill'

function store(key: string, value: unknown) {
  try {
    sessionStorage.setItem(key, JSON.stringify(value))
  } catch {
    // پیش‌پر کردن اختیاری است؛ نبود آن نباید مانع کار شود
  }
}

function take<T>(key: string): T | null {
  try {
    const raw = sessionStorage.getItem(key)
    if (!raw) return null
    sessionStorage.removeItem(key)
    return JSON.parse(raw) as T
  } catch {
    return null
  }
}

/** پیش‌نویس فرم فروش؛ فقط با ذخیره نهایی در فرم ثبت می‌شود */
export function setSalePrefill(prefill: SalePrefill): void {
  store(SALE_KEY, prefill)
}

export function takeSalePrefill(): SalePrefill | null {
  return take<SalePrefill>(SALE_KEY)
}

/** پیش‌نویس فرم پرداخت؛ فقط با تأیید در فرم ثبت می‌شود */
export function setPaymentPrefill(prefill: PaymentPrefill): void {
  store(PAYMENT_KEY, prefill)
}

export function takePaymentPrefill(): PaymentPrefill | null {
  return take<PaymentPrefill>(PAYMENT_KEY)
}
