import type { PaymentMethod, SalePaymentType } from '../db/types'

export interface Option<T extends string> {
  value: T
  label: string
}

export const PAYMENT_METHODS: Option<PaymentMethod>[] = [
  { value: 'cash', label: 'نقدی' },
  { value: 'pos', label: 'کارت‌خوان' },
  { value: 'cardToCard', label: 'کارت به کارت' },
  { value: 'bankTransfer', label: 'واریز بانکی' },
  { value: 'cheque', label: 'چک' },
  { value: 'other', label: 'سایر' },
]

export const SALE_PAYMENT_TYPES: Option<SalePaymentType>[] = [
  { value: 'cash', label: 'نقدی' },
  { value: 'installment', label: 'اقساطی / نسیه' },
]

export function paymentMethodLabel(method: PaymentMethod, posName?: string): string {
  if (method === 'pos') return posName ? `کارت‌خوان ${posName}` : 'کارت‌خوان'
  return PAYMENT_METHODS.find((m) => m.value === method)?.label ?? 'سایر'
}

export function salePaymentTypeLabel(type: SalePaymentType): string {
  return SALE_PAYMENT_TYPES.find((t) => t.value === type)?.label ?? '—'
}
