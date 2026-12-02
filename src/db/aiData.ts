import { db } from './db'
import type { Attachment, ImportPage, ImportRow } from './types'
import type { ExtractedLedgerRow } from '../lib/ai/extract'
import type { ProcessedImage } from '../lib/images'
import { suggestCustomers } from '../lib/ai/matching'

export async function saveAttachment(
  image: ProcessedImage,
  kind: Attachment['kind'],
): Promise<number> {
  return db.attachments.add({
    kind,
    fileName: image.fileName,
    mimeType: image.mimeType,
    originalDataUrl: image.originalDataUrl,
    compressedDataUrl: image.compressedDataUrl,
    width: image.width,
    height: image.height,
    size: image.size,
    createdAt: Date.now(),
  })
}

export async function createImportPage(attachmentId: number, fileName: string): Promise<number> {
  const timestamp = Date.now()
  return db.importPages.add({
    attachmentId,
    fileName,
    status: 'pending',
    error: '',
    rawResponse: '',
    createdAt: timestamp,
    updatedAt: timestamp,
  })
}

export async function getImportPage(id: number): Promise<ImportPage | undefined> {
  return db.importPages.get(id)
}

export async function listImportPages(): Promise<ImportPage[]> {
  return db.importPages.orderBy('createdAt').reverse().toArray()
}

export async function getImportRows(pageId: number): Promise<ImportRow[]> {
  return db.importRows.where('pageId').equals(pageId).toArray()
}

export async function updateImportPage(
  id: number,
  patch: Partial<ImportPage>,
): Promise<void> {
  await db.importPages.update(id, { ...patch, updatedAt: Date.now() })
}

/** جایگزینی ردیف‌های یک صفحه پیش از تأیید؛ هیچ فاکتور/پرداختی ساخته نمی‌شود */
export async function replaceImportRows(
  pageId: number,
  extracted: ExtractedLedgerRow[],
): Promise<void> {
  const existing = await db.importRows.where('pageId').equals(pageId).toArray()
  if (existing.some((row) => row.status === 'committed')) {
    throw new Error('این صفحه قبلاً ثبت شده و قابل پردازش مجدد نیست')
  }
  const customers = await db.customers.filter((customer) => !customer.deletedAt).toArray()
  const timestamp = Date.now()
  await db.transaction('rw', [db.importRows], async () => {
    await db.importRows.where('pageId').equals(pageId).delete()
    const records: ImportRow[] = extracted.map((row) => {
      const matches = row.customerName
        ? suggestCustomers(row.customerName, customers, 3)
        : []
      const exact = matches.find((match) => match.kind === 'exact')
      return {
        pageId,
        kind: row.kind,
        personName: row.personName,
        customerName: row.customerName,
        customerId: exact?.customer.id,
        productName: row.productName,
        model: row.model,
        amount: row.amount,
        amountText: row.amountText,
        currency: row.currency,
        percent: row.percent,
        dateText: row.dateText,
        timeText: row.timeText,
        posName: row.posName,
        confidence: row.confidence,
        unclear: row.unclear,
        status: 'pending',
        duplicate: false,
        duplicateReason: '',
        createdAt: timestamp,
        updatedAt: timestamp,
      }
    })
    if (records.length) await db.importRows.bulkAdd(records)
  })
}

export async function updateImportRow(
  id: number,
  patch: Partial<ImportRow>,
): Promise<void> {
  await db.importRows.update(id, { ...patch, updatedAt: Date.now() })
}

export async function deleteImportPage(id: number): Promise<void> {
  const page = await db.importPages.get(id)
  if (!page) return
  const rows = await db.importRows.where('pageId').equals(id).toArray()
  if (rows.some((row) => row.status === 'committed')) {
    throw new Error('این صفحه قبلاً ثبت شده و سند آن باید حفظ شود')
  }
  const attachmentId = page.attachmentId
  await db.transaction(
    'rw',
    [db.importPages, db.importRows, db.attachments, db.sales, db.payments],
    async () => {
    await db.importRows.where('pageId').equals(id).delete()
    await db.importPages.delete(id)
    const referencedSales = await db.sales.filter((sale) => sale.attachmentId === attachmentId).count()
    const referencedPayments = await db.payments
      .filter((payment) => payment.attachmentId === attachmentId)
      .count()
      if (!referencedSales && !referencedPayments) {
        await db.attachments.delete(attachmentId)
      }
    },
  )
}

export async function getAttachment(id: number | undefined): Promise<Attachment | undefined> {
  return id ? db.attachments.get(id) : undefined
}
