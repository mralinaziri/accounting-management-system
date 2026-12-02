import { useMemo, useState } from 'react'
import { useLiveQuery } from 'dexie-react-hooks'
import { Download, Printer } from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { db } from '../db/db'
import { useAppSettings } from '../context/SettingsContext'
import { formatJalali, jalaliMonthRange } from '../lib/jalali'
import { addJalaliMonths } from '../lib/dues'
import { formatMoney, formatNumber, formatPercent } from '../lib/format'
import { customerBalance } from '../lib/calc'
import { customerTotals, paymentsBySale } from '../lib/stats'
import { PAYMENT_METHODS, paymentMethodLabel, salePaymentTypeLabel } from '../lib/constants'
import { exportCsv, exportExcel, printArea, type SheetRow } from '../lib/export'
import { DateRangeFilter, EMPTY_RANGE, inRange, rangeToMs, type DateRange } from '../components/DateFilters'
import { Button, Card, EmptyState, Field, LoadingBlock, PageHeader, Select, StatCard } from '../components/ui'
import type { PaymentMethod } from '../db/types'

type TabKey = 'sales' | 'commission' | 'sellers' | 'payments' | 'pos' | 'monthly' | 'debts' | 'products'

const TABS: { key: TabKey; label: string }[] = [
  { key: 'sales', label: 'گزارش فروش' },
  { key: 'commission', label: 'کمیسیون من' },
  { key: 'sellers', label: 'فروش به تفکیک فروشنده' },
  { key: 'payments', label: 'پرداخت‌ها' },
  { key: 'pos', label: 'گزارش روزانه پوز' },
  { key: 'monthly', label: 'روند ماهانه' },
  { key: 'debts', label: 'بدهی مشتری‌ها' },
  { key: 'products', label: 'فروش کالا' },
]

