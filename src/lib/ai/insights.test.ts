import { describe, expect, it } from 'vitest'
import type { Customer, Payment, Sale } from '../../db/types'
import { anomaliesSummary, detectAnomalies } from './insights'

const customers: Customer[] = [
  {
    id: 1,
    name: 'احمدی',
    phone: '',
    address: '',
    note: '',
    createdAt: 0,
    updatedAt: 0,
  },
]

function sale(overrides: Partial<Sale>): Sale {
  return {
    id: 1,
    invoiceNo: 'F-1',
    customerId: 1,
    sellerId: 1,
    saleDate: Date.now(),
    subtotal: 1000,
    discount: 0,
    total: 1000,
    commissionRate: 1,
    commissionAmount: 10,
    paymentType: 'cash',
    note: '',
    createdAt: 0,
    updatedAt: 0,
    ...overrides,
  } as Sale
}

function payment(overrides: Partial<Payment>): Payment {
  return {
    id: 1,
    customerId: 1,
    saleId: 1,
    amount: 1000,
    paymentDate: Date.now(),
    method: 'cash',
    posName: '',
    referenceNo: '',
    note: '',
    createdAt: 0,
    updatedAt: 0,
    ...overrides,
  } as Payment
}

describe('بررسی موارد مشکوک بدون مدل', () => {
  it('پرداخت بیشتر از بدهی را پیدا می‌کند', () => {
    const anomalies = detectAnomalies({
      sales: [sale({ total: 1000 })],
      payments: [payment({ amount: 1500 })],
      customers,
    })
    expect(anomalies.some((item) => item.kind === 'overpay')).toBe(true)
  })

  it('پرداخت تکراری نزدیک به هم را هشدار می‌دهد', () => {
    const anomalies = detectAnomalies({
      sales: [sale({ total: 5000 })],
      payments: [
        payment({ id: 1, amount: 1000 }),
        payment({ id: 2, amount: 1000, paymentDate: Date.now() + 1000 }),
      ],
      customers,
    })
    expect(anomalies.filter((item) => item.kind === 'duplicatePayment')).toHaveLength(1)
  })

  it('فاکتور تکراری با مشتری، مبلغ و تاریخ یکسان را می‌یابد', () => {
    const date = Date.now()
    const anomalies = detectAnomalies({
      sales: [
        sale({ id: 1, saleDate: date }),
        sale({ id: 2, invoiceNo: 'F-2', saleDate: date }),
      ],
      payments: [],
      customers,
    })
    expect(anomalies.some((item) => item.kind === 'duplicateSale')).toBe(true)
  })

  it('داده سالم مورد مشکوکی ندارد', () => {
    const anomalies = detectAnomalies({
      sales: [sale({ total: 1000 })],
      payments: [payment({ amount: 500 })],
      customers,
    })
    expect(anomalies).toHaveLength(0)
    expect(anomaliesSummary(anomalies)).toContain('مورد مشکوکی')
  })
})
