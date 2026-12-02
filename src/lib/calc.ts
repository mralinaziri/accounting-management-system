export type CommissionMode = 'replace' | 'sum'

export interface RowLike {
  quantity: number
  unitPrice: number
  rowDiscount?: number
}

export interface CommissionContext {
  mode: CommissionMode
  isSelf: boolean
  normalRate: number
  selfRate: number
}

/** جمع یک ردیف فاکتور = تعداد × قیمت واحد − تخفیف ردیف */
export function rowTotal(quantity: number, unitPrice: number, rowDiscount = 0): number {
  return quantity * unitPrice - rowDiscount
}

/** جمع ردیف‌های فاکتور */
export function sumRowTotals(items: RowLike[]): number {
  return items.reduce((sum, item) => sum + rowTotal(item.quantity, item.unitPrice, item.rowDiscount ?? 0), 0)
}

/** مبلغ نهایی فاکتور = جمع ردیف‌ها − تخفیف کل */
export function invoiceTotal(subtotal: number, discount: number): number {
  return subtotal - discount
}

/**
 * درصد کمیسیون بر اساس تنظیمات و نوع فروشنده.
 * - «جایگزین»: فروش خودم → ۳٪ ، فروش دیگران → ۱٪
 * - «جمع»: فروش خودم → ۱٪ + ۳٪ ، فروش دیگران → ۱٪
 */
export function resolveCommissionRate(ctx: CommissionContext): number {
  const normal = Number.isFinite(ctx.normalRate) ? ctx.normalRate : 0
  const self = Number.isFinite(ctx.selfRate) ? ctx.selfRate : 0
  if (ctx.mode === 'sum') {
    return normal + (ctx.isSelf ? self : 0)
  }
  return ctx.isSelf ? self : normal
}

/** مبلغ کمیسیون = مبلغ نهایی فروش × درصد کمیسیون (بدون گرد کردن) */
export function commissionAmount(total: number, ratePercent: number): number {
  return (total * ratePercent) / 100
}

/** مانده کل مشتری = مجموع فروش‌ها − مجموع پرداخت‌ها */
export function customerBalance(totalSales: number, totalPaid: number): number {
  return totalSales - totalPaid
}

/** مانده فاکتور = مبلغ فاکتور − مجموع پرداخت‌های متصل به آن */
export function invoiceBalance(total: number, paidLinked: number): number {
  return total - paidLinked
}
