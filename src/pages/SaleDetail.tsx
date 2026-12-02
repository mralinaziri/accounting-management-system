import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useLiveQuery } from 'dexie-react-hooks'
import { ArrowRight, HandCoins, Pencil, Printer, Trash2 } from 'lucide-react'
import { db } from '../db/db'
import { deleteSale } from '../db/queries'
import { useAppSettings } from '../context/SettingsContext'
import { formatJalali } from '../lib/jalali'
import { formatMoney, formatNumber, formatPercent } from '../lib/format'
import { paymentMethodLabel, salePaymentTypeLabel } from '../lib/constants'
import { dueStatuses } from '../lib/dues'
import { printArea } from '../lib/export'
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  LoadingBlock,
  PageHeader,
} from '../components/ui'

export default function SaleDetail() {
  const { id } = useParams()
  const saleId = Number(id)
  const settings = useAppSettings()
  const navigate = useNavigate()

  const sale = useLiveQuery(() => db.sales.get(saleId), [saleId])
  const items = useLiveQuery(() => db.saleItems.where('saleId').equals(saleId).toArray(), [saleId])
  const payments = useLiveQuery(
    () =>
      db.payments
        .filter((payment) => !payment.deletedAt && payment.saleId === saleId)
        .toArray(),
    [saleId],
  )
  const customer = useLiveQuery(
    () => (sale ? db.customers.get(sale.customerId) : undefined),
    [sale],
  )
  const seller = useLiveQuery(
    () => (sale ? db.sellers.get(sale.sellerId) : undefined),
    [sale],
  )
  const dues = useLiveQuery(
    () =>
      db.dues
        .where('saleId')
        .equals(saleId)
        .filter((due) => !due.deletedAt)
        .toArray(),
    [saleId],
  )
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [busy, setBusy] = useState(false)

  const paid = useMemo(
    () => (payments ?? []).reduce((sum, payment) => sum + payment.amount, 0),
    [payments],
  )

  const installmentStatuses = useMemo(
    () => (dues ? dueStatuses(dues, paid, Date.now()) : []),
    [dues, paid],
  )

  if (!sale || !items || !payments || !dues) {
    return (
      <>
        <PageHeader title="فاکتور" />
        <LoadingBlock />
      </>
    )
  }

  if (sale.deletedAt) {
    return (
      <Card className="p-8 text-center">
        <p className="font-medium text-slate-700">این فاکتور حذف شده است.</p>
        <Link to="/sales" className="mt-3 inline-block text-sm text-brand-700 hover:underline">
          بازگشت به فروش‌ها
        </Link>
      </Card>
    )
  }

  const remaining = sale.total - paid

  const remove = async () => {
    setBusy(true)
    try {
      await deleteSale(saleId)
      navigate('/sales', { replace: true })
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <div className="no-print">
        <PageHeader
          title={`فاکتور ${sale.invoiceNo}`}
          description={`${formatJalali(sale.saleDate, 'long')} — ساعت ${formatJalali(
            sale.saleDate,
            'time',
          )}`}
          actions={
            <>
              <Button variant="secondary" onClick={() => printArea()}>
                <Printer size={16} />
                چاپ فاکتور
              </Button>
              <Link
                to={`/sales/${sale.id}/edit`}
                className="inline-flex h-11 items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 text-sm text-slate-700 hover:bg-slate-50"
              >
                <Pencil size={16} />
                ویرایش
              </Link>
              <Button variant="danger" onClick={() => setDeleteOpen(true)}>
                <Trash2 size={16} />
                حذف
              </Button>
            </>
          }
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="print-area p-5 lg:col-span-2 lg:p-7">
          <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 pb-4">
            <div>
              <h2 className="text-lg font-bold text-slate-900">{settings.storeName}</h2>
              {settings.storeAddress && (
                <p className="mt-1 text-xs text-slate-500">{settings.storeAddress}</p>
              )}
              {settings.storePhone && (
                <p className="mt-1 text-xs text-slate-500" dir="ltr">
                  {settings.storePhone}
                </p>
              )}
            </div>
            <div className="text-left">
              <p className="text-sm font-bold text-slate-700">فاکتور فروش</p>
              <p className="mt-1 text-xs text-slate-500" dir="ltr">
                {sale.invoiceNo}
              </p>
              <p className="mt-1 text-xs text-slate-500">{formatJalali(sale.saleDate, 'long')}</p>
            </div>
          </div>

          <div className="mt-4 grid gap-3 text-xs sm:grid-cols-2">
            <div className="rounded-xl bg-slate-50 p-3">
              <p className="text-slate-400">مشتری</p>
              <p className="mt-1 text-sm font-medium text-slate-800">{customer?.name ?? '—'}</p>
              {customer?.phone && (
                <p className="mt-0.5 text-slate-500" dir="ltr">
                  {customer.phone}
                </p>
              )}
              {customer?.address && <p className="mt-0.5 text-slate-500">{customer.address}</p>}
            </div>
            <div className="rounded-xl bg-slate-50 p-3">
              <p className="text-slate-400">فروشنده / نوع فروش</p>
              <p className="mt-1 text-sm font-medium text-slate-800">
                {seller?.name ?? '—'} {seller?.isSelf ? '(خودم)' : ''}
              </p>
              <p className="mt-0.5 text-slate-500">{salePaymentTypeLabel(sale.paymentType)}</p>
            </div>
          </div>

          <div className="mt-4 scroll-x">
            <table className="w-full min-w-[520px] border-collapse">
              <thead>
                <tr className="border-y border-slate-200 bg-slate-50">
                  <th className="table-head">#</th>
                  <th className="table-head">کالا</th>
                  <th className="table-head">تعداد</th>
                  <th className="table-head">قیمت واحد</th>
                  <th className="table-head">تخفیف</th>
                  <th className="table-head">جمع</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((item, index) => (
                  <tr key={item.id}>
                    <td className="table-cell text-slate-400">{formatNumber(index + 1)}</td>
                    <td className="table-cell font-medium text-slate-800">
                      {item.productNameSnapshot}
                    </td>
                    <td className="table-cell">{formatNumber(item.quantity)}</td>
                    <td className="table-cell">{formatMoney(item.unitPrice, settings.currency)}</td>
                    <td className="table-cell text-slate-500">
                      {item.rowDiscount ? formatMoney(item.rowDiscount, settings.currency) : '—'}
                    </td>
                    <td className="table-cell font-medium">
                      {formatMoney(item.rowTotal, settings.currency)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-4 flex justify-end">
            <dl className="w-full max-w-xs space-y-2 text-sm">
              <div className="flex justify-between">
                <dt className="text-slate-500">جمع ردیف‌ها</dt>
                <dd>{formatMoney(sale.subtotal, settings.currency)}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">تخفیف کل</dt>
                <dd>{formatMoney(sale.discount, settings.currency)}</dd>
              </div>
              <div className="flex justify-between border-t border-slate-200 pt-2 text-base font-bold">
                <dt>مبلغ نهایی</dt>
                <dd>{formatMoney(sale.total, settings.currency)}</dd>
              </div>
              <div className="flex justify-between text-xs text-slate-500">
                <dt>پرداخت‌شده</dt>
                <dd>{formatMoney(paid, settings.currency)}</dd>
              </div>
              <div className="flex justify-between text-xs">
                <dt className="text-slate-500">مانده فاکتور</dt>
                <dd className={remaining > 0 ? 'font-bold text-rose-600' : 'font-bold text-emerald-700'}>
                  {formatMoney(remaining, settings.currency)}
                </dd>
              </div>
            </dl>
          </div>

          {sale.note && (
            <p className="mt-4 rounded-xl bg-amber-50 p-3 text-xs leading-6 text-amber-800">
              توضیحات: {sale.note}
            </p>
          )}

          <div className="mt-8 flex justify-between gap-6 border-t border-dashed border-slate-300 pt-5 text-xs text-slate-400">
            <span>امضای فروشنده</span>
            <span>امضای مشتری</span>
          </div>
        </Card>

        <div className="no-print space-y-3">
          <Card className="p-4">
            <h3 className="mb-2 text-sm font-bold text-slate-800">کمیسیون این فروش</h3>
            <div className="flex items-end justify-between">
              <span className="text-xs text-slate-500">
                {formatPercent(sale.commissionRate)} از مبلغ نهایی
              </span>
              <span className="text-lg font-bold text-emerald-700">
                {formatMoney(sale.commissionAmount, settings.currency)}
              </span>
            </div>
            <p className="mt-2 text-[11px] leading-5 text-slate-400">
              این مبلغ با درصد تنظیمات زمان ثبت فاکتور محاسبه و در فاکتور ذخیره شده است.
            </p>
          </Card>

          <Card className="overflow-hidden">
            <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
              <h3 className="text-sm font-bold text-slate-800">پرداخت‌های این فاکتور</h3>
              <Link
                to={`/payments?new=1&customer=${sale.customerId}&sale=${sale.id}`}
                className="inline-flex items-center gap-1 text-xs font-medium text-brand-700 hover:underline"
              >
                <HandCoins size={14} />
                ثبت پرداخت
              </Link>
            </div>
            {payments.length === 0 ? (
              <EmptyState title="پرداختی متصل نشده" description="پرداخت اولیه یا اقساط را ثبت کنید." />
            ) : (
              <ul className="divide-y divide-slate-100">
                {[...payments]
                  .sort((a, b) => b.paymentDate - a.paymentDate)
                  .map((payment) => (
                    <li key={payment.id} className="flex items-center justify-between gap-2 px-4 py-3">
                      <div>
                        <p className="text-sm font-medium text-slate-800">
                          {formatMoney(payment.amount, settings.currency)}
                        </p>
                        <p className="mt-0.5 text-[11px] text-slate-400">
                          {formatJalali(payment.paymentDate, 'datetime')} ·{' '}
                          {paymentMethodLabel(payment.method, payment.posName)}
                        </p>
                      </div>
                      {payment.referenceNo && (
                        <Badge tone="slate" >
                          <span dir="ltr">{payment.referenceNo}</span>
                        </Badge>
                      )}
                    </li>
                  ))}
              </ul>
            )}
          </Card>

          {installmentStatuses.length > 0 && (
            <Card className="overflow-hidden">
              <div className="border-b border-slate-100 px-4 py-3">
                <h3 className="text-sm font-bold text-slate-800">برنامه اقساط</h3>
                <p className="mt-0.5 text-[11px] text-slate-400">
                  مانده اقساط{' '}
                  {formatMoney(
                    installmentStatuses.reduce((sum, item) => sum + item.remaining, 0),
                    settings.currency,
                  )}
                </p>
              </div>
              <ul className="divide-y divide-slate-100">
                {installmentStatuses.map((item) => (
                  <li key={item.due.id} className="flex items-center justify-between gap-2 px-4 py-2.5 text-xs">
                    <div>
                      <p className="text-slate-700">{formatJalali(item.due.dueDate, 'long')}</p>
                      <p className="mt-0.5 text-[10px] text-slate-400">{item.due.note}</p>
                    </div>
                    <div className="text-left">
                      <p className="font-bold text-slate-700">
                        {formatMoney(item.remaining, settings.currency)}
                      </p>
                      <Badge
                        tone={
                          item.remaining <= 0
                            ? 'emerald'
                            : item.overdue
                              ? 'rose'
                              : item.paidForDue > 0
                                ? 'amber'
                                : 'slate'
                        }
                      >
                        {item.remaining <= 0
                          ? 'تسویه'
                          : item.overdue
                            ? 'معوق'
                            : item.paidForDue > 0
                              ? 'جزئی'
                              : 'در انتظار'}
                      </Badge>
                    </div>
                  </li>
                ))}
              </ul>
            </Card>
          )}

          <Card className="p-4 text-xs leading-6 text-slate-400">
            <p>
              وضعیت فاکتور:{' '}
              {remaining <= 0 ? (
                <span className="font-medium text-emerald-600">تسویه‌شده</span>
              ) : (
                <span className="font-medium text-rose-600">
                  {formatMoney(remaining, settings.currency)} مانده
                </span>
              )}
            </p>
            <Link to="/sales" className="mt-2 inline-flex items-center gap-1 text-brand-700">
              <ArrowRight size={13} />
              بازگشت به فهرست فروش‌ها
            </Link>
          </Card>
        </div>
      </div>

      <ConfirmDialog
        open={deleteOpen}
        title="حذف فاکتور"
        message={`فاکتور ${sale.invoiceNo} حذف شود؟ حذف منطقی است و در لاگ ثبت می‌شود. پرداخت‌های ثبت‌شده حذف نمی‌شوند.`}
        confirmLabel="حذف فاکتور"
        busy={busy}
        onConfirm={remove}
        onClose={() => setDeleteOpen(false)}
      />
    </>
  )
}
