import { db } from './db'
import { mergeSettings } from './defaults'
import type {
  AppSettings,
  AuditEntity,
  Customer,
  Payment,
  PaymentMethod,
  Product,
  Sale,
  SaleItem,
  SalePaymentType,
  Seller,
} from './types'
import { commissionAmount, resolveCommissionRate, rowTotal, sumRowTotals } from '../lib/calc'
import { toJalali } from '../lib/jalali'
import { buildInstallmentDues } from '../lib/dues'

const now = () => Date.now()

export async function logAudit(
  entity: AuditEntity,
  entityId: number | string,
  action: string,
  oldValue: unknown,
  newValue: unknown,
): Promise<void> {
  await db.auditLogs.add({
    entity,
    entityId: String(entityId),
    action,
    oldValue: oldValue == null ? '' : JSON.stringify(oldValue),
    newValue: newValue == null ? '' : JSON.stringify(newValue),
    createdAt: now(),
  })
}

export async function getSettings(): Promise<AppSettings> {
  return mergeSettings(await db.settings.toArray())
}

export async function saveSettings(patch: Partial<AppSettings>): Promise<void> {
  const entries = Object.entries(patch).filter(([, value]) => value !== undefined)
  await db.settings.bulkPut(
    entries.map(([key, value]) => ({ key, value: JSON.stringify(value) as string })),
  )
  const auditPatch = patch.pinHash
    ? { ...patch, pinHash: patch.pinHash ? '***' : '' }
    : patch
  await logAudit('settings', 'app', 'update', null, auditPatch)
}

/* ------------------------------ مشتری‌ها ------------------------------ */

export interface CustomerInput {
  id?: number
  name: string
  phone: string
  address: string
  note: string
}

export async function saveCustomer(input: CustomerInput): Promise<number> {
  const timestamp = now()
  const existing = input.id ? await db.customers.get(input.id) : undefined
  const record: Customer = {
    name: input.name.trim(),
    phone: input.phone.trim(),
    address: input.address.trim(),
    note: input.note.trim(),
    createdAt: existing?.createdAt ?? timestamp,
    updatedAt: timestamp,
  }
  if (input.id) {
    await db.customers.update(input.id, record)
    await logAudit('customer', input.id, 'update', existing, record)
    return input.id
  }
  const id = await db.customers.add(record)
  await logAudit('customer', id, 'create', null, record)
  return id
}

export async function deleteCustomer(id: number): Promise<void> {
  const old = await db.customers.get(id)
  if (!old) throw new Error('مشتری یافت نشد')
  const timestamp = now()
  await db.customers.update(id, { deletedAt: timestamp, updatedAt: timestamp })
  await logAudit('customer', id, 'delete', old, { deletedAt: timestamp })
}

/* ------------------------------- کالاها ------------------------------- */

export interface ProductInput {
  id?: number
  name: string
  brand: string
  model: string
  category: string
  defaultPrice: number
  note: string
}

export async function saveProduct(input: ProductInput): Promise<number> {
  const timestamp = now()
  const existing = input.id ? await db.products.get(input.id) : undefined
  const record: Product = {
    name: input.name.trim(),
    brand: input.brand.trim(),
    model: input.model.trim(),
    category: input.category.trim(),
    defaultPrice: input.defaultPrice,
    note: input.note.trim(),
    createdAt: existing?.createdAt ?? timestamp,
    updatedAt: timestamp,
  }
  if (input.id) {
    await db.products.update(input.id, record)
    await logAudit('product', input.id, 'update', existing, record)
    return input.id
  }
  const id = await db.products.add(record)
  await logAudit('product', id, 'create', null, record)
  return id
}

export async function deleteProduct(id: number): Promise<void> {
  const old = await db.products.get(id)
  if (!old) throw new Error('کالا یافت نشد')
  const timestamp = now()
  await db.products.update(id, { deletedAt: timestamp, updatedAt: timestamp })
  await logAudit('product', id, 'delete', old, { deletedAt: timestamp })
}

/* ------------------------------ فروشنده‌ها ----------------------------- */

export async function addSeller(name: string, isSelf = false): Promise<number> {
  const settings = await getSettings()
  const seller: Seller = {
    name: name.trim(),
    isSelf,
    defaultCommissionRate: isSelf ? settings.commissionSelf : settings.commissionNormal,
    active: true,
    createdAt: now(),
  }
  const id = await db.sellers.add(seller)
  await logAudit('seller', id, 'create', null, seller)
  return id
}

export async function toggleSellerActive(id: number): Promise<void> {
  const seller = await db.sellers.get(id)
  if (!seller) throw new Error('فروشنده یافت نشد')
  const next = { ...seller, active: !seller.active }
  await db.sellers.put(next)
  await logAudit('seller', id, 'update', seller, next)
}

/* -------------------------------- فروش -------------------------------- */

export interface SaleItemInput {
  productId?: number | null
  productNameSnapshot: string
  quantity: number
  unitPrice: number
  rowDiscount: number
}

