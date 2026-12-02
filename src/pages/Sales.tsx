import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useLiveQuery } from 'dexie-react-hooks'
import { Download, Plus, ReceiptText, Trash2 } from 'lucide-react'
import { db } from '../db/db'
import type { Sale } from '../db/types'
import { deleteSale } from '../db/queries'
import { useAppSettings } from '../context/SettingsContext'
import { formatJalali } from '../lib/jalali'
import { formatMoney, formatNumber, toEnDigits } from '../lib/format'
import { paymentsBySale } from '../lib/stats'
import { SALE_PAYMENT_TYPES, salePaymentTypeLabel } from '../lib/constants'
import { exportExcel } from '../lib/export'
import { DateRangeFilter, EMPTY_RANGE, inRange, rangeToMs, type DateRange } from '../components/DateFilters'
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  LoadingBlock,
  PageHeader,
  SearchInput,
  Select,
} from '../components/ui'

export default function Sales() {
  const settings = useAppSettings()
  const navigate = useNavigate()
  const sales = useLiveQuery(() => db.sales.filter((s) => !s.deletedAt).toArray(), [])
  const customers = useLiveQuery(() => db.customers.toArray(), [])
  const sellers = useLiveQuery(() => db.sellers.toArray(), [])
  const payments = useLiveQuery(() => db.payments.filter((p) => !p.deletedAt).toArray(), [])

  const [search, setSearch] = useState('')
  const [range, setRange] = useState<DateRange>(EMPTY_RANGE)
  const [sellerId, setSellerId] = useState('')
  const [paymentType, setPaymentType] = useState('')
  const [deleteTarget, setDeleteTarget] = useState<Sale | null>(null)
  const [busy, setBusy] = useState(false)

  const loading = !sales || !customers || !sellers || !payments
  const paidMap = useMemo(() => paymentsBySale(payments ?? []), [payments])

  const filtered = useMemo(() => {
    if (!sales) return []
    const { start, end } = rangeToMs(range)
    const query = toEnDigits(search.trim()).toLowerCase()
    const customerName = (id: number) => customers?.find((c) => c.id === id)?.name ?? ''
    return sales
      .filter((sale) => {
        if (!inRange(sale.saleDate, start, end)) return false
        if (sellerId && sale.sellerId !== Number(sellerId)) return false
        if (paymentType && sale.paymentType !== paymentType) return false
        if (query) {
          const haystack = `${sale.invoiceNo} ${customerName(sale.customerId)} ${sale.note}`.toLowerCase()
          if (!haystack.includes(query)) return false
        }
        return true
      })
      .sort((a, b) => b.saleDate - a.saleDate)
  }, [sales, customers, range, sellerId, paymentType, search])

  const totalSum = filtered.reduce((sum, sale) => sum + sale.total, 0)
  const commissionSum = filtered.reduce((sum, sale) => sum + sale.commissionAmount, 0)

  const remove = async () => {
    if (!deleteTarget?.id) return
    setBusy(true)
    try {
      await deleteSale(deleteTarget.id)
      setDeleteTarget(null)
    } finally {
      setBusy(false)
    }
  }

  const exportList = () => {
    exportExcel('فروش‌ها', [
      {
        name: 'فروش‌ها',
        rows: filtered.map((sale) => {
          const paid = paidMap.get(sale.id!) ?? 0
          return {
            'شماره فاکتور': sale.invoiceNo,
            'تاریخ فروش': formatJalali(sale.saleDate, 'long'),
            'ساعت': formatJalali(sale.saleDate, 'time'),
            مشتری: customers?.find((c) => c.id === sale.customerId)?.name ?? '',
            فروشنده: sellers?.find((s) => s.id === sale.sellerId)?.name ?? '',
            'نوع پرداخت': salePaymentTypeLabel(sale.paymentType),
            'جمع ردیف‌ها': sale.subtotal,
            'تخفیف کل': sale.discount,
            'مبلغ نهایی': sale.total,
            'درصد کمیسیون': sale.commissionRate,
            'مبلغ کمیسیون': sale.commissionAmount,
            'پرداخت‌شده': paid,
            'مانده فاکتور': sale.total - paid,
            توضیحات: sale.note,
          }
        }),
      },
    ])
  }

  if (loading) {
    return (
      <>
        <PageHeader title="فروش‌ها" />
        <LoadingBlock />
      </>
    )
  }

  return (
    <>
      <PageHeader
        title="فروش‌ها"
        description="فهرست فاکتورها با کمیسیون و وضعیت پرداخت"
        actions={
          <>
            <Button variant="secondary" onClick={exportList} disabled={!filtered.length}>
              <Download size={16} />
              خروجی اکسل
            </Button>
            <Button onClick={() => navigate('/sales/new')}>
              <Plus size={17} />
              فروش جدید
            </Button>
          </>
        }
      />

      <Card className="space-y-3 p-3">
        <div className="grid gap-2 md:grid-cols-3">
          <SearchInput
            value={search}
            onChange={setSearch}
            placeholder="جستجو با شماره فاکتور، مشتری یا توضیحات…"
            className="md:col-span-1"
          />
          <Select value={sellerId} onChange={(event) => setSellerId(event.target.value)}>
            <option value="">همه فروشنده‌ها</option>
            {sellers?.map((seller) => (
              <option key={seller.id} value={seller.id}>
                {seller.name}
              </option>
            ))}
          </Select>
          <Select value={paymentType} onChange={(event) => setPaymentType(event.target.value)}>
            <option value="">همه انواع پرداخت</option>
            {SALE_PAYMENT_TYPES.map((type) => (
              <option key={type.value} value={type.value}>
                {type.label}
              </option>
            ))}
          </Select>
        </div>
        <DateRangeFilter range={range} onChange={setRange} compact />
      </Card>

      <Card className="mt-4 overflow-hidden">
        {filtered.length === 0 ? (
          <EmptyState
            icon={ReceiptText}
            title="فاکتوری مطابق فیلتر پیدا نشد"
            description="بازه تاریخ یا فیلترها را تغییر دهید یا فروش جدید ثبت کنید."
            action={
              <Button onClick={() => navigate('/sales/new')}>
                <Plus size={17} />
                ثبت فروش جدید
              </Button>
            }
          />
        ) : (
          <div className="scroll-x">
            <table className="w-full min-w-[880px] border-collapse">
              <thead className="bg-slate-50">
                <tr>
                  <th className="table-head">شماره فاکتور</th>
                  <th className="table-head">تاریخ</th>
                  <th className="table-head">مشتری</th>
                  <th className="table-head">فروشنده</th>
                  <th className="table-head">مبلغ فروش</th>
                  <th className="table-head">کمیسیون</th>
                  <th className="table-head">وضعیت</th>
                  <th className="table-head"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filtered.map((sale) => {
                  const paid = paidMap.get(sale.id!) ?? 0
                  const remaining = sale.total - paid
                  return (
                    <tr key={sale.id} className="hover:bg-slate-50/60">
                      <td className="table-cell">
                        <Link
                          to={`/sales/${sale.id}`}
                          className="font-medium text-brand-700 hover:underline"
                          dir="ltr"
                        >
                          {sale.invoiceNo}
                        </Link>
                        <span className="mt-0.5 block text-[11px] text-slate-400">
                          {salePaymentTypeLabel(sale.paymentType)}
                        </span>
                      </td>
                      <td className="table-cell">
                        <span className="block">{formatJalali(sale.saleDate)}</span>
                        <span className="text-[11px] text-slate-400">
                          {formatJalali(sale.saleDate, 'time')}
                        </span>
                      </td>
                      <td className="table-cell">
                        {customers?.find((c) => c.id === sale.customerId)?.name ?? '—'}
                      </td>
                      <td className="table-cell text-slate-500">
                        {sellers?.find((s) => s.id === sale.sellerId)?.name ?? '—'}
                      </td>
                      <td className="table-cell font-bold text-slate-800">
                        {formatMoney(sale.total, settings.currency)}
                      </td>
                      <td className="table-cell">
                        <span className="block">{formatMoney(sale.commissionAmount, settings.currency)}</span>
                        <span className="text-[11px] text-slate-400">{formatNumber(sale.commissionRate)}٪</span>
                      </td>
                      <td className="table-cell">
                        {remaining <= 0 ? (
                          <Badge tone="emerald">تسویه‌شده</Badge>
                        ) : paid > 0 ? (
                          <Badge tone="amber">
                            مانده {formatMoney(remaining, settings.currency)}
                          </Badge>
                        ) : (
                          <Badge tone="rose">پرداخت‌نشده</Badge>
                        )}
                      </td>
                      <td className="table-cell">
                        <div className="flex items-center gap-1">
                          <Link
                            to={`/sales/${sale.id}`}
                            className="rounded-lg px-2 py-1 text-xs font-medium text-brand-700 hover:bg-brand-50"
                          >
                            فاکتور
                          </Link>
                          <button
                            type="button"
                            onClick={() => setDeleteTarget(sale)}
                            className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                            aria-label="حذف فاکتور"
                          >
                            <Trash2 size={15} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {filtered.length > 0 && (
        <Card className="mt-3 flex flex-wrap items-center justify-between gap-3 p-4 text-sm">
          <span className="text-slate-500">
            {formatNumber(filtered.length)} فاکتور · جمع فروش:{' '}
            <strong className="text-slate-800">{formatMoney(totalSum, settings.currency)}</strong>
          </span>
          <span className="text-slate-500">
            جمع کمیسیون:{' '}
            <strong className="text-emerald-700">{formatMoney(commissionSum, settings.currency)}</strong>
          </span>
        </Card>
      )}

      <ConfirmDialog
        open={!!deleteTarget}
        title="حذف فاکتور"
        message={`فاکتور ${deleteTarget?.invoiceNo ?? ''} حذف شود؟ این حذف منطقی است، فاکتور از فهرست و محاسبات خارج می‌شود ولی سابقه در لاگ می‌ماند. پرداخت‌های ثبت‌شده حذف نمی‌شوند.`}
        confirmLabel="حذف فاکتور"
        busy={busy}
        onConfirm={remove}
        onClose={() => setDeleteTarget(null)}
      />
    </>
  )
}
