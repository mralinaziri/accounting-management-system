import { db } from '../../db/db'
import type { Due } from '../../db/types'
import { getSettings } from '../../db/queries'
import { formatMoney, formatNumber, formatPercent, toFaDigits } from '../format'
import {
  addDays,
  endOfDay,
  formatJalali,
  jalaliMonthRange,
  jalaliToMs,
  parseJalali,
  startOfDay,
} from '../jalali'
import { addJalaliMonths, dueStatuses } from '../dues'
import { customerTotals, paymentsBySale } from '../stats'
import { customerBalance } from '../calc'
import { normalizeJalaliText } from './extract'
import { normalizePersonName, suggestCustomers } from './matching'

export interface ToolSource {
  label: string
  range: string
}

export interface ToolResult {
  name: string
  args: Record<string, unknown>
  summary: string
  source: ToolSource
  data: Record<string, unknown>
}

export const ASSISTANT_TOOLS = [
  {
    type: 'function',
    function: {
      name: 'getSalesSummary',
      description: 'جمع فروش و کمیسیون در یک بازه شمسی، با فیلتر اختیاری مشتری یا فروشنده.',
      parameters: {
        type: 'object',
        properties: {
          period: {
            type: 'string',
            enum: ['today', 'yesterday', 'week', 'thisMonth', 'lastMonth', 'thisYear', 'all', 'custom'],
            description: 'بازه آماده؛ برای بازه دلخواه custom بدهید و from/to را پر کنید.',
          },
          from: { type: 'string', description: 'تاریخ شروع شمسی YYYY/MM/DD' },
          to: { type: 'string', description: 'تاریخ پایان شمسی YYYY/MM/DD' },
          customerName: { type: 'string' },
          sellerName: { type: 'string' },
        },
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'getCommissionSummary',
      description: 'جمع کمیسیون من در یک بازه، به تفکیک فروش خودم و فروش دیگران.',
      parameters: {
        type: 'object',
        properties: {
          period: {
            type: 'string',
            enum: ['today', 'yesterday', 'week', 'thisMonth', 'lastMonth', 'thisYear', 'all', 'custom'],
          },
          from: { type: 'string' },
          to: { type: 'string' },
        },
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'getCustomerBalance',
      description: 'مجموع خرید، پرداخت و مانده بدهی یک مشتری بر اساس نام.',
      parameters: {
        type: 'object',
        properties: { name: { type: 'string', description: 'نام مشتری' } },
        required: ['name'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'getPosPayments',
      description: 'جمع پرداخت‌های کارت‌خوان به تفکیک پوز و روش پرداخت در یک بازه.',
      parameters: {
        type: 'object',
        properties: {
          period: {
            type: 'string',
            enum: ['today', 'yesterday', 'week', 'thisMonth', 'lastMonth', 'thisYear', 'all', 'custom'],
          },
          from: { type: 'string' },
          to: { type: 'string' },
          pos: { type: 'string', description: 'نام پوز مثل ملت یا رفاه' },
          method: { type: 'string' },
        },
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'getDebtors',
      description: 'فهرست مشتری‌های بدهکار و مانده بدهی آن‌ها.',
      parameters: {
        type: 'object',
        properties: {
          limit: { type: 'number' },
          minBalance: { type: 'number' },
        },
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'getTopProducts',
      description: 'پرفروش‌ترین کالاها در یک بازه بر اساس مبلغ یا تعداد.',
      parameters: {
        type: 'object',
        properties: {
          period: {
            type: 'string',
            enum: ['today', 'yesterday', 'week', 'thisMonth', 'lastMonth', 'thisYear', 'all', 'custom'],
          },
          from: { type: 'string' },
          to: { type: 'string' },
          limit: { type: 'number' },
        },
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'getMonthlySummary',
      description: 'خلاصه یک ماه شمسی شامل فروش، کمیسیون، وصولی، بدهکاران و مقایسه با ماه قبل.',
      parameters: {
        type: 'object',
        properties: { monthOffset: { type: 'number', description: '0 ماه جاری، -1 ماه قبل' } },
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'getDuesSummary',
      description: 'اقساط سررسیدشده و سررسیدهای پیش‌رو.',
      parameters: {
        type: 'object',
        properties: { days: { type: 'number', description: 'تعداد روز آینده، پیش‌فرض ۷' } },
      },
    },
  },
] as const

export const TOOL_NAMES = ASSISTANT_TOOLS.map((tool) => tool.function.name)

export interface ToolRange {
  start?: number
  end?: number
  label: string
  period: string
}

const PERIOD_LABELS: Record<string, string> = {
  today: 'امروز',
  yesterday: 'دیروز',
  week: '۷ روز اخیر',
  thisMonth: 'این ماه',
  lastMonth: 'ماه گذشته',
  thisYear: 'امسال',
  all: 'همه تاریخ‌ها',
  custom: 'بازه انتخابی',
}

function rangeLabel(start?: number, end?: number): string {
  if (start === undefined && end === undefined) return 'همه تاریخ‌ها'
  if (start !== undefined && end !== undefined) {
    return `${formatJalali(start, 'long')} تا ${formatJalali(end, 'long')}`
  }
  if (start !== undefined) return `از ${formatJalali(start, 'long')}`
  return end !== undefined ? `تا ${formatJalali(end, 'long')}` : 'همه تاریخ‌ها'
}

/** تبدیل بازه درخواستی مدل به تایم‌استمپ؛ مقادیر نامعتبر نادیده گرفته می‌شوند */
export function resolveToolRange(
  args: Record<string, unknown>,
  fallback: 'month' | 'today' | 'all' = 'month',
  now = Date.now(),
): ToolRange {
  let period = typeof args.period === 'string' ? args.period : ''
  const fromText = normalizeJalaliText(typeof args.from === 'string' ? args.from : '')
  const toText = normalizeJalaliText(typeof args.to === 'string' ? args.to : '')
  let start: number | undefined
  let end: number | undefined

  if (fromText) {
    const parsed = parseJalali(fromText)
    if (parsed) start = jalaliToMs(parsed.jy, parsed.jm, parsed.jd, 0, 0)
  }
  if (toText) {
    const parsed = parseJalali(toText)
    if (parsed) end = endOfDay(jalaliToMs(parsed.jy, parsed.jm, parsed.jd))
  }
  if (start !== undefined || end !== undefined) period = 'custom'

  if (!period) {
    period =
      fallback === 'today' ? 'today' : fallback === 'all' ? 'all' : 'thisMonth'
  }

  if (!period || period === 'all') {
    if (start === undefined && end === undefined) {
      return { start, end, label: 'همه تاریخ‌ها', period: 'all' }
    }
  }

  switch (period) {
    case 'today':
      start = startOfDay(now)
      end = endOfDay(now)
      break
    case 'yesterday': {
      const yesterday = addDays(now, -1)
      start = startOfDay(yesterday)
      end = endOfDay(yesterday)
      break
    }
    case 'week':
      start = startOfDay(addDays(now, -6))
      end = endOfDay(now)
      break
    case 'lastMonth': {
      const thisMonth = jalaliMonthRange(now)
      const previous = jalaliMonthRange(addJalaliMonths(thisMonth.from, -1))
      start = previous.from
      end = previous.to
      break
    }
    case 'thisYear': {
      const { jy } = jalaliMonthRange(now).from
        ? { jy: parseJalali(formatJalali(jalaliMonthRange(now).from))?.jy ?? 0 }
        : { jy: 0 }
      if (jy) {
        start = jalaliToMs(jy, 1, 1)
        end = endOfDay(jalaliToMs(jy, 12, 29))
      }
      break
    }
    case 'thisMonth':
      if (start === undefined && end === undefined) {
        const month = jalaliMonthRange(now)
        start = month.from
        end = month.to
      }
      break
    default:
      break
  }

  return {
    start,
    end,
    label: rangeLabel(start, end),
    period: PERIOD_LABELS[period] ?? 'بازه انتخابی',
  }
}

function inRange(value: number, start?: number, end?: number): boolean {
  if (start !== undefined && value < start) return false
  if (end !== undefined && value > end) return false
  return true
}

function sum(values: number[]): number {
  return values.reduce((total, value) => total + value, 0)
}

/* ------------------------------ خلاصه ماهانه ----------------------------- */

export interface MonthlyMetrics {
  salesTotal: number
  salesCount: number
  commissionTotal: number
  paymentsTotal: number
  paymentsCount: number
}

export interface MonthlySummaryData {
  rangeLabel: string
  monthStart: number
  current: MonthlyMetrics
  previous: MonthlyMetrics
  changePercent: number | null
  topDebtors: Array<{ id: number; name: string; balance: number }>
  overdueDues: { count: number; amount: number }
}

export async function buildMonthlySummary(
  monthOffset = 0,
  now = Date.now(),
): Promise<MonthlySummaryData> {
  const [sales, payments, customers, dues, salePayments, settings] = await Promise.all([
    db.sales.filter((sale) => !sale.deletedAt).toArray(),
    db.payments.filter((payment) => !payment.deletedAt).toArray(),
    db.customers.filter((customer) => !customer.deletedAt).toArray(),
    db.dues.filter((due) => !due.deletedAt).toArray(),
    db.payments.filter((payment) => !payment.deletedAt).toArray(),
    getSettings(),
  ])
  void settings

  const currentMonth = jalaliMonthRange(addJalaliMonths(now, monthOffset))
  const previousMonth = jalaliMonthRange(addJalaliMonths(currentMonth.from, -1))

  const metrics = (start: number, end: number): MonthlyMetrics => {
    const monthSales = sales.filter((sale) => inRange(sale.saleDate, start, end))
    const monthPayments = payments.filter((payment) => inRange(payment.paymentDate, start, end))
    return {
      salesTotal: sum(monthSales.map((sale) => sale.total)),
      salesCount: monthSales.length,
      commissionTotal: sum(monthSales.map((sale) => sale.commissionAmount)),
      paymentsTotal: sum(monthPayments.map((payment) => payment.amount)),
      paymentsCount: monthPayments.length,
    }
  }

  const totals = customerTotals(sales, payments)
  const debtors = customers
    .map((customer) => {
      const entry = totals.get(customer.id!)
      return {
        id: customer.id!,
        name: customer.name,
        balance: customerBalance(entry?.totalSales ?? 0, entry?.totalPaid ?? 0),
      }
    })
    .filter((entry) => entry.balance > 0)
    .sort((a, b) => b.balance - a.balance)

  const paidBySale = paymentsBySale(salePayments)
  const saleById = new Map(sales.map((sale) => [sale.id!, sale]))
  const dueEntries: Due[] = dues.filter((due) => saleById.has(due.saleId))
  const statuses = dueEntries.flatMap((due) => {
    const sale = saleById.get(due.saleId)
    if (!sale) return []
    const saleDues = dueEntries.filter((item) => item.saleId === sale.id)
    return dueStatuses(saleDues, paidBySale.get(sale.id!) ?? 0, now).filter(
      (status) => status.due.id === due.id,
    )
  })
  const overdue = statuses.filter(
    (status) => status.overdue && status.remaining > 0 && status.due.dueDate <= endOfDay(now),
  )

  const current = metrics(currentMonth.from, currentMonth.to)
  const previous = metrics(previousMonth.from, previousMonth.to)
  const changePercent =
    previous.salesTotal > 0
      ? ((current.salesTotal - previous.salesTotal) / previous.salesTotal) * 100
      : null

  return {
    rangeLabel: rangeLabel(currentMonth.from, currentMonth.to),
    monthStart: currentMonth.from,
    current,
    previous,
    changePercent,
    topDebtors: debtors.slice(0, 5),
    overdueDues: {
      count: overdue.length,
      amount: sum(overdue.map((status) => status.remaining)),
    },
  }
}

/* -------------------------------- ابزارها -------------------------------- */

async function loadAll() {
  const [sales, payments, customers, items, sellers, settings, dues] = await Promise.all([
    db.sales.filter((sale) => !sale.deletedAt).toArray(),
    db.payments.filter((payment) => !payment.deletedAt).toArray(),
    db.customers.filter((customer) => !customer.deletedAt).toArray(),
    db.saleItems.toArray(),
    db.sellers.toArray(),
    getSettings(),
    db.dues.filter((due) => !due.deletedAt).toArray(),
  ])
  return { sales, payments, customers, items, sellers, settings, dues }
}

function customerFilterIds(name: string, customers: Awaited<ReturnType<typeof loadAll>>['customers']) {
  const matches = suggestCustomers(name, customers, 5)
  return new Set(matches.map((match) => match.customer.id!))
}

export async function executeTool(
  name: string,
  args: Record<string, unknown> = {},
): Promise<ToolResult> {
  const { sales, payments, customers, items, sellers, settings, dues } = await loadAll()
  const currency = settings.currency
  const now = Date.now()
  const source = (label: string, range: string): ToolSource => ({ label, range })

  switch (name) {
    case 'getSalesSummary': {
      const range = resolveToolRange(args, 'month', now)
      let filtered = sales.filter((sale) => inRange(sale.saleDate, range.start, range.end))
      if (typeof args.customerName === 'string' && args.customerName.trim()) {
        const ids = customerFilterIds(args.customerName, customers)
        filtered = filtered.filter((sale) => ids.has(sale.customerId))
      }
      if (typeof args.sellerName === 'string' && args.sellerName.trim()) {
        const ids = new Set(
          sellers
            .filter((seller) => normalizePersonName(seller.name).includes(normalizePersonName(args.sellerName as string)))
            .map((seller) => seller.id!),
        )
        filtered = filtered.filter((sale) => ids.has(sale.sellerId))
      }
      const total = sum(filtered.map((sale) => sale.total))
      const commission = sum(filtered.map((sale) => sale.commissionAmount))
      return {
        name,
        args,
        summary: `در بازه ${range.label}، ${toFaDigits(filtered.length)} فاکتور به مبلغ ${formatMoney(
          total,
          currency,
        )} ثبت شده و کمیسیون آن ${formatMoney(commission, currency)} است.`,
        source: source('گزارش فروش', range.label),
        data: {
          salesCount: filtered.length,
          totalSales: total,
          commissionTotal: commission,
          period: range.label,
        },
      }
    }

    case 'getCommissionSummary': {
      const range = resolveToolRange(args, 'month', now)
      const filtered = sales.filter((sale) => inRange(sale.saleDate, range.start, range.end))
      const selfIds = new Set(sellers.filter((seller) => seller.isSelf).map((seller) => seller.id!))
      const selfSales = filtered.filter((sale) => selfIds.has(sale.sellerId))
      const otherSales = filtered.filter((sale) => !selfIds.has(sale.sellerId))
      const total = sum(filtered.map((sale) => sale.commissionAmount))
      return {
        name,
        args,
        summary: `کمیسیون شما در بازه ${range.label} برابر ${formatMoney(
          total,
          currency,
        )} است؛ از فروش خودتان ${formatMoney(
          sum(selfSales.map((sale) => sale.commissionAmount)),
          currency,
        )} و از فروش دیگران ${formatMoney(
          sum(otherSales.map((sale) => sale.commissionAmount)),
          currency,
        )}.`,
        source: source('گزارش کمیسیون', range.label),
        data: {
          commissionTotal: total,
          selfCommission: sum(selfSales.map((sale) => sale.commissionAmount)),
          otherCommission: sum(otherSales.map((sale) => sale.commissionAmount)),
          salesCount: filtered.length,
          period: range.label,
        },
      }
    }

    case 'getCustomerBalance': {
      const query = typeof args.name === 'string' ? args.name.trim() : ''
      if (!query) {
        return {
          name,
          args,
          summary: 'نام مشتری مشخص نشده بود.',
          source: source('صورتحساب مشتری', 'همه تاریخ‌ها'),
          data: { found: false },
        }
      }
      const matches = suggestCustomers(query, customers, 3)
      if (!matches.length) {
        return {
          name,
          args,
          summary: `مشتری با نام «${query}» پیدا نشد.`,
          source: source('صورتحساب مشتری', 'همه تاریخ‌ها'),
          data: { found: false, query },
        }
      }
      const totals = customerTotals(sales, payments)
      const paidBySale = paymentsBySale(payments)
      const results = matches.map((match) => {
        const entry = totals.get(match.customer.id!) ?? { totalSales: 0, totalPaid: 0 }
        const customerDues = dues.filter((due) => due.customerId === match.customer.id)
        const overdue = customerDues
          .flatMap((due) => {
            const sale = sales.find((item) => item.id === due.saleId)
            if (!sale) return []
            return dueStatuses(
              customerDues.filter((item) => item.saleId === sale.id),
              paidBySale.get(sale.id!) ?? 0,
              now,
            ).filter((status) => status.due.id === due.id)
          })
          .filter((status) => status.overdue && status.remaining > 0)
        return {
          name: match.customer.name,
          totalSales: entry.totalSales,
          totalPaid: entry.totalPaid,
          balance: customerBalance(entry.totalSales, entry.totalPaid),
          overdueDueAmount: sum(overdue.map((status) => status.remaining)),
        }
      })
      const first = results[0]
      return {
        name,
        args,
        summary: `${first.name}: مجموع خرید ${formatMoney(
          first.totalSales,
          currency,
        )}، پرداخت ${formatMoney(first.totalPaid, currency)} و مانده بدهی ${formatMoney(
          first.balance,
          currency,
        )}.`,
        source: source('صورتحساب مشتری', 'همه تاریخ‌ها'),
        data: { found: true, customers: results },
      }
    }

    case 'getPosPayments': {
      const range = resolveToolRange(args, 'today', now)
      const posFilter = typeof args.pos === 'string' ? args.pos.trim() : ''
      const methodFilter = typeof args.method === 'string' ? args.method.trim() : ''
      const filtered = payments.filter((payment) => {
        if (!inRange(payment.paymentDate, range.start, range.end)) return false
        if (posFilter && payment.posName !== posFilter) return false
        if (methodFilter && payment.method !== methodFilter) return false
        return true
      })
      const groups = new Map<string, { pos: string; method: string; total: number; count: number }>()
      for (const payment of filtered) {
        const key = `${payment.method}|${payment.posName}`
        const entry = groups.get(key) ?? {
          pos: payment.posName,
          method: payment.method,
          total: 0,
          count: 0,
        }
        entry.total += payment.amount
        entry.count += 1
        groups.set(key, entry)
      }
      const total = sum(filtered.map((payment) => payment.amount))
      const parts = Array.from(groups.values())
        .sort((a, b) => b.total - a.total)
        .map(
          (group) =>
            `${group.pos ? `پوز ${group.pos}` : group.method} ${formatMoney(group.total, currency)} (${toFaDigits(
              group.count,
            )} پرداخت)`,
        )
      return {
        name,
        args,
        summary: `در بازه ${range.label} جمع پرداخت‌ها ${formatMoney(total, currency)} است${
          parts.length ? `؛ ${parts.join('، ')}` : ''
        }.`,
        source: source('گزارش پرداخت‌ها به تفکیک پوز', range.label),
        data: { total, groups: Array.from(groups.values()), period: range.label },
      }
    }

    case 'getDebtors': {
      const limit = Math.max(1, Math.min(50, Number(args.limit) || 10))
      const minBalance = Number(args.minBalance) || 0
      const totals = customerTotals(sales, payments)
      const rows = customers
        .map((customer) => {
          const entry = totals.get(customer.id!) ?? { totalSales: 0, totalPaid: 0 }
          return {
            name: customer.name,
            balance: customerBalance(entry.totalSales, entry.totalPaid),
            totalSales: entry.totalSales,
            totalPaid: entry.totalPaid,
          }
        })
        .filter((row) => row.balance > minBalance)
        .sort((a, b) => b.balance - a.balance)
        .slice(0, limit)
      return {
        name,
        args,
        summary: rows.length
          ? `${toFaDigits(rows.length)} مشتری بدهکار هستند؛ بیشترین بدهی: ${rows
              .slice(0, 3)
              .map((row) => `${row.name} ${formatMoney(row.balance, currency)}`)
              .join('، ')}.`
          : 'مشتری بدهکاری وجود ندارد.',
        source: source('گزارش بدهی مشتری‌ها', 'همه تاریخ‌ها'),
        data: { debtors: rows, totalBalance: sum(rows.map((row) => row.balance)) },
      }
    }

    case 'getTopProducts': {
      const range = resolveToolRange(args, 'month', now)
      const limit = Math.max(1, Math.min(20, Number(args.limit) || 5))
      const saleIds = new Set(
        sales
          .filter((sale) => inRange(sale.saleDate, range.start, range.end))
          .map((sale) => sale.id!),
      )
      const map = new Map<string, { name: string; quantity: number; total: number }>()
      for (const item of items) {
        if (!saleIds.has(item.saleId)) continue
        const entry = map.get(item.productNameSnapshot) ?? {
          name: item.productNameSnapshot,
          quantity: 0,
          total: 0,
        }
        entry.quantity += item.quantity
        entry.total += item.rowTotal
        map.set(item.productNameSnapshot, entry)
      }
      const top = Array.from(map.values())
        .sort((a, b) => b.total - a.total)
        .slice(0, limit)
      return {
        name,
        args,
        summary: top.length
          ? `پرفروش‌ترین کالا در بازه ${range.label}: ${top
              .map((row) => `${row.name} ${formatMoney(row.total, currency)}`)
              .join('، ')}.`
          : `در بازه ${range.label} فروشی ثبت نشده است.`,
        source: source('گزارش فروش به تفکیک کالا', range.label),
        data: { products: top, period: range.label },
      }
    }

    case 'getMonthlySummary': {
      const offset = Number(args.monthOffset) || 0
      const summary = await buildMonthlySummary(offset, now)
      return {
        name,
        args,
        summary: `در ${summary.rangeLabel} فروش ${formatMoney(
          summary.current.salesTotal,
          currency,
        )}، کمیسیون ${formatMoney(
          summary.current.commissionTotal,
          currency,
        )} و وصولی ${formatMoney(
          summary.current.paymentsTotal,
          currency,
        )} بوده است. ماه قبل فروش ${formatMoney(summary.previous.salesTotal, currency)} بود.`,
        source: source('خلاصه ماهانه', summary.rangeLabel),
        data: summary as unknown as Record<string, unknown>,
      }
    }

    case 'getDuesSummary': {
      const days = Math.max(0, Math.min(90, Number(args.days) || 7))
      const paidBySale = paymentsBySale(payments)
      const saleById = new Map(sales.map((sale) => [sale.id!, sale]))
      const entries = []
      for (const sale of sales) {
        const saleDues = dues.filter((due) => due.saleId === sale.id)
        if (!saleDues.length) continue
        const statuses = dueStatuses(saleDues, paidBySale.get(sale.id!) ?? 0, now)
        for (const status of statuses) {
          if (status.remaining <= 0) continue
          if (status.due.dueDate > endOfDay(addDays(now, days))) continue
          entries.push({
            invoiceNo: sale.invoiceNo,
            customerName:
              customers.find((customer) => customer.id === sale.customerId)?.name ?? 'مشتری',
            dueDate: formatJalali(status.due.dueDate, 'long'),
            remaining: status.remaining,
            overdue: status.overdue,
          })
        }
      }
      entries.sort((a, b) => a.remaining - b.remaining)
      const total = sum(entries.map((entry) => entry.remaining))
      return {
        name,
        args,
        summary: `${toFaDigits(entries.length)} قسط تا ${toFaDigits(days)} روز آینده سررسید دارد؛ جمع مبلغ ${formatMoney(
          total,
          currency,
        )}.`,
        source: source('گزارش سررسید اقساط', `تا ${toFaDigits(days)} روز آینده`),
        data: { dues: entries, count: entries.length, amount: total },
      }
    }

    default:
      return {
        name,
        args,
        summary: `ابزار «${name}» در دسترس نیست.`,
        source: source('ابزار نامعتبر', '—'),
        data: { error: 'unknown_tool' },
      }
  }
}

/** خلاصه متنی بدون هوش مصنوعی برای وقتی سرویس در دسترس نیست */
export async function localMonthlySummaryText(monthOffset = 0): Promise<string> {
  const settings = await getSettings()
  const data = await buildMonthlySummary(monthOffset)
  const currency = settings.currency
  const change =
    data.changePercent === null
      ? 'مقایسه ممکن نیست چون ماه قبل فروشی ثبت نشده بود.'
      : data.changePercent >= 0
        ? `فروش نسبت به ماه قبل ${formatPercent(Math.abs(data.changePercent))} افزایش داشته است.`
        : `فروش نسبت به ماه قبل ${formatPercent(Math.abs(data.changePercent))} کاهش داشته است.`
  return [
    `خلاصه ${data.rangeLabel}:`,
    `فروش ${formatMoney(data.current.salesTotal, currency)} در ${toFaDigits(
      data.current.salesCount,
    )} فاکتور، کمیسیون ${formatMoney(data.current.commissionTotal, currency)}.`,
    `وصولی ${formatMoney(data.current.paymentsTotal, currency)} در ${toFaDigits(
      data.current.paymentsCount,
    )} پرداخت.`,
    change,
    data.topDebtors.length
      ? `بیشترین بدهی‌ها: ${data.topDebtors
          .map((debtor) => `${debtor.name} ${formatMoney(debtor.balance, currency)}`)
          .join('، ')}.`
      : 'مشتری بدهکاری ثبت نشده است.',
    data.overdueDues.count
      ? `${toFaDigits(data.overdueDues.count)} قسط معوق با جمع ${formatMoney(
          data.overdueDues.amount,
          currency,
        )} وجود دارد.`
      : 'قسط معوقی وجود ندارد.',
  ].join(' ')
}

export function formatToolNumber(value: number, currency: Parameters<typeof formatMoney>[1]): string {
  return Number.isInteger(value) ? formatMoney(value, currency) : `${formatNumber(value)} ${currency === 'rial' ? 'ریال' : 'تومان'}`
}