export interface SaleInput {
  customerId: number
  sellerId: number
  saleDate: number
  items: SaleItemInput[]
  discount: number
  paymentType: SalePaymentType
  note: string
  initialPayment?: {
    amount: number
    method: PaymentMethod
    posName?: string
    referenceNo?: string
  }
  /** null یعنی بدون برنامه اقساط (در ویرایش، اقساط قبلی پاک می‌شوند) */
  installmentPlan?: { count: number; firstDueDate: number } | null
  attachmentId?: number
  sourcePageId?: number
}

async function nextInvoiceNo(saleDate: number): Promise<string> {
  const { jy, jm, jd } = toJalali(new Date(saleDate))
  const prefix = `F-${jy}${String(jm).padStart(2, '0')}${String(jd).padStart(2, '0')}-`
  const existing = await db.sales.where('invoiceNo').startsWith(prefix).toArray()
  const taken = new Set(existing.map((sale) => sale.invoiceNo))
  let sequence = existing.length + 1
  let invoiceNo = `${prefix}${String(sequence).padStart(3, '0')}`
  while (taken.has(invoiceNo)) {
    sequence += 1
    invoiceNo = `${prefix}${String(sequence).padStart(3, '0')}`
  }
  return invoiceNo
}

interface ComputedSale {
  subtotal: number
  discount: number
  total: number
  commissionRate: number
  commissionAmountValue: number
}

async function computeSale(
  items: SaleItemInput[],
  discount: number,
  sellerId: number,
): Promise<ComputedSale & { settings: AppSettings; seller: Seller | undefined }> {
  if (!items.length) throw new Error('حداقل یک قلم کالا لازم است')
  for (const item of items) {
    if (!item.productNameSnapshot.trim()) throw new Error('نام کالا در همه ردیف‌ها لازم است')
    if (!(item.quantity > 0)) throw new Error('تعداد هر ردیف باید بزرگ‌تر از صفر باشد')
    if (item.unitPrice < 0) throw new Error('قیمت واحد نمی‌تواند منفی باشد')
    if (item.rowDiscount < 0) throw new Error('تخفیف ردیف نمی‌تواند منفی باشد')
  }
  const settings = await getSettings()
  const seller = await db.sellers.get(sellerId)
  const subtotal = sumRowTotals(items)
  const safeDiscount = Math.max(0, discount || 0)
  if (safeDiscount > subtotal) throw new Error('تخفیف کل بیشتر از جمع فاکتور است')
  const total = subtotal - safeDiscount
  const commissionRate = resolveCommissionRate({
    mode: settings.commissionMode,
    isSelf: !!seller?.isSelf,
    normalRate: settings.commissionNormal,
    selfRate: settings.commissionSelf,
  })
  return {
    subtotal,
    discount: safeDiscount,
    total,
    commissionRate,
    commissionAmountValue: commissionAmount(total, commissionRate),
    settings,
    seller,
  }
}

function itemRecords(saleId: number, items: SaleItemInput[]): SaleItem[] {
  return items.map((item) => ({
    saleId,
    productId: item.productId ?? undefined,
    productNameSnapshot: item.productNameSnapshot.trim(),
    quantity: item.quantity,
    unitPrice: item.unitPrice,
    rowDiscount: item.rowDiscount,
    rowTotal: rowTotal(item.quantity, item.unitPrice, item.rowDiscount),
  }))
}

export async function createSale(input: SaleInput): Promise<Sale> {
  return db.transaction(
    'rw',
    [db.sales, db.saleItems, db.payments, db.dues, db.auditLogs, db.settings, db.sellers],
    async () => {
      const computed = await computeSale(input.items, input.discount, input.sellerId)
      const timestamp = now()
      const sale: Sale = {
        invoiceNo: await nextInvoiceNo(input.saleDate),
        customerId: input.customerId,
        sellerId: input.sellerId,
        saleDate: input.saleDate,
        subtotal: computed.subtotal,
        discount: computed.discount,
        total: computed.total,
        commissionRate: computed.commissionRate,
        commissionAmount: computed.commissionAmountValue,
        paymentType: input.paymentType,
        note: input.note.trim(),
        createdAt: timestamp,
        updatedAt: timestamp,
        attachmentId: input.attachmentId,
        sourcePageId: input.sourcePageId,
      }
      const id = await db.sales.add(sale)
      sale.id = id
      await db.saleItems.bulkAdd(itemRecords(id, input.items))

      let initialPaid = 0
      if (input.initialPayment && input.initialPayment.amount > 0) {
        if (input.initialPayment.amount > sale.total) {
          throw new Error('پرداخت اولیه نمی‌تواند بیشتر از مبلغ فاکتور باشد')
        }
        initialPaid = input.initialPayment.amount
        await db.payments.add({
          customerId: sale.customerId,
          saleId: id,
          amount: initialPaid,
          paymentDate: input.saleDate,
          method: input.initialPayment.method,
          posName: input.initialPayment.method === 'pos' ? input.initialPayment.posName ?? '' : '',
          referenceNo: input.initialPayment.referenceNo ?? '',
          note: `پرداخت اولیه فاکتور ${sale.invoiceNo}`,
          createdAt: timestamp,
          updatedAt: timestamp,
        })
      }

      if (input.installmentPlan && input.installmentPlan.count > 0) {
        const dues = buildInstallmentDues({
          saleId: id,
          customerId: sale.customerId,
          remaining: Math.max(0, sale.total - initialPaid),
          count: input.installmentPlan.count,
          firstDueDate: input.installmentPlan.firstDueDate,
        })
        if (dues.length) await db.dues.bulkAdd(dues)
      }

      await logAudit('sale', id, 'create', null, sale)
      return sale
    },
  )
}

