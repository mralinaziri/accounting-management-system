import 'fake-indexeddb/auto'
import { beforeEach, describe, expect, it } from 'vitest'
import { db } from '../db/db'
import { DEFAULT_SETTINGS } from '../db/defaults'
import type { ImportRow } from '../db/types'
import { commitApprovedRows, validateImportRow } from './ai/importCommit'
import { formatJalali, splitDateTime } from './jalali'

async function resetDatabase() {
  db.close()
  await db.delete()
  await db.open()
  await db.settings.bulkPut(
    Object.entries(DEFAULT_SETTINGS).map(([key, value]) => ({
      key,
      value: JSON.stringify(value),
    })),
  )
  await db.sellers.add({
    name: 'خودم',
    isSelf: true,
    defaultCommissionRate: DEFAULT_SETTINGS.commissionSelf,
    active: true,
    createdAt: Date.now(),
  })
}

async function createPage() {
  const attachmentId = await db.attachments.add({
    kind: 'ledger',
    fileName: 'page.jpg',
    mimeType: 'image/jpeg',
    originalDataUrl: 'data:image/jpeg;base64,AAAA',
    compressedDataUrl: 'data:image/jpeg;base64,AAAA',
    width: 10,
    height: 10,
    size: 4,
    createdAt: Date.now(),
  })
  return db.importPages.add({
    attachmentId,
    fileName: 'page.jpg',
    status: 'done',
    error: '',
    rawResponse: '',
    createdAt: Date.now(),
    updatedAt: Date.now(),
  })
}

function rowFactory(pageId: number, overrides: Partial<ImportRow>): Omit<ImportRow, 'id'> {
  const timestamp = Date.now()
  return {
    pageId,
    kind: 'sale',
    personName: '',
    customerName: 'آقای احمدی',
    productName: 'یخچال سامسونگ',
    model: 'RT50',
    amount: 45_000_000,
    amountText: '۴۵ میلیون',
    currency: 'toman',
    percent: null,
    dateText: formatJalali(Date.now()),
    timeText: '10:30',
    posName: '',
    confidence: 0.9,
    unclear: [],
    status: 'pending',
    duplicate: false,
    duplicateReason: '',
    createdAt: timestamp,
    updatedAt: timestamp,
    ...overrides,
  }
}

describe('ثبت ردیف‌های استخراج‌شده', () => {
  beforeEach(async () => {
    await resetDatabase()
  })

  it('ردیف در انتظار تأیید هیچ فاکتوری نمی‌سازد', async () => {
    const pageId = await createPage()
    await db.importRows.add(rowFactory(pageId, { status: 'pending' }))

    const result = await commitApprovedRows(pageId)

    expect(result.sales).toBe(0)
    expect(result.payments).toBe(0)
    expect(await db.sales.count()).toBe(0)
    expect(await db.customers.count()).toBe(0)
    expect(await db.payments.count()).toBe(0)
  })

  it('ردیف تأییدشده فروش می‌سازد، مشتری جدید ایجاد می‌کند و عکس را متصل می‌کند', async () => {
    const pageId = await createPage()
    const page = await db.importPages.get(pageId)
    await db.importRows.add(rowFactory(pageId, { status: 'approved' }))

    const result = await commitApprovedRows(pageId)

    expect(result.sales).toBe(1)
    expect(result.customers).toBe(1)
    const sales = await db.sales.toArray()
    expect(sales).toHaveLength(1)
    expect(sales[0].total).toBe(45_000_000)
    expect(sales[0].attachmentId).toBe(page?.attachmentId)
    expect(sales[0].sourcePageId).toBe(pageId)
    const customer = await db.customers.get(sales[0].customerId)
    expect(customer?.name).toBe('آقای احمدی')
    const updatedRows = await db.importRows.where('pageId').equals(pageId).toArray()
    expect(updatedRows[0].status).toBe('committed')
    expect((await db.importPages.get(pageId))?.status).toBe('reviewed')
  })

  it('ردیف تأییدشده پرداخت را با پوز و ساعت درست ثبت می‌کند', async () => {
    const pageId = await createPage()
    const customerId = await db.customers.add({
      name: 'احمدی',
      phone: '',
      address: '',
      note: '',
      createdAt: Date.now(),
      updatedAt: Date.now(),
    })
    await db.importRows.add(
      rowFactory(pageId, {
        kind: 'payment',
        customerId,
        customerName: 'احمدی',
        productName: '',
        model: '',
        amount: 2_000_000,
        amountText: '۲ م',
        timeText: '17:30',
        posName: 'ملت',
        status: 'approved',
      }),
    )

    const result = await commitApprovedRows(pageId)

    expect(result.payments).toBe(1)
    const payments = await db.payments.toArray()
    expect(payments).toHaveLength(1)
    expect(payments[0].amount).toBe(2_000_000)
    expect(payments[0].method).toBe('pos')
    expect(payments[0].posName).toBe('ملت')
    expect(splitDateTime(payments[0].paymentDate).time).toBe('17:30')
    expect(await db.sales.count()).toBe(0)
  })

  it('ردیف ردشده هرگز ثبت نمی‌شود', async () => {
    const pageId = await createPage()
    await db.importRows.add(rowFactory(pageId, { status: 'rejected' }))

    const result = await commitApprovedRows(pageId)
    expect(result.sales).toBe(0)
    expect(await db.sales.count()).toBe(0)
  })

  it('ردیف ناقص در اعتبارسنجی رد می‌شود', () => {
    expect(validateImportRow(rowFactory(1, { kind: null })).ok).toBe(false)
    expect(validateImportRow(rowFactory(1, { amount: null })).ok).toBe(false)
    expect(validateImportRow(rowFactory(1, { dateText: 'نامعتبر' })).ok).toBe(false)
    expect(validateImportRow(rowFactory(1, { customerName: '', customerId: undefined })).ok).toBe(false)
    expect(validateImportRow(rowFactory(1, { productName: '', model: '' })).ok).toBe(false)
    expect(validateImportRow(rowFactory(1, {})).ok).toBe(true)
  })
})
