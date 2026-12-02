import { db } from '../db/db'
import { logAudit } from '../db/queries'
import type {
  Attachment,
  AuditLog,
  Customer,
  Due,
  Payment,
  Product,
  Sale,
  SaleItem,
  Seller,
  Setting,
} from '../db/types'

const BACKUP_APP = 'hesabdar-foroush'
const BACKUP_VERSION = 2

interface BackupData {
  customers: Customer[]
  products: Product[]
  sellers: Seller[]
  sales: Sale[]
  saleItems: SaleItem[]
  payments: Payment[]
  settings: Setting[]
  auditLogs: AuditLog[]
  dues: Due[]
  attachments: Attachment[]
}

interface BackupPayload {
  app: string
  formatVersion: number
  exportedAt: string
  data: BackupData
}

const REQUIRED_TABLES = [
  'customers',
  'products',
  'sellers',
  'sales',
  'saleItems',
  'payments',
  'settings',
  'auditLogs',
] as const

/**
 * پشتیبان شامل داده‌های حسابداری، اقساط و عکس‌هاست.
 * پروفایل‌های هوش مصنوعی و کلید API هرگز در پشتیبان قرار نمی‌گیرند.
 */
export async function createBackupJson(): Promise<string> {
  const [
    customers,
    products,
    sellers,
    sales,
    saleItems,
    payments,
    settings,
    auditLogs,
    dues,
    attachments,
  ] = await Promise.all([
    db.customers.toArray(),
    db.products.toArray(),
    db.sellers.toArray(),
    db.sales.toArray(),
    db.saleItems.toArray(),
    db.payments.toArray(),
    db.settings.toArray(),
    db.auditLogs.toArray(),
    db.dues.toArray(),
    db.attachments.toArray(),
  ])

  const payload: BackupPayload = {
    app: BACKUP_APP,
    formatVersion: BACKUP_VERSION,
    exportedAt: new Date().toISOString(),
    data: {
      customers,
      products,
      sellers,
      sales,
      saleItems,
      payments,
      settings,
      auditLogs,
      dues,
      attachments,
    },
  }
  return JSON.stringify(payload, null, 2)
}

export interface RestoreResult {
  counts: Record<string, number>
}

function readArray<T>(data: BackupData, key: keyof BackupData, optional: boolean): T[] {
  const value = data[key]
  if (value === undefined || value === null) {
    if (optional) return []
    throw new Error(`فایل پشتیبان ناقص است: ${key}`)
  }
  if (!Array.isArray(value)) throw new Error(`فایل پشتیبان ناقص است: ${key}`)
  return value as T[]
}

/** بازیابی کامل؛ فقط پس از تأیید کاربر فراخوانی می‌شود */
export async function restoreBackupJson(text: string): Promise<RestoreResult> {
  let payload: BackupPayload
  try {
    payload = JSON.parse(text)
  } catch {
    throw new Error('فایل انتخاب‌شده JSON معتبر نیست')
  }

  if (!payload || payload.app !== BACKUP_APP) {
    throw new Error('این فایل، پشتیبان این برنامه نیست')
  }
  if (typeof payload.formatVersion !== 'number' || payload.formatVersion > BACKUP_VERSION) {
    throw new Error('نسخه فایل پشتیبان پشتیبانی نمی‌شود')
  }
  if (!payload.data) throw new Error('فایل پشتیبان داده‌ای ندارد')

  const data = payload.data
  for (const key of REQUIRED_TABLES) readArray(data, key, false)
  const isLegacy = payload.formatVersion < 2
  const dues = readArray<Due>(data, 'dues', isLegacy)
  const attachments = readArray<Attachment>(data, 'attachments', isLegacy)

  const counts: Record<string, number> = {}
  const values: Record<string, unknown[]> = {
    customers: data.customers ?? [],
    products: data.products ?? [],
    sellers: data.sellers ?? [],
    sales: data.sales ?? [],
    saleItems: data.saleItems ?? [],
    payments: data.payments ?? [],
    settings: data.settings ?? [],
    auditLogs: data.auditLogs ?? [],
    dues,
    attachments,
  }

  await db.transaction(
    'rw',
    [
      db.customers,
      db.products,
      db.sellers,
      db.sales,
      db.saleItems,
      db.payments,
      db.settings,
      db.auditLogs,
      db.dues,
      db.attachments,
      db.importPages,
      db.importRows,
    ],
    async () => {
      await Promise.all([
        db.customers.clear(),
        db.products.clear(),
        db.sellers.clear(),
        db.sales.clear(),
        db.saleItems.clear(),
        db.payments.clear(),
        db.settings.clear(),
        db.auditLogs.clear(),
        db.dues.clear(),
        db.attachments.clear(),
        db.importPages.clear(),
        db.importRows.clear(),
      ])

      await db.customers.bulkAdd(data.customers)
      await db.products.bulkAdd(data.products)
      await db.sellers.bulkAdd(data.sellers)
      await db.sales.bulkAdd(data.sales)
      await db.saleItems.bulkAdd(data.saleItems)
      await db.payments.bulkAdd(data.payments)
      await db.settings.bulkAdd(data.settings)
      await db.auditLogs.bulkAdd(data.auditLogs)
      if (dues.length) await db.dues.bulkAdd(dues)
      if (attachments.length) await db.attachments.bulkAdd(attachments)

      counts.customers = data.customers.length
      counts.products = data.products.length
      counts.sales = data.sales.length
      counts.payments = data.payments.length
      counts.settings = data.settings.length
      counts.dues = dues.length
      counts.attachments = attachments.length
    },
  )

  await logAudit('backup', 'app', 'restore', null, counts)
  void values
  return { counts }
}

/** فایل پشتیبان از دستگاه انتخاب و متن آن خوانده می‌شود */
export function readFileAsText(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result ?? ''))
    reader.onerror = () => reject(new Error('خواندن فایل ممکن نشد'))
    reader.readAsText(file, 'utf-8')
  })
}
