import { db } from '../../db/db'
import type { ImportRow } from '../../db/types'
import { addPayment, createSale, getSettings, saveCustomer } from '../../db/queries'
import { combineJalaliDateTime } from '../jalali'
import { parseJalali } from '../jalali'
import { normalizePersonName } from './matching'
import { normalizeJalaliText } from './extract'

export interface CommitResult {
  sales: number
  payments: number
  customers: number
  errors: string[]
}

export interface RowValidation {
  ok: boolean
  reason: string
}

/** اعتبارسنجی یک ردیف تأییدشده پیش از تبدیل به فاکتور/پرداخت */
export function validateImportRow(row: Pick<ImportRow, 'kind' | 'amount' | 'dateText' | 'customerName' | 'customerId' | 'productName' | 'model'>): RowValidation {
  if (!row.kind) return { ok: false, reason: 'نوع ردیف (فروش/پرداخت) مشخص نیست' }
  if (!row.amount || row.amount <= 0) return { ok: false, reason: 'مبلغ معتبر ندارد' }
  if (!normalizeJalaliText(row.dateText) || !parseJalali(normalizeJalaliText(row.dateText))) {
    return { ok: false, reason: 'تاریخ معتبر ندارد' }
  }
  if (!row.customerId && !row.customerName.trim()) {
    return { ok: false, reason: 'نام مشتری ندارد' }
  }
  if (row.kind === 'sale' && !(row.productName || row.model).trim()) {
    return { ok: false, reason: 'نام کالا ندارد' }
  }
  return { ok: true, reason: '' }
}

/**
 * ثبت فقط ردیف‌های «تأییدشده» یک صفحه.
 * هیچ داده‌ای از عکس بدون status=approved ساخته نمی‌شود.
 */
export async function commitApprovedRows(pageId: number, now = Date.now()): Promise<CommitResult> {
  const page = await db.importPages.get(pageId)
  if (!page) throw new Error('صفحه پیدا نشد')
  if (page.status === 'processing') throw new Error('این صفحه هنوز در حال پردازش است')

  const rows = (await db.importRows.where('pageId').equals(pageId).toArray()).filter(
    (row) => row.status === 'approved',
  )
  const result: CommitResult = { sales: 0, payments: 0, customers: 0, errors: [] }
  if (!rows.length) return result

  const [settings, sellers, customers, attachment] = await Promise.all([
    getSettings(),
    db.sellers.filter((seller) => seller.active).toArray(),
    db.customers.filter((customer) => !customer.deletedAt).toArray(),
    page.attachmentId ? db.attachments.get(page.attachmentId) : Promise.resolve(undefined),
  ])

  const selfSeller = sellers.find((seller) => seller.isSelf) ?? sellers[0]
  if (!selfSeller?.id) {
    throw new Error('فروشنده فعالی ثبت نشده است؛ ابتدا در تنظیمات فروشنده اضافه کنید')
  }

  for (const row of rows) {
    const validation = validateImportRow(row)
    if (!validation.ok) {
      result.errors.push(`ردیف ${row.id}: ${validation.reason}`)
      continue
    }
    const dateText = normalizeJalaliText(row.dateText)
    const saleDate = combineJalaliDateTime(dateText, row.timeText || '12:00')
    if (saleDate === null) {
      result.errors.push(`ردیف ${row.id}: تاریخ قابل تبدیل نبود`)
      continue
    }

    try {
      let customerId = row.customerId
      if (!customerId) {
        const normalized = normalizePersonName(row.customerName)
        const existing = customers.find(
          (customer) => normalizePersonName(customer.name) === normalized,
        )
        if (existing?.id) {
          customerId = existing.id
        } else {
          customerId = await saveCustomer({
            name: row.customerName.trim(),
            phone: '',
            address: '',
            note: `ایجادشده از ورود عکس (صفحه ${page.fileName})`,
          })
          result.customers += 1
          customers.push({
            id: customerId,
            name: row.customerName,
            phone: '',
            address: '',
            note: '',
            createdAt: now,
            updatedAt: now,
          })
        }
      }

      const noteParts = [`ورود از عکس صفحه «${page.fileName}»`]
      if (row.personName) noteParts.push(`نام فرد در دفتر: ${row.personName}`)
      if (row.unclear.length) noteParts.push(`موارد نامشخص: ${row.unclear.join('، ')}`)
      if (row.amountText) noteParts.push(`متن مبلغ: ${row.amountText}`)
      if (row.percent !== null) noteParts.push(`درصد نوشته‌شده در دفتر: ${row.percent}٪`)
      if (row.posName && row.kind === 'sale') noteParts.push(`پوز/بانک: ${row.posName}`)
      const note = noteParts.join(' | ')

      if (row.kind === 'sale') {
        const productName = [row.productName, row.model].filter(Boolean).join(' — ')
        await createSale({
          customerId,
          sellerId: selfSeller.id,
          saleDate,
          items: [
            {
              productId: null,
              productNameSnapshot: productName,
              quantity: 1,
              unitPrice: row.amount!,
              rowDiscount: 0,
            },
          ],
          discount: 0,
          paymentType: 'cash',
          note,
          installmentPlan: null,
          attachmentId: attachment?.id,
          sourcePageId: pageId,
        })
        result.sales += 1
      } else {
        await addPayment({
          customerId,
          saleId: null,
          amount: row.amount!,
          paymentDate: saleDate,
          method: row.posName ? 'pos' : 'cash',
          posName: row.posName,
          note,
          attachmentId: attachment?.id,
          sourcePageId: pageId,
        })
        result.payments += 1
      }

      await db.importRows.update(row.id!, { status: 'committed', updatedAt: now })
    } catch (error) {
      result.errors.push(
        `ردیف ${row.id}: ${error instanceof Error ? error.message : 'ثبت انجام نشد'}`,
      )
    }
  }

  void settings
  const remaining = (await db.importRows.where('pageId').equals(pageId).toArray()).filter(
    (row) => row.status === 'approved' || row.status === 'pending',
  )
  await db.importPages.update(pageId, {
    status: 'reviewed',
    error: result.errors.length ? `${result.errors.length} ردیف ثبت نشد` : '',
    updatedAt: now,
  })
  void remaining
  return result
}
