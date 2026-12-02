import { describe, expect, it } from 'vitest'
import {
  commissionAmount,
  customerBalance,
  invoiceBalance,
  invoiceTotal,
  resolveCommissionRate,
  rowTotal,
  sumRowTotals,
} from './calc'

describe('جمع ردیف و فاکتور', () => {
  it('جمع ردیف = تعداد × قیمت واحد − تخفیف ردیف', () => {
    expect(rowTotal(2, 100, 10)).toBe(190)
    expect(rowTotal(1, 0, 0)).toBe(0)
    expect(rowTotal(3, 1200.5, 0)).toBe(3601.5)
  })

  it('جمع ردیف‌ها با تخفیف‌های متفاوت', () => {
    expect(
      sumRowTotals([
        { quantity: 2, unitPrice: 100, rowDiscount: 10 },
        { quantity: 1, unitPrice: 50 },
      ]),
    ).toBe(240)
  })

  it('مبلغ نهایی = جمع ردیف‌ها − تخفیف کل', () => {
    expect(invoiceTotal(1000, 150)).toBe(850)
    expect(invoiceTotal(1000, 0)).toBe(1000)
  })

  it('اعشار بدون گرد کردن حفظ می‌شود', () => {
    expect(rowTotal(1, 333.333, 0)).toBeCloseTo(333.333, 10)
    expect(invoiceTotal(333.333, 0.111)).toBeCloseTo(333.222, 10)
  })
})

describe('کمیسیون', () => {
  const base = { mode: 'replace' as const, normalRate: 1, selfRate: 3 }

  it('حالت جایگزین: فروش خودم ۳٪', () => {
    expect(resolveCommissionRate({ ...base, isSelf: true })).toBe(3)
  })

  it('حالت جایگزین: فروش دیگران ۱٪', () => {
    expect(resolveCommissionRate({ ...base, isSelf: false })).toBe(1)
    expect(resolveCommissionRate({ ...base, normalRate: 1.5, isSelf: false })).toBe(1.5)
  })

  it('حالت جمع: فروش خودم ۱٪ + ۳٪', () => {
    expect(resolveCommissionRate({ ...base, mode: 'sum', isSelf: true })).toBe(4)
  })

  it('حالت جمع: فروش دیگران فقط ۱٪', () => {
    expect(resolveCommissionRate({ ...base, mode: 'sum', isSelf: false })).toBe(1)
  })

  it('مبلغ کمیسیون = مبلغ نهایی × درصد / ۱۰۰', () => {
    expect(commissionAmount(1000, 3)).toBe(30)
    expect(commissionAmount(1000, 1)).toBe(10)
    expect(commissionAmount(1500, 4)).toBe(60)
  })

  it('کمیسیون بدون گرد کردن ذخیره می‌شود', () => {
    expect(commissionAmount(333.33, 3)).toBeCloseTo(9.9999, 10)
    expect(commissionAmount(0, 3)).toBe(0)
  })
})

describe('مانده‌ها', () => {
  it('مانده مشتری = مجموع فروش − مجموع پرداخت', () => {
    expect(customerBalance(5000, 2000)).toBe(3000)
    expect(customerBalance(5000, 5000)).toBe(0)
    expect(customerBalance(5000, 5500)).toBe(-500)
  })

  it('مانده فاکتور = مبلغ فاکتور − پرداخت‌های متصل', () => {
    expect(invoiceBalance(1200, 200)).toBe(1000)
    expect(invoiceBalance(1200, 1200)).toBe(0)
  })
})