export default function Reports() {
  const settings = useAppSettings()
  const sales = useLiveQuery(() => db.sales.filter((s) => !s.deletedAt).toArray(), [])
  const payments = useLiveQuery(() => db.payments.filter((p) => !p.deletedAt).toArray(), [])
  const customers = useLiveQuery(() => db.customers.filter((c) => !c.deletedAt).toArray(), [])
  const sellers = useLiveQuery(() => db.sellers.toArray(), [])
  const items = useLiveQuery(() => db.saleItems.toArray(), [])
  const products = useLiveQuery(() => db.products.toArray(), [])

  const [tab, setTab] = useState<TabKey>('sales')
  const [range, setRange] = useState<DateRange>(EMPTY_RANGE)
  const [customerId, setCustomerId] = useState('')
  const [sellerId, setSellerId] = useState('')
  const [productId, setProductId] = useState('')
  const [method, setMethod] = useState('')
  const [pos, setPos] = useState('')

  const loading = !sales || !payments || !customers || !sellers || !items || !products
  const paidMap = useMemo(() => paymentsBySale(payments ?? []), [payments])
  const totals = useMemo(() => customerTotals(sales ?? [], payments ?? []), [sales, payments])

  const posOptions = useMemo(() => {
    const set = new Set(settings.posList)
    for (const payment of payments ?? []) if (payment.posName) set.add(payment.posName)
    return Array.from(set)
  }, [payments, settings.posList])

  const filters = useMemo(() => {
    const { start, end } = rangeToMs(range)
    return { start, end }
  }, [range])

  const filteredSales = useMemo(() => {
    if (!sales) return []
    const productSaleIds =
      productId && items
        ? new Set(items.filter((item) => item.productId === Number(productId)).map((item) => item.saleId))
        : null
    return sales
      .filter((sale) => {
        if (!inRange(sale.saleDate, filters.start, filters.end)) return false
        if (customerId && sale.customerId !== Number(customerId)) return false
        if (sellerId && sale.sellerId !== Number(sellerId)) return false
        if (productSaleIds && !productSaleIds.has(sale.id!)) return false
        return true
      })
      .sort((a, b) => a.saleDate - b.saleDate)
  }, [sales, items, customerId, sellerId, productId, filters])

  const filteredPayments = useMemo(() => {
    if (!payments) return []
    return payments
      .filter((payment) => {
        if (!inRange(payment.paymentDate, filters.start, filters.end)) return false
        if (customerId && payment.customerId !== Number(customerId)) return false
        if (method && payment.method !== method) return false
        if (pos && payment.posName !== pos) return false
        return true
      })
      .sort((a, b) => a.paymentDate - b.paymentDate)
  }, [payments, filters, customerId, method, pos])

  const customerName = (id: number) => customers?.find((c) => c.id === id)?.name ?? '—'
  const sellerName = (id: number) => sellers?.find((s) => s.id === id)?.name ?? '—'
  const customerNameById = useMemo(() => {
    const map = new Map<number, string>()
    for (const customer of customers ?? []) map.set(customer.id!, customer.name)
    return map
  }, [customers])

  const totalSales = filteredSales.reduce((sum, sale) => sum + sale.total, 0)
  const totalCommission = filteredSales.reduce((sum, sale) => sum + sale.commissionAmount, 0)
  const totalPayments = filteredPayments.reduce((sum, payment) => sum + payment.amount, 0)

  const sellerRows = useMemo(() => {
    const map = new Map<number, { count: number; total: number; commission: number }>()
    for (const sale of filteredSales) {
      const entry = map.get(sale.sellerId) ?? { count: 0, total: 0, commission: 0 }
      entry.count += 1
      entry.total += sale.total
      entry.commission += sale.commissionAmount
      map.set(sale.sellerId, entry)
    }
    return Array.from(map.entries()).map(([id, value]) => ({ name: sellerName(id), ...value }))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filteredSales, sellers])

  const paymentGroups = useMemo(() => {
    const map = new Map<string, { method: PaymentMethod; posName: string; count: number; total: number }>()
    for (const payment of filteredPayments) {
      const key = `${payment.method}|${payment.posName}`
      const entry =
        map.get(key) ?? { method: payment.method, posName: payment.posName, count: 0, total: 0 }
      entry.count += 1
      entry.total += payment.amount
      map.set(key, entry)
    }
    return Array.from(map.values()).sort((a, b) => b.total - a.total)
  }, [filteredPayments])

  const posDailyRows = useMemo(() => {
    const map = new Map<string, { date: number; posName: string; count: number; total: number }>()
    for (const payment of filteredPayments) {
      if (payment.method !== 'pos') continue
      const date = new Date(payment.paymentDate)
      date.setHours(0, 0, 0, 0)
      const dateMs = date.getTime()
      const posName = payment.posName || 'بدون نام'
      const key = `${dateMs}|${posName}`
      const entry = map.get(key) ?? { date: dateMs, posName, count: 0, total: 0 }
      entry.count += 1
      entry.total += payment.amount
      map.set(key, entry)
    }
    return Array.from(map.values()).sort((a, b) => b.date - a.date || b.total - a.total)
  }, [filteredPayments])

  const monthlyRows = useMemo(() => {
    const now = Date.now()
    return Array.from({ length: 6 }, (_, index) => {
      const range = jalaliMonthRange(addJalaliMonths(now, index - 5))
      const monthSales = (sales ?? []).filter((sale) => inRange(sale.saleDate, range.from, range.to))
      return {
        label: formatJalali(range.from, 'long').replace(/\s*\d{4}\s*$/, ''),
        'فروش': monthSales.reduce((sum, sale) => sum + sale.total, 0),
        'کمیسیون': monthSales.reduce((sum, sale) => sum + sale.commissionAmount, 0),
        count: monthSales.length,
      }
    })
  }, [sales])

  const debtRows = useMemo(() => {
    const map = new Map<number, { sales: number; paid: number }>()
    for (const sale of filteredSales) {
      const entry = map.get(sale.customerId) ?? { sales: 0, paid: 0 }
      entry.sales += sale.total
      map.set(sale.customerId, entry)
    }
    for (const payment of filteredPayments) {
      const entry = map.get(payment.customerId) ?? { sales: 0, paid: 0 }
      entry.paid += payment.amount
      map.set(payment.customerId, entry)
    }
    return Array.from(map.entries())
      .map(([id, value]) => ({ name: customerNameById.get(id) ?? '—', ...value, balance: customerBalance(value.sales, value.paid) }))
      .sort((a, b) => b.balance - a.balance)
  }, [filteredSales, filteredPayments, customerNameById])

  const productRows = useMemo(() => {
    const saleIds = new Set(filteredSales.map((sale) => sale.id!))
    const map = new Map<string, { qty: number; total: number; count: number }>()
    for (const item of items ?? []) {
      if (!saleIds.has(item.saleId)) continue
      if (productId && item.productId !== Number(productId)) continue
      const key = item.productNameSnapshot
      const entry = map.get(key) ?? { qty: 0, total: 0, count: 0 }
      entry.qty += item.quantity
      entry.total += item.rowTotal
      entry.count += 1
      map.set(key, entry)
    }
    return Array.from(map.entries())
      .map(([name, value]) => ({ name, ...value }))
      .sort((a, b) => b.total - a.total)
  }, [items, filteredSales, productId])

  const tabTitle = TABS.find((item) => item.key === tab)?.label ?? 'گزارش'

  const activeFilterLabels = [
    range.from ? `از ${range.from}` : '',
    range.to ? `تا ${range.to}` : '',
    customerId ? `مشتری: ${customerName(Number(customerId))}` : '',
    sellerId ? `فروشنده: ${sellerName(Number(sellerId))}` : '',
    productId
      ? `کالا: ${products?.find((p) => p.id === Number(productId))?.name ?? ''}`
      : '',
    method ? `روش: ${paymentMethodLabel(method as PaymentMethod)}` : '',
    pos ? `پوز: ${pos}` : '',
  ].filter(Boolean)

  const resetFilters = () => {
    setRange(EMPTY_RANGE)
    setCustomerId('')
    setSellerId('')
    setProductId('')
    setMethod('')
    setPos('')
  }

  const csvRowsForTab = (): SheetRow[] => {
    switch (tab) {
      case 'sales':
      case 'commission':
        return filteredSales.map((sale) => ({
          'شماره فاکتور': sale.invoiceNo,
          تاریخ: formatJalali(sale.saleDate, 'long'),
          مشتری: customerNameById.get(sale.customerId) ?? '',
          فروشنده: sellerName(sale.sellerId),
          'مبلغ فروش': sale.total,
          'درصد کمیسیون': sale.commissionRate,
          'مبلغ کمیسیون': sale.commissionAmount,
          'پرداخت‌شده': paidMap.get(sale.id!) ?? 0,
          'مانده': sale.total - (paidMap.get(sale.id!) ?? 0),
        }))
      case 'sellers':
        return sellerRows.map((row) => ({
          فروشنده: row.name,
          'تعداد فاکتور': row.count,
          'جمع فروش': row.total,
          'جمع کمیسیون': row.commission,
        }))
      case 'payments':
        return filteredPayments.map((payment) => ({
          تاریخ: formatJalali(payment.paymentDate, 'long'),
          ساعت: formatJalali(payment.paymentDate, 'time'),
          مشتری: customerName(payment.customerId),
          مبلغ: payment.amount,
          روش: paymentMethodLabel(payment.method),
          پوز: payment.posName,
          'شماره پیگیری': payment.referenceNo,
        }))
      case 'pos':
        return posDailyRows.map((row) => ({
          تاریخ: formatJalali(row.date, 'long'),
          پوز: row.posName,
          'تعداد تراکنش': row.count,
          مبلغ: row.total,
        }))
      case 'monthly':
        return monthlyRows.map((row) => ({
          ماه: row.label,
          'تعداد فاکتور': row.count,
          'جمع فروش': row['فروش'],
          'جمع کمیسیون': row['کمیسیون'],
        }))
      case 'debts':
        return debtRows.map((row) => ({
          مشتری: row.name,
          'مجموع فروش': row.sales,
          'مجموع پرداخت': row.paid,
          'مانده بدهی': row.balance,
        }))
      case 'products':
      default:
        return productRows.map((row) => ({
          کالا: row.name,
          'تعداد فروش': row.qty,
          'تعداد ردیف': row.count,
          'مبلغ فروش': row.total,
        }))
    }
  }

  const exportCsvCurrent = () => {
    const names: Record<TabKey, string> = {
      sales: 'گزارش-فروش',
      commission: 'گزارش-کمیسیون',
      sellers: 'گزارش-فروشندگان',
      payments: 'گزارش-پرداخت‌ها',
      pos: 'گزارش-روزانه-پوز',
      monthly: 'گزارش-روند-ماهانه',
      debts: 'گزارش-بدهی-مشتریان',
      products: 'گزارش-کالاها',
    }
    exportCsv(names[tab], csvRowsForTab())
  }

  const exportCurrent = () => {
    if (tab === 'sales' || tab === 'commission') {
      exportExcel(tab === 'sales' ? 'گزارش-فروش' : 'گزارش-کمیسیون', [
        {
          name: 'فروش‌ها',
          rows: filteredSales.map((sale) => ({
            'شماره فاکتور': sale.invoiceNo,
            تاریخ: formatJalali(sale.saleDate, 'long'),
            مشتری: customerNameById.get(sale.customerId) ?? '',
            فروشنده: sellerName(sale.sellerId),
            'نوع پرداخت': salePaymentTypeLabel(sale.paymentType),
            'مبلغ فروش': sale.total,
            'درصد کمیسیون': sale.commissionRate,
            'کمیسیون': sale.commissionAmount,
            'پرداخت‌شده': paidMap.get(sale.id!) ?? 0,
            'مانده': sale.total - (paidMap.get(sale.id!) ?? 0),
          })),
        },
      ])
    } else if (tab === 'sellers') {
      exportExcel('گزارش-فروشندگان', [
        {
          name: 'فروشندگان',
          rows: sellerRows.map((row) => ({
            فروشنده: row.name,
            'تعداد فاکتور': row.count,
            'جمع فروش': row.total,
            'جمع کمیسیون': row.commission,
          })),
        },
      ])
    } else if (tab === 'payments') {
      exportExcel('گزارش-پرداخت‌ها', [
        {
          name: 'پرداخت‌ها',
          rows: filteredPayments.map((payment) => ({
            تاریخ: formatJalali(payment.paymentDate, 'long'),
            ساعت: formatJalali(payment.paymentDate, 'time'),
            مشتری: customerName(payment.customerId),
            مبلغ: payment.amount,
            روش: paymentMethodLabel(payment.method),
            پوز: payment.posName,
            'شماره پیگیری': payment.referenceNo,
            فاکتور: payment.saleId
              ? sales?.find((sale) => sale.id === payment.saleId)?.invoiceNo ?? ''
              : 'عمومی',
          })),
        },
        {
          name: 'تفکیک روش‌ها',
          rows: paymentGroups.map((group) => ({
            روش: paymentMethodLabel(group.method),
            پوز: group.posName,
            'تعداد': group.count,
            مبلغ: group.total,
          })),
        },
      ])
    } else if (tab === 'pos') {
      exportExcel('گزارش-روزانه-پوز', [
        {
          name: 'پوزها',
          rows: posDailyRows.map((row) => ({
            تاریخ: formatJalali(row.date, 'long'),
            پوز: row.posName,
            'تعداد تراکنش': row.count,
            مبلغ: row.total,
          })),
        },
      ])
    } else if (tab === 'monthly') {
      exportExcel('گزارش-روند-ماهانه', [
        {
          name: 'روند ماهانه',
          rows: monthlyRows.map((row) => ({
            ماه: row.label,
            'تعداد فاکتور': row.count,
            'جمع فروش': row['فروش'],
            'جمع کمیسیون': row['کمیسیون'],
          })),
        },
      ])
    } else if (tab === 'debts') {
      exportExcel('گزارش-بدهی-مشتریان', [
        {
          name: 'بدهی مشتری‌ها',
          rows: debtRows.map((row) => ({
            مشتری: row.name,
            'مجموع فروش': row.sales,
            'مجموع پرداخت': row.paid,
            'مانده بدهی': row.balance,
          })),
        },
      ])
    } else {
      exportExcel('گزارش-کالاها', [
        {
          name: 'فروش کالا',
          rows: productRows.map((row) => ({
            کالا: row.name,
            'تعداد فروش': row.qty,
            'تعداد ردیف': row.count,
            'مبلغ فروش': row.total,
          })),
        },
      ])
    }
  }

  if (loading) {
    return (
      <>
        <PageHeader title="گزارش‌ها" />
        <LoadingBlock />
      </>
    )
  }

  return (
    <>
      <PageHeader
        title="گزارش‌ها"
        description="گزارش فروش، کمیسیون، پرداخت و بدهی با فیلتر تاریخ شمسی"
        actions={
          <>
            <Button variant="secondary" onClick={exportCsvCurrent}>
              <Download size={16} />
              CSV
            </Button>
            <Button variant="secondary" onClick={exportCurrent}>
              <Download size={16} />
              خروجی اکسل
            </Button>
            <Button onClick={() => printArea()}>
              <Printer size={16} />
              چاپ
            </Button>
          </>
        }
      />

      <Card className="mb-4 p-3">
        <DateRangeFilter range={range} onChange={setRange} compact />
        <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
          <Field label="مشتری">
            <Select value={customerId} onChange={(event) => setCustomerId(event.target.value)}>
              <option value="">همه مشتری‌ها</option>
              {customers?.map((customer) => (
                <option key={customer.id} value={customer.id}>
                  {customer.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="فروشنده">
            <Select value={sellerId} onChange={(event) => setSellerId(event.target.value)}>
              <option value="">همه فروشنده‌ها</option>
              {sellers?.map((seller) => (
                <option key={seller.id} value={seller.id}>
                  {seller.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="کالا">
            <Select value={productId} onChange={(event) => setProductId(event.target.value)}>
              <option value="">همه کالاها</option>
              {products?.map((product) => (
                <option key={product.id} value={product.id}>
                  {product.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="روش پرداخت">
            <Select value={method} onChange={(event) => setMethod(event.target.value)}>
              <option value="">همه روش‌ها</option>
              {PAYMENT_METHODS.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="پوز">
            <Select value={pos} onChange={(event) => setPos(event.target.value)}>
              <option value="">همه پوزها</option>
              {posOptions.map((item) => (
                <option key={item} value={item}>
                  پوز {item}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-slate-400">
            {activeFilterLabels.length ? activeFilterLabels.join(' · ') : 'بدون فیلتر — همه داده‌ها'}
          </p>
          <button
            type="button"
            onClick={resetFilters}
            className="text-xs font-medium text-brand-700 hover:underline"
          >
            پاک کردن فیلترها
          </button>
        </div>
      </Card>

      <div className="mb-4 flex gap-1.5 overflow-x-auto pb-1">
        {TABS.map((item) => (
          <button
            key={item.key}
            type="button"
            onClick={() => setTab(item.key)}
            className={`whitespace-nowrap rounded-xl px-3.5 py-2 text-xs font-medium transition-colors ${
              tab === item.key
                ? 'bg-brand-700 text-white'
                : 'bg-white text-slate-600 border border-slate-200 hover:bg-slate-50'
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      <div className="print-area">
        <div className="mb-3 hidden items-start justify-between border-b border-slate-300 pb-3 print:flex">
          <div>
            <p className="text-base font-bold">{settings.storeName}</p>
            <p className="mt-1 text-xs">{tabTitle}</p>
          </div>
          <p className="text-xs">{formatJalali(Date.now(), 'long')}</p>
        </div>

        <div className="mb-3 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <StatCard label="جمع فروش" value={formatMoney(totalSales, settings.currency)} />
          <StatCard
            label="جمع کمیسیون"
            value={formatMoney(totalCommission, settings.currency)}
            tone="emerald"
          />
          <StatCard
            label="تعداد فاکتور"
            value={formatNumber(filteredSales.length)}
            tone="sky"
          />
          <StatCard
            label="جمع پرداخت‌ها"
            value={formatMoney(totalPayments, settings.currency)}
            tone="amber"
          />
        </div>

        <Card className="overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
            <h2 className="text-sm font-bold text-slate-800">{tabTitle}</h2>
            <span className="text-[11px] text-slate-400">
              {activeFilterLabels.length ? activeFilterLabels.join(' · ') : 'همه داده‌ها'}
            </span>
          </div>

          {tab === 'sales' && (
            <SalesTable
              rows={filteredSales}
              currency={settings.currency}
              customerName={(id) => customerNameById.get(id) ?? '—'}
              sellerName={sellerName}
              paidMap={paidMap}
            />
          )}

          {tab === 'commission' && (
            <CommissionTable
              rows={filteredSales}
              currency={settings.currency}
              sellerName={sellerName}
              total={totalCommission}
            />
          )}

          {tab === 'sellers' &&
            (sellerRows.length === 0 ? (
              <EmptyState title="داده‌ای در این بازه نیست" />
            ) : (
              <Table
                headers={['فروشنده', 'تعداد فاکتور', 'جمع فروش', 'جمع کمیسیون']}
                rows={sellerRows.map((row) => [
                  row.name,
                  formatNumber(row.count),
                  formatMoney(row.total, settings.currency),
                  formatMoney(row.commission, settings.currency),
                ])}
                footer={[
                  'جمع کل',
                  formatNumber(sellerRows.reduce((sum, row) => sum + row.count, 0)),
                  formatMoney(totalSales, settings.currency),
                  formatMoney(totalCommission, settings.currency),
                ]}
              />
            ))}

          {tab === 'payments' && (
            <>
              {paymentGroups.length > 0 && (
                <div className="border-b border-slate-100 bg-slate-50/60 px-4 py-3">
                  <p className="mb-2 text-xs font-medium text-slate-500">
                    تفکیک پرداخت بر اساس روش و پوز
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {paymentGroups.map((group) => (
                      <span
                        key={`${group.method}-${group.posName}`}
                        className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-600"
                      >
                        {paymentMethodLabel(group.method, group.posName)}:{' '}
                        <strong>{formatMoney(group.total, settings.currency)}</strong>{' '}
                        <span className="text-slate-400">({formatNumber(group.count)})</span>
                      </span>
                    ))}
                  </div>
                </div>
              )}
              {filteredPayments.length === 0 ? (
                <EmptyState title="پرداختی در این بازه نیست" />
              ) : (
                <Table
                  headers={['تاریخ', 'مشتری', 'مبلغ', 'روش / پوز', 'پیگیری']}
                  rows={filteredPayments.map((payment) => [
                    formatJalali(payment.paymentDate, 'datetime'),
                    customerName(payment.customerId),
                    formatMoney(payment.amount, settings.currency),
                    paymentMethodLabel(payment.method, payment.posName),
                    payment.referenceNo || '—',
                  ])}
                  footer={['جمع کل', '', formatMoney(totalPayments, settings.currency), '', '']}
                />
              )}
            </>
          )}

          {tab === 'pos' &&
            (posDailyRows.length === 0 ? (
              <EmptyState title="پرداخت پوزی در این بازه نیست" />
            ) : (
              <>
                <div className="border-b border-slate-100 bg-sky-50/60 px-4 py-2.5 text-[11px] leading-5 text-sky-800">
                  جمع تراکنش‌های هر پوز در هر روز، برای تطبیق با گردش دستگاه در پایان روز.
                </div>
                <Table
                  headers={['تاریخ', 'پوز', 'تعداد تراکنش', 'جمع مبلغ']}
                  rows={posDailyRows.map((row) => [
                    formatJalali(row.date, 'long'),
                    row.posName,
                    formatNumber(row.count),
                    formatMoney(row.total, settings.currency),
                  ])}
                  footer={[
                    'جمع کل',
                    '',
                    formatNumber(posDailyRows.reduce((sum, row) => sum + row.count, 0)),
                    formatMoney(
                      posDailyRows.reduce((sum, row) => sum + row.total, 0),
                      settings.currency,
                    ),
                  ]}
                />
              </>
            ))}

          {tab === 'monthly' && (
            <>
              <div className="border-b border-slate-100 px-4 py-3">
                <div className="h-[280px] w-full" dir="ltr">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={monthlyRows} margin={{ top: 8, right: 8, left: 8, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                      <XAxis
                        dataKey="label"
                        tick={{ fontSize: 11, fontFamily: 'Vazirmatn' }}
                        tickLine={false}
                        axisLine={{ stroke: '#e2e8f0' }}
                      />
                      <YAxis
                        tick={{ fontSize: 11, fontFamily: 'Vazirmatn' }}
                        tickLine={false}
                        axisLine={false}
                        width={70}
                        tickFormatter={(value: number) =>
                          new Intl.NumberFormat('fa-IR', { notation: 'compact' }).format(value)
                        }
                      />
                      <Tooltip
                        contentStyle={{
                          fontFamily: 'Vazirmatn',
                          borderRadius: 12,
                          border: '1px solid #e2e8f0',
                          fontSize: 12,
                          direction: 'rtl',
                        }}
                        formatter={(value: number, name: string) => [
                          formatMoney(value, settings.currency),
                          name,
                        ]}
                      />
                      <Legend wrapperStyle={{ fontFamily: 'Vazirmatn', fontSize: 12 }} />
                      <Bar dataKey="فروش" fill="#0f766e" radius={[6, 6, 0, 0]} maxBarSize={34} />
                      <Bar dataKey="کمیسیون" fill="#f59e0b" radius={[6, 6, 0, 0]} maxBarSize={34} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
              <Table
                headers={['ماه', 'تعداد فاکتور', 'جمع فروش', 'جمع کمیسیون']}
                rows={monthlyRows.map((row) => [
                  row.label,
                  formatNumber(row.count),
                  formatMoney(row['فروش'], settings.currency),
                  formatMoney(row['کمیسیون'], settings.currency),
                ])}
                footer={[
                  'جمع ۶ ماه',
                  formatNumber(monthlyRows.reduce((sum, row) => sum + row.count, 0)),
                  formatMoney(
                    monthlyRows.reduce((sum, row) => sum + row['فروش'], 0),
                    settings.currency,
                  ),
                  formatMoney(
                    monthlyRows.reduce((sum, row) => sum + row['کمیسیون'], 0),
                    settings.currency,
                  ),
                ]}
              />
            </>
          )}

          {tab === 'debts' &&
            (debtRows.length === 0 ? (
              <EmptyState title="داده‌ای در این بازه نیست" />
            ) : (
              <Table
                headers={['مشتری', 'مجموع فروش بازه', 'مجموع پرداخت بازه', 'مانده']}
                rows={debtRows.map((row) => [
                  row.name,
                  formatMoney(row.sales, settings.currency),
                  formatMoney(row.paid, settings.currency),
                  formatMoney(row.balance, settings.currency),
                ])}
                footer={[
                  'جمع کل',
                  formatMoney(totalSales, settings.currency),
                  formatMoney(totalPayments, settings.currency),
                  formatMoney(totalSales - totalPayments, settings.currency),
                ]}
              />
            ))}

          {tab === 'products' &&
            (productRows.length === 0 ? (
              <EmptyState title="کالایی در این بازه نیست" />
            ) : (
              <Table
                headers={['کالا', 'تعداد فروش', 'تعداد ردیف', 'مبلغ فروش']}
                rows={productRows.map((row) => [
                  row.name,
                  formatNumber(row.qty),
                  formatNumber(row.count),
                  formatMoney(row.total, settings.currency),
                ])}
                footer={[
                  'جمع کل',
                  formatNumber(productRows.reduce((sum, row) => sum + row.qty, 0)),
                  formatNumber(productRows.reduce((sum, row) => sum + row.count, 0)),
                  formatMoney(productRows.reduce((sum, row) => sum + row.total, 0), settings.currency),
                ]}
              />
            ))}
        </Card>

        <p className="mt-3 text-[11px] leading-5 text-slate-400">
          گزارش بدهی بر اساس تراکنش‌های بازه انتخاب‌شده محاسبه می‌شود. برای دیدن مانده کل، بازه را روی
          «همه» بگذارید. اعداد بدون گرد کردن محاسبه شده و فقط در نمایش گرد می‌شوند.
        </p>
      </div>
    </>
  )
}

function Table({
  headers,
  rows,
  footer,
}: {
  headers: string[]
  rows: string[][]
  footer?: string[]
}) {
  return (
    <div className="scroll-x">
      <table className="w-full min-w-[680px] border-collapse">
        <thead className="bg-slate-50">
          <tr>
            {headers.map((header, index) => (
              <th key={`${header}-${index}`} className="table-head">
                {header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rows.map((row, rowIndex) => (
            <tr key={rowIndex} className="hover:bg-slate-50/60">
              {row.map((cell, cellIndex) => (
                <td key={cellIndex} className="table-cell">
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
        {footer && (
          <tfoot className="bg-slate-50 font-bold">
            <tr>
              {footer.map((cell, index) => (
                <td key={index} className="table-cell font-bold text-slate-800">
                  {cell}
                </td>
              ))}
            </tr>
          </tfoot>
        )}
      </table>
    </div>
  )
}

function SalesTable({
  rows,
  currency,
  customerName,
  sellerName,
  paidMap,
}: {
  rows: import('../db/types').Sale[]
  currency: import('../lib/format').Currency
  customerName: (id: number) => string
  sellerName: (id: number) => string
  paidMap: Map<number, number>
}) {
  if (rows.length === 0) return <EmptyState title="فروشی در این بازه نیست" />
  return (
    <Table
      headers={['شماره فاکتور', 'تاریخ', 'مشتری', 'فروشنده', 'مبلغ', 'کمیسیون', 'مانده']}
      rows={rows.map((sale) => [
        sale.invoiceNo,
        formatJalali(sale.saleDate),
        customerName(sale.customerId),
        sellerName(sale.sellerId),
        formatMoney(sale.total, currency),
        formatMoney(sale.commissionAmount, currency),
        formatMoney(sale.total - (paidMap.get(sale.id!) ?? 0), currency),
      ])}
      footer={[
        'جمع کل',
        '',
        '',
        '',
        formatMoney(rows.reduce((sum, sale) => sum + sale.total, 0), currency),
        formatMoney(rows.reduce((sum, sale) => sum + sale.commissionAmount, 0), currency),
        '',
      ]}
    />
  )
}

function CommissionTable({
  rows,
  currency,
  sellerName,
  total,
}: {
  rows: import('../db/types').Sale[]
  currency: import('../lib/format').Currency
  sellerName: (id: number) => string
  total: number
}) {
  if (rows.length === 0) return <EmptyState title="کمیسیونی در این بازه نیست" />
  return (
    <Table
      headers={['تاریخ', 'شماره فاکتور', 'فروشنده', 'مبلغ فروش', 'درصد', 'کمیسیون']}
      rows={rows.map((sale) => [
        formatJalali(sale.saleDate),
        sale.invoiceNo,
        sellerName(sale.sellerId),
        formatMoney(sale.total, currency),
        formatPercent(sale.commissionRate),
        formatMoney(sale.commissionAmount, currency),
      ])}
      footer={['جمع کل', '', '', '', '', formatMoney(total, currency)]}
    />
  )
}
