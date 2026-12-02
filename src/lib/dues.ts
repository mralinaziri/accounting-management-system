import type { Due } from '../db/types'
import { endOfDay, jalaliMonthLength, jalaliToMs, msToJalali, startOfDay } from './jalali'
import { toFaDigits } from './format'

/** افزودن ماه شمسی با حفظ روز (و کاهش به آخرین روز ماه در صورت نیاز) */
export function addJalaliMonths(ms: number, months: number): number {
  const { jy, jm, jd } = msToJalali(ms)
  const total = jy * 12 + (jm - 1) + months
  const nextYear = Math.floor(total / 12)
  const nextMonth = (total % 12) + 1
  const day = Math.min(jd, jalaliMonthLength(nextYear, nextMonth))
  const date = new Date(ms)
  return jalaliToMs(nextYear, nextMonth, day, date.getHours(), date.getMinutes())
}

export interface InstallmentDuesInput {
  saleId: number
  customerId: number
  remaining: number
  count: number
  firstDueDate: number
}

/** ساخت اقساط مساوی؛ مبلغ‌ها بدون گرد کردن به صدم تومان تقسیم می‌شوند */
export function buildInstallmentDues(input: InstallmentDuesInput): Due[] {
  const count = Math.floor(input.count)
  const remaining = Math.max(0, input.remaining)
  if (count <= 0 || remaining <= 0) return []
  const timestamp = Date.now()
  const amount = remaining / count
  return Array.from({ length: count }, (_, index) => ({
    saleId: input.saleId,
    customerId: input.customerId,
    dueDate: endOfDay(addJalaliMonths(input.firstDueDate, index)),
    amount,
    note: `قسط ${toFaDigits(index + 1)} از ${toFaDigits(count)}`,
    createdAt: timestamp,
    updatedAt: timestamp,
  }))
}

export type DuePaymentStatus = 'paid' | 'partial' | 'unpaid'

export interface DueStatus {
  due: Due
  amount: number
  paidForDue: number
  remaining: number
  status: DuePaymentStatus
  overdue: boolean
}

/**
 * تخصیص پرداخت‌های متصل به فاکتور به اقساط، از قدیمی‌ترین قسط.
 * این تابع خالص است تا قابل تست باشد.
 */
export function dueStatuses(dues: Due[], paidLinked: number, now: number): DueStatus[] {
  const sorted = [...dues]
    .filter((due) => !due.deletedAt)
    .sort((a, b) => a.dueDate - b.dueDate)
  const today = startOfDay(now)
  let cumulative = 0
  return sorted.map((due) => {
    const start = cumulative
    cumulative += due.amount
    const covered = Math.max(0, Math.min(paidLinked, cumulative))
    const paidForDue = Math.max(0, Math.min(due.amount, covered - start))
    const remaining = Math.max(0, due.amount - paidForDue)
    return {
      due,
      amount: due.amount,
      paidForDue,
      remaining,
      status: remaining <= 0.000001 ? 'paid' : paidForDue > 0.000001 ? 'partial' : 'unpaid',
      overdue: remaining > 0.000001 && due.dueDate < today,
    }
  })
}
