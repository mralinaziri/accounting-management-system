import type { Customer, Payment, Sale } from '../../db/types'
import { toFaDigits, formatMoney } from '../format'
import { formatJalali } from '../jalali'

export type AnomalyKind = 'overpay' | 'duplicatePayment' | 'duplicateSale' | 'unusualSale'

export interface Anomaly {
  kind: AnomalyKind
  title: string
  detail: string
  amount?: number
  customerName?: string
  link?: string
}

/** بررسی موارد مشکوک با کد معمولی؛ مدل در این بخش دخالتی ندارد */
export function detectAnomalies(params: {
  sales: Sale[]
  payments: Payment[]
  customers: Customer[]
}): Anomaly[] {
  const { sales, payments, customers } = params
  const anomalies: Anomaly[] = []
  const nameOf = (id: number) => customers.find((customer) => customer.id === id)?.name ?? 'مشتری'

  const salesByCustomer = new Map<number, number>()
  const paidByCustomer = new Map<number, number>()
  for (const sale of sales) {
    if (sale.deletedAt) continue
    salesByCustomer.set(sale.customerId, (salesByCustomer.get(sale.customerId) ?? 0) + sale.total)
  }
  for (const payment of payments) {
    if (payment.deletedAt) continue
    paidByCustomer.set(
      payment.customerId,
      (paidByCustomer.get(payment.customerId) ?? 0) + payment.amount,
    )
  }
  for (const [customerId, paid] of paidByCustomer) {
    const sold = salesByCustomer.get(customerId) ?? 0
    if (sold > 0 && paid > sold + 0.01) {
      anomalies.push({
        kind: 'overpay',
        title: 'پرداخت بیش از بدهی',
        detail: `${nameOf(customerId)} ${formatMoney(paid - sold)} بیشتر از مجموع خرید پرداخت کرده است.`,
        amount: paid - sold,
        customerName: nameOf(customerId),
        link: `/customers/${customerId}`,
      })
    }
  }

  const activePayments = payments.filter((payment) => !payment.deletedAt)
  for (const payment of activePayments) {
    if (!payment.id) continue
    const twin = activePayments.find(
      (other) =>
        other.id !== payment.id &&
        other.customerId === payment.customerId &&
        Math.abs(other.amount - payment.amount) < 0.01 &&
        Math.abs(other.paymentDate - payment.paymentDate) <= 24 * 60 * 60 * 1000,
    )
    if (twin && (twin.id ?? 0) > (payment.id ?? 0)) {
      anomalies.push({
        kind: 'duplicatePayment',
        title: 'پرداخت مشکوک به تکرار',
        detail: `دو پرداخت ${formatMoney(payment.amount)} برای ${nameOf(
          payment.customerId,
        )} در ${formatJalali(payment.paymentDate, 'long')} ثبت شده است.`,
        amount: payment.amount,
        customerName: nameOf(payment.customerId),
        link: `/payments?customer=${payment.customerId}`,
      })
    }
  }

  const activeSales = sales.filter((sale) => !sale.deletedAt)
  const seen = new Set<string>()
  for (const sale of activeSales) {
    const key = `${sale.customerId}|${sale.total}|${formatJalali(sale.saleDate)}`
    if (seen.has(key)) {
      anomalies.push({
        kind: 'duplicateSale',
        title: 'فاکتور مشکوک به تکرار',
        detail: `فاکتور ${sale.invoiceNo} برای ${nameOf(
          sale.customerId,
        )} با مبلغ ${formatMoney(sale.total)} در همین تاریخ تکراری است.`,
        amount: sale.total,
        customerName: nameOf(sale.customerId),
        link: `/sales/${sale.id}`,
      })
    }
    seen.add(key)
  }

  if (activeSales.length >= 5) {
    const totals = activeSales.map((sale) => sale.total)
    const mean = totals.reduce((sum, value) => sum + value, 0) / totals.length
    const variance = totals.reduce((sum, value) => sum + (value - mean) ** 2, 0) / totals.length
    const std = Math.sqrt(variance)
    const threshold = mean + 3 * std
    for (const sale of activeSales) {
      if (std > 0 && sale.total > threshold) {
        anomalies.push({
          kind: 'unusualSale',
          title: 'مبلغ غیرعادی',
          detail: `مبلغ فاکتور ${sale.invoiceNo} (${formatMoney(
            sale.total,
          )}) به‌طور غیرعادی از میانگین فروش بالاتر است.`,
          amount: sale.total,
          customerName: nameOf(sale.customerId),
          link: `/sales/${sale.id}`,
        })
      }
    }
  }

  return anomalies
}

export function anomaliesSummary(anomalies: Anomaly[]): string {
  if (!anomalies.length) return 'مورد مشکوکی پیدا نشد.'
  const byKind = new Map<AnomalyKind, number>()
  for (const anomaly of anomalies) {
    byKind.set(anomaly.kind, (byKind.get(anomaly.kind) ?? 0) + 1)
  }
  const labels: Record<AnomalyKind, string> = {
    overpay: 'اضافه‌پرداخت',
    duplicatePayment: 'پرداخت تکراری',
    duplicateSale: 'فاکتور تکراری',
    unusualSale: 'مبلغ غیرعادی',
  }
  return `${toFaDigits(anomalies.length)} مورد: ${Array.from(byKind.entries())
    .map(([kind, count]) => `${labels[kind]} (${toFaDigits(count)})`)
    .join('، ')}`
}
