import { describe, expect, it } from 'vitest'
import type { Customer, Payment, Sale } from '../../db/types'
import {
  findDuplicate,
  normalizePersonName,
  rowsLookDuplicate,
  suggestCustomers,
} from './matching'
import { formatJalali } from '../jalali'

const customer = (id: number, name: string): Customer => ({
  id,
  name,
  phone: '',
  address: '',
  note: '',
  createdAt: 0,
  updatedAt: 0,
})

describe('تطبیق نام مشتری', () => {
  it('القاب را حذف می‌کند و نام‌های مشابه را یکی می‌داند', () => {
    expect(normalizePersonName('آقای احمدی')).toBe(normalizePersonName('احمدی'))
    expect(normalizePersonName('خانم رضایی')).toBe(normalizePersonName('رضایی'))
    expect(normalizePersonName('حاج آقا محمدی')).toBe(normalizePersonName('محمدی'))
  })

  it('مشتری دقیق و مشابه را پیشنهاد می‌دهد', () => {
    const customers = [
      customer(1, 'احمدی'),
      customer(2, 'رضایی'),
      customer(3, 'محمدی'),
    ]
    const matches = suggestCustomers('آقای احمدی', customers)
    expect(matches[0].customer.id).toBe(1)
    expect(matches[0].kind).toBe('exact')
    expect(matches[0].score).toBe(1)
  })

  it('نام کاملاً بی‌ربط را پیشنهاد نمی‌دهد', () => {
    const matches = suggestCustomers('کیوان', [customer(1, 'احمدی')])
    expect(matches).toHaveLength(0)
  })
})

describe('هشدار تکرار', () => {
  const today = formatJalali(Date.now())
  const sale = {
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
  } as Sale
  const payment = {
    id: 1,
    customerId: 1,
    saleId: 1,
    amount: 500,
    paymentDate: Date.now(),
    method: 'cash',
    posName: '',
    referenceNo: '',
    note: '',
    createdAt: 0,
    updatedAt: 0,
  } as Payment

  it('فاکتور تکراری با همان مشتری، مبلغ و تاریخ را پیدا می‌کند', () => {
    const result = findDuplicate({
      kind: 'sale',
      amount: 1000,
      dateText: today,
      customerId: 1,
      customerName: 'احمدی',
      sales: [sale],
      payments: [],
      customers: [customer(1, 'احمدی')],
    })
    expect(result.duplicate).toBe(true)
    expect(result.reason).toContain('F-1')
  })

  it('پرداخت با مبلغ متفاوت تکراری نیست', () => {
    const result = findDuplicate({
      kind: 'payment',
      amount: 900,
      dateText: today,
      customerId: 1,
      customerName: 'احمدی',
      sales: [],
      payments: [payment],
      customers: [customer(1, 'احمدی')],
    })
    expect(result.duplicate).toBe(false)
  })

  it('شماره کارت یا داده نامشخص باعث حدس نمی‌شود', () => {
    const result = findDuplicate({
      kind: 'payment',
      amount: 0,
      dateText: today,
      customerId: 1,
      customerName: 'احمدی',
      sales: [],
      payments: [payment],
      customers: [customer(1, 'احمدی')],
    })
    expect(result.duplicate).toBe(false)
  })

  it('دو ردیف هم‌صفحه با مبلغ و تاریخ یکسان را مشابه می‌داند', () => {
    expect(
      rowsLookDuplicate(
        { kind: 'payment', amount: 500, dateText: today, customerName: 'احمدی' },
        { kind: 'payment', amount: 500, dateText: today, customerName: 'آقای احمدی' },
      ),
    ).toBe(true)
  })
})
