import { describe, expect, it } from 'vitest'
import type { Due } from '../db/types'
import { addJalaliMonths, buildInstallmentDues, dueStatuses } from './dues'
import { formatJalali } from './jalali'

describe('برنامه اقساط', () => {
  it('اقساط مساوی می‌سازد و جمع آن‌ها برابر مانده است', () => {
    const firstDueDate = Date.now()
    const dues = buildInstallmentDues({
      saleId: 1,
      customerId: 2,
      remaining: 10_000_000,
      count: 4,
      firstDueDate,
    })
    expect(dues).toHaveLength(4)
    expect(dues.reduce((sum, due) => sum + due.amount, 0)).toBeCloseTo(10_000_000, 6)
    expect(dues[0].note).toContain('۱ از ۴')
  })

  it('تاریخ اقساط ماهانه جلو می‌رود', () => {
    const first = Date.now()
    const dues = buildInstallmentDues({
      saleId: 1,
      customerId: 1,
      remaining: 3000,
      count: 3,
      firstDueDate: first,
    })
    const firstMonth = formatJalali(dues[0].dueDate).split('/')[1]
    const secondMonth = formatJalali(dues[1].dueDate).split('/')[1]
    expect(secondMonth).not.toBe(firstMonth)
  })

  it('برای مانده صفر یا تعداد صفر قسطی نمی‌سازد', () => {
    expect(
      buildInstallmentDues({ saleId: 1, customerId: 1, remaining: 0, count: 3, firstDueDate: Date.now() }),
    ).toHaveLength(0)
    expect(
      buildInstallmentDues({ saleId: 1, customerId: 1, remaining: 100, count: 0, firstDueDate: Date.now() }),
    ).toHaveLength(0)
  })
})

describe('وضعیت اقساط', () => {
  const now = Date.now()
  const dues: Due[] = [
    {
      id: 1,
      saleId: 1,
      customerId: 1,
      dueDate: now - 3 * 24 * 60 * 60 * 1000,
      amount: 1000,
      note: 'قسط ۱',
      createdAt: now,
      updatedAt: now,
    },
    {
      id: 2,
      saleId: 1,
      customerId: 1,
      dueDate: now + 30 * 24 * 60 * 60 * 1000,
      amount: 1000,
      note: 'قسط ۲',
      createdAt: now,
      updatedAt: now,
    },
  ]

  it('پرداخت را از قدیمی‌ترین قسط تخصیص می‌دهد', () => {
    const statuses = dueStatuses(dues, 1500, now)
    expect(statuses[0].status).toBe('paid')
    expect(statuses[0].overdue).toBe(false)
    expect(statuses[1].status).toBe('partial')
    expect(statuses[1].remaining).toBe(500)
  })

  it('قسط سررسیدگذشته و پرداخت‌نشده را معوق می‌داند', () => {
    const statuses = dueStatuses(dues, 0, now)
    expect(statuses[0].overdue).toBe(true)
    expect(statuses[0].status).toBe('unpaid')
    expect(statuses[1].overdue).toBe(false)
  })
})

describe('ماه شمسی', () => {
  it('با حفظ روز، ماه را جابه‌جا می‌کند', () => {
    const first = new Date(2025, 0, 15).getTime()
    const next = addJalaliMonths(first, 1)
    expect(formatJalali(next)).not.toBe(formatJalali(first))
  })
})
