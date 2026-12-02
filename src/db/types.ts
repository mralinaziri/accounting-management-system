import type { CommissionMode } from '../lib/calc'
import type { Currency } from '../lib/format'

export type PaymentMethod = 'cash' | 'pos' | 'cardToCard' | 'bankTransfer' | 'cheque' | 'other'
export type SalePaymentType = 'cash' | 'installment'

export interface Customer {
  id?: number
  name: string
  phone: string
  address: string
  note: string
  createdAt: number
  updatedAt: number
  deletedAt?: number
}

export interface Product {
  id?: number
  name: string
  brand: string
  model: string
  category: string
  defaultPrice: number
  note: string
  createdAt: number
  updatedAt: number
  deletedAt?: number
}

export interface Seller {
  id?: number
  name: string
  isSelf: boolean
  defaultCommissionRate: number
  active: boolean
  createdAt: number
}

export interface Sale {
  id?: number
  invoiceNo: string
  customerId: number
  sellerId: number
  saleDate: number
  subtotal: number
  discount: number
  total: number
  commissionRate: number
  commissionAmount: number
  paymentType: SalePaymentType
  note: string
  createdAt: number
  updatedAt: number
  deletedAt?: number
  /** عکس صفحه دفتر که این فاکتور از آن استخراج شده است */
  attachmentId?: number
  sourcePageId?: number
}

export interface SaleItem {
  id?: number
  saleId: number
  productId?: number
  productNameSnapshot: string
  quantity: number
  unitPrice: number
  rowDiscount: number
  rowTotal: number
}

export interface Payment {
  id?: number
  customerId: number
  saleId?: number
  amount: number
  paymentDate: number
  method: PaymentMethod
  posName: string
  referenceNo: string
  note: string
  createdAt: number
  updatedAt: number
  deletedAt?: number
  /** رسید پوز متصل به پرداخت */
  attachmentId?: number
  sourcePageId?: number
}

export interface Due {
  id?: number
  saleId: number
  customerId: number
  dueDate: number
  amount: number
  note: string
  createdAt: number
  updatedAt: number
  deletedAt?: number
}

export interface Setting {
  key: string
  value: string
}

export type AuditEntity =
  | 'customer'
  | 'product'
  | 'seller'
  | 'sale'
  | 'payment'
  | 'settings'
  | 'backup'
  | 'aiProfile'

export interface AuditLog {
  id?: number
  entity: AuditEntity
  entityId: string
  action: string
  oldValue: string
  newValue: string
  createdAt: number
}

export interface AppSettings {
  storeName: string
  storePhone: string
  storeAddress: string
  currency: Currency
  commissionNormal: number
  commissionSelf: number
  commissionMode: CommissionMode
  posList: string[]
  pinHash: string
  paymentMethods: PaymentMethod[]
  autoBackup: boolean
}

/* ------------------------------- هوش مصنوعی ------------------------------ */

export interface AiProfile {
  id?: number
  name: string
  baseUrl: string
  apiKey: string
  model: string
  visionModel: string
  active: boolean
  createdAt: number
  updatedAt: number
}

export type AiRequestKind =
  | 'test'
  | 'ledger'
  | 'receipt'
  | 'assistant'
  | 'quickEntry'
  | 'reminder'
  | 'summary'

export interface AiRequestLog {
  id?: number
  kind: AiRequestKind
  profileId?: number
  profileName: string
  model: string
  status: 'success' | 'error'
  errorCode?: string
  tokens: number
  promptTokens: number
  completionTokens: number
  durationMs: number
  createdAt: number
}

export interface Attachment {
  id?: number
  kind: 'ledger' | 'receipt'
  fileName: string
  mimeType: string
  originalDataUrl: string
  compressedDataUrl: string
  width: number
  height: number
  size: number
  createdAt: number
}

export type ImportPageStatus = 'pending' | 'processing' | 'done' | 'error' | 'reviewed'
export interface ImportPage {
  id?: number
  attachmentId: number
  fileName: string
  status: ImportPageStatus
  error: string
  rawResponse: string
  createdAt: number
  updatedAt: number
}

export type ImportRowKind = 'sale' | 'payment'
export type ImportRowStatus = 'pending' | 'approved' | 'rejected' | 'committed'
export interface ImportRow {
  id?: number
  pageId: number
  kind: ImportRowKind | null
  personName: string
  customerName: string
  customerId?: number
  productName: string
  model: string
  amount: number | null
  amountText: string
  currency: Currency | null
  percent: number | null
  dateText: string
  timeText: string
  posName: string
  confidence: number | null
  unclear: string[]
  status: ImportRowStatus
  duplicate: boolean
  duplicateReason: string
  createdAt: number
  updatedAt: number
}

export interface AppStateRecord {
  key: string
  value: unknown
}
