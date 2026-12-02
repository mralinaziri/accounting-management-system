import type { Payment, Sale } from '../db/types'

export function sum(values: number[]): number {
  return values.reduce((total, value) => total + value, 0)
}

export function sumSales(sales: Sale[]): number {
  return sum(sales.map((sale) => sale.total))
}

export function sumPayments(payments: Payment[]): number {
  return sum(payments.map((payment) => payment.amount))
}

/** مجموع پرداخت‌های متصل به هر فاکتور */
export function paymentsBySale(payments: Payment[]): Map<number, number> {
  const map = new Map<number, number>()
  for (const payment of payments) {
    if (!payment.saleId) continue
    map.set(payment.saleId, (map.get(payment.saleId) ?? 0) + payment.amount)
  }
  return map
}

export interface CustomerTotals {
  totalSales: number
  totalPaid: number
}

/** مجموع خرید و پرداخت هر مشتری (پرداخت‌های عمومی و متصل، هر دو) */
export function customerTotals(sales: Sale[], payments: Payment[]): Map<number, CustomerTotals> {
  const map = new Map<number, CustomerTotals>()
  const ensure = (id: number) => {
    let entry = map.get(id)
    if (!entry) {
      entry = { totalSales: 0, totalPaid: 0 }
      map.set(id, entry)
    }
    return entry
  }
  for (const sale of sales) ensure(sale.customerId).totalSales += sale.total
  for (const payment of payments) ensure(payment.customerId).totalPaid += payment.amount
  return map
}

export function totalReceivables(sales: Sale[], payments: Payment[]): number {
  return sumSales(sales) - sumPayments(payments)
}
