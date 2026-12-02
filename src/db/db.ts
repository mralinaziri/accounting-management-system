import Dexie, { type Table } from 'dexie'
import type {
  AiProfile,
  AiRequestLog,
  AppStateRecord,
  Attachment,
  AuditLog,
  Customer,
  Due,
  ImportPage,
  ImportRow,
  Payment,
  Product,
  Sale,
  SaleItem,
  Seller,
  Setting,
} from './types'
import { DEFAULT_SETTINGS } from './defaults'

/**
 * دیتابیس محلی (IndexedDB).
 * هر نسخه‌ی جدید اسکیما باید با db.version(n+1).stores({...}).upgrade(...) اضافه شود
 * تا داده‌های قبلی کاربر مهاجرت کنند و از بین نروند.
 */
export class AppDatabase extends Dexie {
  customers!: Table<Customer, number>
  products!: Table<Product, number>
  sellers!: Table<Seller, number>
  sales!: Table<Sale, number>
  saleItems!: Table<SaleItem, number>
  payments!: Table<Payment, number>
  settings!: Table<Setting, string>
  auditLogs!: Table<AuditLog, number>
  dues!: Table<Due, number>
  aiProfiles!: Table<AiProfile, number>
  aiRequests!: Table<AiRequestLog, number>
  attachments!: Table<Attachment, number>
  importPages!: Table<ImportPage, number>
  importRows!: Table<ImportRow, number>
  appState!: Table<AppStateRecord, string>

  constructor() {
    super('hesabdar_foroush')
    this.version(1).stores({
      customers: '++id, name, phone, deletedAt, createdAt',
      products: '++id, name, brand, model, category, deletedAt',
      sellers: '++id, isSelf, active',
      sales: '++id, &invoiceNo, customerId, sellerId, saleDate, paymentType, deletedAt',
      saleItems: '++id, saleId, productId',
      payments: '++id, customerId, saleId, paymentDate, method, posName, deletedAt',
      settings: 'key',
      auditLogs: '++id, entity, entityId, createdAt',
    })
    this.version(2).stores({
      customers: '++id, name, phone, deletedAt, createdAt',
      products: '++id, name, brand, model, category, deletedAt',
      sellers: '++id, isSelf, active',
      sales: '++id, &invoiceNo, customerId, sellerId, saleDate, paymentType, deletedAt',
      saleItems: '++id, saleId, productId',
      payments: '++id, customerId, saleId, paymentDate, method, posName, deletedAt',
      settings: 'key',
      auditLogs: '++id, entity, entityId, createdAt',
      dues: '++id, saleId, customerId, dueDate, deletedAt',
      aiProfiles: '++id, name, active, createdAt',
      aiRequests: '++id, kind, status, createdAt',
      attachments: '++id, kind, createdAt',
      importPages: '++id, status, createdAt, attachmentId',
      importRows: '++id, pageId, status',
      appState: 'key',
    })
  }
}

export const db = new AppDatabase()

const SEED_SELLERS: Omit<Seller, 'id'>[] = [
  {
    name: 'خودم',
    isSelf: true,
    defaultCommissionRate: DEFAULT_SETTINGS.commissionSelf,
    active: true,
    createdAt: Date.now(),
  },
  {
    name: 'فروشنده دیگر',
    isSelf: false,
    defaultCommissionRate: DEFAULT_SETTINGS.commissionNormal,
    active: true,
    createdAt: Date.now(),
  },
]

/** باز کردن دیتابیس و مقداردهی اولیه تنظیمات و فروشنده‌ها */
export async function initDatabase(): Promise<void> {
  await db.open()

  const settingCount = await db.settings.count()
  if (settingCount === 0) {
    await db.settings.bulkPut(
      Object.entries(DEFAULT_SETTINGS).map(([key, value]) => ({
        key,
        value: JSON.stringify(value),
      })),
    )
  }

  const sellerCount = await db.sellers.count()
  if (sellerCount === 0) {
    await db.sellers.bulkAdd(SEED_SELLERS)
  }
}
