import { db } from '../../db/db'
import type { AiProfile } from '../../db/types'
import { getSettings } from '../../db/queries'
import { formatJalali } from '../jalali'
import { formatMoney } from '../format'
import { dueStatuses } from '../dues'
import { paymentsBySale } from '../stats'
import { chatCompletion, describeAiError, AiError } from './client'
import { buildMonthlySummary, localMonthlySummaryText } from './tools'
import { recordAiRequest } from './usage'

export interface OverdueCustomer {
  customerId: number
  name: string
  amount: number
  daysOverdue: number
  dueDate: number
  invoiceNos: string[]
}

/** محاسبه محلی اقساط معوق؛ مدل در این مرحله دخالتی ندارد */
export async function getOverdueCustomers(now = Date.now()): Promise<OverdueCustomer[]> {
  const [dues, sales, payments, customers] = await Promise.all([
    db.dues.filter((due) => !due.deletedAt).toArray(),
    db.sales.filter((sale) => !sale.deletedAt).toArray(),
    db.payments.filter((payment) => !payment.deletedAt).toArray(),
    db.customers.filter((customer) => !customer.deletedAt).toArray(),
  ])
  const paidBySale = paymentsBySale(payments)
  const saleById = new Map(sales.map((sale) => [sale.id!, sale]))
  const map = new Map<number, OverdueCustomer>()

  for (const sale of sales) {
    const saleDues = dues.filter((due) => due.saleId === sale.id)
    if (!saleDues.length) continue
    const statuses = dueStatuses(saleDues, paidBySale.get(sale.id!) ?? 0, now)
    for (const status of statuses) {
      if (!status.overdue || status.remaining <= 0) continue
      const customer = customers.find((item) => item.id === sale.customerId)
      if (!customer) continue
      const days = Math.max(
        1,
        Math.floor((now - status.due.dueDate) / (24 * 60 * 60 * 1000)),
      )
      const entry = map.get(customer.id!) ?? {
        customerId: customer.id!,
        name: customer.name,
        amount: 0,
        daysOverdue: days,
        dueDate: status.due.dueDate,
        invoiceNos: [],
      }
      entry.amount += status.remaining
      entry.daysOverdue = Math.max(entry.daysOverdue, days)
      entry.dueDate = Math.min(entry.dueDate, status.due.dueDate)
      if (!entry.invoiceNos.includes(sale.invoiceNo)) entry.invoiceNos.push(sale.invoiceNo)
      map.set(customer.id!, entry)
    }
  }
  return Array.from(map.values()).sort((a, b) => b.amount - a.amount)
}

export function localReminderText(
  data: OverdueCustomer,
  storeName: string,
  currency: 'toman' | 'rial',
): string {
  return `سلام ${data.name} عزیز،
امیدوارم خوب باشید. یادآوری می‌کنم قسط مربوط به فاکتور ${data.invoiceNos.join(
    '، ',
  )} با مبلغ ${formatMoney(data.amount, currency)} از تاریخ ${formatJalali(
    data.dueDate,
    'long',
  )} سررسید شده است. لطفاً در اولین فرصت نسبت به تسویه اقدام کنید.
اگر پرداخت کرده‌اید یا هماهنگی لازم دارید، خوشحال می‌شوم مطلع شوم.
با احترام، ${storeName}`
}

export async function generateReminderMessage(
  profile: AiProfile | null,
  data: OverdueCustomer,
  deps: { chat?: typeof chatCompletion } = {},
): Promise<{ text: string; usedAi: boolean; error?: string }> {
  const settings = await getSettings()
  const fallback = localReminderText(data, settings.storeName, settings.currency)
  if (!profile) return { text: fallback, usedAi: false }

  const started = Date.now()
  try {
    const chat = deps.chat ?? chatCompletion
    const response = await chat({
      profile,
      messages: [
        {
          role: 'system',
          content:
            'یک پیام یادآوری مؤدبانه و کوتاه فارسی برای مشتری بنویس. فقط از اعداد و تاریخ داده‌شده استفاده کن و هیچ عدد جدیدی نساز. ارسال خودکار نکن.',
        },
        {
          role: 'user',
          content: `نام مشتری: ${data.name}
مبلغ قسط معوق: ${formatMoney(data.amount, settings.currency)}
تاریخ سررسید: ${formatJalali(data.dueDate, 'long')}
روزهای تأخیر: ${data.daysOverdue}
شماره فاکتورها: ${data.invoiceNos.join('، ')}
نام فروشگاه: ${settings.storeName}`,
        },
      ],
      temperature: 0.4,
      maxTokens: 400,
      timeoutMs: 30000,
    })
    await recordAiRequest({
      kind: 'reminder',
      profile,
      model: profile.model,
      status: 'success',
      usage: response.usage,
      durationMs: Date.now() - started,
    })
    const text = response.content.trim()
    return { text: text || fallback, usedAi: !!text }
  } catch (error) {
    await recordAiRequest({
      kind: 'reminder',
      profile,
      model: profile.model,
      status: 'error',
      errorCode: error instanceof AiError ? error.code : 'badResponse',
      durationMs: Date.now() - started,
    })
    return { text: fallback, usedAi: false, error: describeAiError(error) }
  }
}

export async function generateMonthlySummary(
  profile: AiProfile | null,
  monthOffset = 0,
  deps: { chat?: typeof chatCompletion } = {},
): Promise<{ text: string; usedAi: boolean; error?: string; localText: string }> {
  const settings = await getSettings()
  const data = await buildMonthlySummary(monthOffset)
  const localText = await localMonthlySummaryText(monthOffset)
  if (!profile) return { text: localText, usedAi: false, localText }

  const started = Date.now()
  try {
    const chat = deps.chat ?? chatCompletion
    const response = await chat({
      profile,
      messages: [
        {
          role: 'system',
          content:
            'یک خلاصه ماهانه کوتاه و حرفه‌ای فارسی بنویس. همه اعداد از داده تأییدشده است؛ هیچ عددی را محاسبه یا تغییر نده و عدد جدید نساز. مقایسه با ماه قبل و بدهکاران و اقساط معوق را در صورت وجود ذکر کن.',
        },
        {
          role: 'user',
          content: JSON.stringify({
            بازه: data.rangeLabel,
            فروش: data.current.salesTotal,
            تعداد_فاکتور: data.current.salesCount,
            کمیسیون: data.current.commissionTotal,
            وصولی: data.current.paymentsTotal,
            فروش_ماه_قبل: data.previous.salesTotal,
            تغییر_درصد: data.changePercent,
            بدهکاران: data.topDebtors,
            اقساط_معوق: data.overdueDues,
            واحد_پول: settings.currency === 'rial' ? 'ریال' : 'تومان',
          }),
        },
      ],
      temperature: 0.3,
      maxTokens: 500,
      timeoutMs: 30000,
    })
    await recordAiRequest({
      kind: 'summary',
      profile,
      model: profile.model,
      status: 'success',
      usage: response.usage,
      durationMs: Date.now() - started,
    })
    const text = response.content.trim()
    return { text: text || localText, usedAi: !!text, localText }
  } catch (error) {
    await recordAiRequest({
      kind: 'summary',
      profile,
      model: profile.model,
      status: 'error',
      errorCode: error instanceof AiError ? error.code : 'badResponse',
      durationMs: Date.now() - started,
    })
    return { text: localText, usedAi: false, error: describeAiError(error), localText }
  }
}