export async function updateSale(id: number, input: SaleInput): Promise<void> {
  await db.transaction(
    'rw',
    [db.sales, db.saleItems, db.payments, db.dues, db.auditLogs, db.settings, db.sellers],
    async () => {
      const old = await db.sales.get(id)
      if (!old) throw new Error('فاکتور یافت نشد')
      const computed = await computeSale(input.items, input.discount, input.sellerId)
      const updated: Sale = {
        ...old,
        customerId: input.customerId,
        sellerId: input.sellerId,
        saleDate: input.saleDate,
        subtotal: computed.subtotal,
        discount: computed.discount,
        total: computed.total,
        commissionRate: computed.commissionRate,
        commissionAmount: computed.commissionAmountValue,
        paymentType: input.paymentType,
        note: input.note.trim(),
        updatedAt: now(),
      }
      await db.sales.put(updated)
      await db.saleItems.where('saleId').equals(id).delete()
      await db.saleItems.bulkAdd(itemRecords(id, input.items))

      if (input.installmentPlan !== undefined) {
        await db.dues.where('saleId').equals(id).delete()
        if (input.installmentPlan && input.installmentPlan.count > 0) {
          const linked = await db.payments
            .filter((payment) => !payment.deletedAt && payment.saleId === id)
            .toArray()
          const paid = linked.reduce((sum, payment) => sum + payment.amount, 0)
          const dues = buildInstallmentDues({
            saleId: id,
            customerId: updated.customerId,
            remaining: Math.max(0, updated.total - paid),
            count: input.installmentPlan.count,
            firstDueDate: input.installmentPlan.firstDueDate,
          })
          if (dues.length) await db.dues.bulkAdd(dues)
        }
      }

      await logAudit('sale', id, 'update', old, updated)
    },
  )
}

export async function deleteSale(id: number): Promise<void> {
  const old = await db.sales.get(id)
  if (!old) throw new Error('فاکتور یافت نشد')
  const timestamp = now()
  await db.transaction('rw', [db.sales, db.dues, db.auditLogs], async () => {
    await db.sales.update(id, { deletedAt: timestamp, updatedAt: timestamp })
    await db.dues
      .where('saleId')
      .equals(id)
      .modify({ deletedAt: timestamp, updatedAt: timestamp })
    await logAudit('sale', id, 'delete', old, { deletedAt: timestamp })
  })
}

/* ------------------------------- پرداخت‌ها ------------------------------ */

export interface PaymentInput {
  customerId: number
  saleId?: number | null
  amount: number
  paymentDate: number
  method: PaymentMethod
  posName?: string
  referenceNo?: string
  note?: string
  attachmentId?: number
  sourcePageId?: number
}

export async function addPayment(input: PaymentInput): Promise<number> {
  if (!(input.amount > 0)) throw new Error('مبلغ پرداخت باید بزرگ‌تر از صفر باشد')
  if (!input.customerId) throw new Error('مشتری را انتخاب کنید')
  return db.transaction('rw', db.payments, db.auditLogs, async () => {
    const timestamp = now()
    const payment: Payment = {
      customerId: input.customerId,
      saleId: input.saleId ?? undefined,
      amount: input.amount,
      paymentDate: input.paymentDate,
      method: input.method,
      posName: input.method === 'pos' ? input.posName ?? '' : '',
      referenceNo: input.referenceNo?.trim() ?? '',
      note: input.note?.trim() ?? '',
      createdAt: timestamp,
      updatedAt: timestamp,
      attachmentId: input.attachmentId,
      sourcePageId: input.sourcePageId,
    }
    const id = await db.payments.add(payment)
    await logAudit('payment', id, 'create', null, { ...payment, id })
    return id
  })
}

export async function deletePayment(id: number): Promise<void> {
  const old = await db.payments.get(id)
  if (!old) throw new Error('پرداخت یافت نشد')
  const timestamp = now()
  await db.payments.update(id, { deletedAt: timestamp, updatedAt: timestamp })
  await logAudit('payment', id, 'delete', old, { deletedAt: timestamp })
}
