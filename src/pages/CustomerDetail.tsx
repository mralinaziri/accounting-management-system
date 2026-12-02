import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useLiveQuery } from 'dexie-react-hooks'
import {
  ArrowRight,
  CalendarClock,
  HandCoins,
  Image as ImageIcon,
  MapPin,
  Phone,
  Printer,
  ReceiptText,
  WalletCards,
} from 'lucide-react'
import { db } from '../db/db'
import { useAppSettings } from '../context/SettingsContext'
import { formatJalali } from '../lib/jalali'
import { formatMoney, formatNumber } from '../lib/format'
import { customerBalance } from '../lib/calc'
import { customerTotals, paymentsBySale } from '../lib/stats'
import { dueStatuses } from '../lib/dues'
import { printArea } from '../lib/export'
import { paymentMethodLabel, salePaymentTypeLabel } from '../lib/constants'
import type { Attachment } from '../db/types'
import {
  Badge,
  Button,
  Card,
  EmptyState,
  LoadingBlock,
  Modal,
  PageHeader,
  StatCard,
} from '../components/ui'

export default function CustomerDetail() {
  const { id } = useParams()
  const customerId = Number(id)
  const settings = useAppSettings()

  const customer = useLiveQuery(() => db.customers.get(customerId), [customerId])
  const sales = useLiveQuery(
    () =>
      db.sales
        .filter((sale) => !sale.deletedAt && sale.customerId === customerId)
        .toArray(),
    [customerId],
  )
  const payments = useLiveQuery(
    () =>
      db.payments
        .filter((payment) => !payment.deletedAt && payment.customerId === customerId)
        .toArray(),
    [customerId],
  )
  const dues = useLiveQuery(
    () =>
      db.dues
        .filter((due) => !due.deletedAt && due.customerId === customerId)
        .toArray(),
    [customerId],
  )
  const attachments = useLiveQuery(() => db.attachments.toArray(), [])
  const [statementOpen, setStatementOpen] = useState(false)
  const [photo, setPhoto] = useState<Attachment | null>(null)

  const stats = useMemo(() => {
    const totals = customerTotals(sales ?? [], payments ?? [])
    const row = totals.get(customerId) ?? { totalSales: 0, totalPaid: 0 }
    return {
      ...row,
      balance: customerBalance(row.totalSales, row.totalPaid),
      paidBySale: paymentsBySale(payments ?? []),
    }
  }, [sales, payments, customerId])

  const installments = useMemo(() => {
    if (!dues) return []
    return (sales ?? [])
      .flatMap((sale) => {
        const saleDues = dues.filter((due) => due.saleId === sale.id)
        if (!saleDues.length) return []
        return dueStatuses(saleDues, stats.paidBySale.get(sale.id!) ?? 0, Date.now()).map(
          (status) => ({ ...status, invoiceNo: sale.invoiceNo, saleId: sale.id! }),
        )
      })
      .sort((a, b) => a.due.dueDate - b.due.dueDate)
  }, [dues, sales, stats.paidBySale])

  const photos = useMemo(() => {
    if (!attachments) return []
    const ids = new Set<number>()
    for (const sale of sales ?? []) if (sale.attachmentId) ids.add(sale.attachmentId)
    for (const payment of payments ?? []) if (payment.attachmentId) ids.add(payment.attachmentId)
    return attachments.filter((attachment) => attachment.id && ids.has(attachment.id))
  }, [attachments, sales, payments])

  const statementRows = useMemo(() => {
    const events = [
      ...(sales ?? []).map((sale) => ({
        id: `s-${sale.id}`,
        date: sale.saleDate,
        label: `فاکتور ${sale.invoiceNo}`,
        debit: sale.total,
        credit: 0,
      })),
      ...(payments ?? []).map((payment) => ({
        id: `p-${payment.id}`,
        date: payment.paymentDate,
        label: payment.saleId ? `پرداخت فاکتور` : 'پرداخت عمومی',
        debit: 0,
        credit: payment.amount,
      })),
    ].sort((a, b) => a.date - b.date)
    let balance = 0
    return events.map((event) => {
      balance += event.debit - event.credit
      return { ...event, balance }
    })
  }, [sales, payments])

  if (!customer || !sales || !payments || !attachments) {
    return (
      <>
        <PageHeader title="مشتری" />
        <LoadingBlock />
      </>
    )
  }

  if (customer.deletedAt) {
    return (
      <Card className="p-8 text-center">
        <p className="font-medium text-slate-700">این مشتری حذف شده است.</p>
        <Link to="/customers" className="mt-3 inline-block text-sm text-brand-700 hover:underline">
          بازگشت به مشتری‌ها
        </Link>
      </Card>
    )
  }

  return (
    <>
      <PageHeader
        title={customer.name}
        description="تاریخچه فروش، پرداخت و مانده حساب"
        actions={
          <>
            <Link
              to={`/payments?new=1&customer=${customer.id}`}
              className="inline-flex h-11 items-center gap-2 rounded-xl bg-brand-700 px-4 text-sm font-medium text-white hover:bg-brand-800"
            >
              <HandCoins size={16} />
              ثبت پرداخت
            </Link>
            <Button variant="secondary" onClick={() => setStatementOpen(true)}>
              <Printer size={16} />
              صورت‌حساب / چاپ
            </Button>
            <Link
              to="/customers"
              className="inline-flex h-11 items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 text-sm text-slate-700 hover:bg-slate-50"
            >
              <ArrowRight size={16} />
              بازگشت
            </Link>
          </>
        }
      />

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="مجموع خرید" value={formatMoney(stats.totalSales, settings.currency)} icon={ReceiptText} />
        <StatCard
          label="مجموع پرداخت‌شده"
          value={formatMoney(stats.totalPaid, settings.currency)}
          icon={WalletCards}
          tone="emerald"
        />
        <StatCard
          label="مانده بدهی"
          value={formatMoney(stats.balance, settings.currency)}
          tone={stats.balance > 0 ? 'rose' : 'emerald'}
          hint={stats.balance < 0 ? 'مشتری بستانکار است' : undefined}
        />
        <StatCard
          label="تعداد فاکتور"
          value={formatNumber(sales.length)}
          hint={`${formatNumber(payments.length)} پرداخت`}
          tone="sky"
        />
      </div>

      <Card className="mt-4 p-4">
        <div className="grid gap-2 text-sm text-slate-600 sm:grid-cols-2">
          <p className="flex items-center gap-2">
            <Phone size={15} className="text-slate-400" />
            <span dir="ltr">{customer.phone || 'شماره ثبت نشده'}</span>
          </p>
          <p className="flex items-center gap-2">
            <MapPin size={15} className="text-slate-400" />
            {customer.address || 'آدرس ثبت نشده'}
          </p>
        </div>
        {customer.note && (
          <p className="mt-3 rounded-xl bg-slate-50 p-3 text-xs leading-6 text-slate-500">
            {customer.note}
          </p>
        )}
      </Card>

      {installments.length > 0 && (
        <Card className="mt-4 overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
            <div>
              <h2 className="text-sm font-bold text-slate-800">اقساط و سررسیدها</h2>
              <p className="mt-0.5 text-[11px] text-slate-400">
                {formatNumber(installments.filter((item) => item.remaining > 0).length)} قسط پرداخت‌نشده
                از {formatNumber(installments.length)} قسط
              </p>
            </div>
            <Badge tone="sky">
              مانده اقساط{' '}
              {formatMoney(
                installments.reduce((sum, item) => sum + item.remaining, 0),
                settings.currency,
              )}
            </Badge>
          </div>
          <ul className="divide-y divide-slate-100">
            {installments.slice(0, 12).map((item) => (
              <li key={item.due.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                <div className="min-w-0 flex-1">
                  <p className="text-sm text-slate-700">
                    {formatJalali(item.due.dueDate, 'long')}
                    <span className="mr-2 text-[11px] text-slate-400">فاکتور {item.invoiceNo}</span>
                  </p>
                  <p className="mt-0.5 text-[11px] text-slate-400">{item.due.note}</p>
                </div>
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
                        ? 'پرداخت جزئی'
                        : 'در انتظار'}
                </Badge>
                <span className="text-sm font-bold text-slate-700">
                  {formatMoney(item.remaining, settings.currency)}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {photos.length > 0 && (
        <Card className="mt-4 p-4">
          <h2 className="mb-1 text-sm font-bold text-slate-800">عکس‌ها و اسناد مرتبط</h2>
          <p className="mb-3 text-[11px] text-slate-400">
            عکس صفحه دفتر یا رسیدهای متصل به خریدها و پرداخت‌های این مشتری
          </p>
          <div className="flex flex-wrap gap-2">
            {photos.map((attachment) => (
              <button
                key={attachment.id}
                type="button"
                onClick={() => setPhoto(attachment)}
                className="h-20 w-20 overflow-hidden rounded-xl border border-slate-200 bg-slate-50"
              >
                <img
                  src={attachment.compressedDataUrl}
                  alt={attachment.fileName}
                  className="h-full w-full object-cover"
                />
              </button>
            ))}
          </div>
        </Card>
      )}

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card className="overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
            <h2 className="text-sm font-bold text-slate-800">فاکتورها</h2>
            <Link to={`/sales?customer=${customer.id}`} className="text-xs text-slate-400">
              {formatNumber(sales.length)} فاکتور
            </Link>
          </div>
          {sales.length === 0 ? (
            <EmptyState icon={ReceiptText} title="فاکتوری ندارد" />
          ) : (
            <ul className="divide-y divide-slate-100">
              {[...sales]
                .sort((a, b) => b.saleDate - a.saleDate)
                .map((sale) => {
                  const paid = stats.paidBySale.get(sale.id!) ?? 0
                  const remaining = sale.total - paid
                  return (
                    <li key={sale.id}>
                      <Link
                        to={`/sales/${sale.id}`}
                        className="flex items-center justify-between gap-3 px-4 py-3 hover:bg-slate-50"
                      >
                        <div className="min-w-0">
                          <p className="text-sm font-medium text-slate-800" dir="ltr">
                            {sale.invoiceNo}
                          </p>
                          <p className="mt-0.5 text-[11px] text-slate-400">
                            {formatJalali(sale.saleDate, 'long')} ·{' '}
                            {salePaymentTypeLabel(sale.paymentType)}
                          </p>
                        </div>
                        <div className="shrink-0 text-left">
                          <p className="text-sm font-bold text-slate-800">
                            {formatMoney(sale.total, settings.currency)}
                          </p>
                          {remaining <= 0 ? (
                            <span className="text-[11px] text-emerald-600">تسویه</span>
                          ) : (
                            <span className="text-[11px] text-rose-500">
                              مانده {formatMoney(remaining, settings.currency)}
                            </span>
                          )}
                        </div>
                      </Link>
                    </li>
                  )
                })}
            </ul>
          )}
        </Card>

        <Card className="overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
            <h2 className="text-sm font-bold text-slate-800">پرداخت‌ها</h2>
            <Link to={`/payments?customer=${customer.id}`} className="text-xs text-slate-400">
              {formatNumber(payments.length)} پرداخت
            </Link>
          </div>
          {payments.length === 0 ? (
            <EmptyState icon={WalletCards} title="پرداختی ندارد" />
          ) : (
            <ul className="divide-y divide-slate-100">
              {[...payments]
                .sort((a, b) => b.paymentDate - a.paymentDate)
                .map((payment) => (
                  <li key={payment.id} className="flex items-center justify-between gap-3 px-4 py-3">
                    <div className="min-w-0">
                      <p className="text-sm font-medium text-emerald-700">
                        {formatMoney(payment.amount, settings.currency)}
                      </p>
                      <p className="mt-0.5 text-[11px] text-slate-400">
                        {formatJalali(payment.paymentDate, 'datetime')} ·{' '}
                        {paymentMethodLabel(payment.method, payment.posName)}
                      </p>
                    </div>
                    <div className="shrink-0">
                      {payment.saleId ? (
                        <Badge tone="brand">متصل به فاکتور</Badge>
                      ) : (
                        <Badge tone="slate">پرداخت عمومی</Badge>
                      )}
                    </div>
                  </li>
                ))}
            </ul>
          )}
        </Card>
      </div>

      <Modal
        open={statementOpen}
        onClose={() => setStatementOpen(false)}
        title="صورت‌حساب مشتری"
        size="lg"
        footer={
          <>
            <Button variant="secondary" onClick={() => setStatementOpen(false)}>
              بستن
            </Button>
            <Button onClick={() => printArea()}>
              <Printer size={16} />
              چاپ / ذخیره PDF
            </Button>
          </>
        }
      >
        <div className="print-area space-y-4" dir="rtl">
          <div className="border-b border-dashed border-slate-300 pb-3 text-center">
            <p className="text-base font-bold text-slate-900">{settings.storeName}</p>
            {settings.storePhone && (
              <p className="mt-1 text-xs text-slate-500" dir="ltr">
                {settings.storePhone}
              </p>
            )}
            <p className="mt-2 text-sm font-medium text-slate-700">صورت‌حساب مشتری</p>
            <p className="mt-1 text-xs text-slate-500">
              {customer.name} · {formatJalali(Date.now(), 'long')}
            </p>
          </div>
          <table className="w-full border-collapse text-xs">
            <thead>
              <tr className="bg-slate-50">
                <th className="border border-slate-200 px-2 py-1.5 text-right">تاریخ</th>
                <th className="border border-slate-200 px-2 py-1.5 text-right">شرح</th>
                <th className="border border-slate-200 px-2 py-1.5 text-right">بدهکار</th>
                <th className="border border-slate-200 px-2 py-1.5 text-right">بستانکار</th>
                <th className="border border-slate-200 px-2 py-1.5 text-right">مانده</th>
              </tr>
            </thead>
            <tbody>
              {statementRows.length === 0 ? (
                <tr>
                  <td colSpan={5} className="border border-slate-200 px-2 py-4 text-center text-slate-400">
                    تراکنشی ثبت نشده است
                  </td>
                </tr>
              ) : (
                statementRows.map((row) => (
                  <tr key={row.id}>
                    <td className="border border-slate-200 px-2 py-1.5">
                      {formatJalali(row.date, 'long')}
                    </td>
                    <td className="border border-slate-200 px-2 py-1.5">{row.label}</td>
                    <td className="border border-slate-200 px-2 py-1.5">
                      {row.debit ? formatMoney(row.debit, settings.currency) : '—'}
                    </td>
                    <td className="border border-slate-200 px-2 py-1.5">
                      {row.credit ? formatMoney(row.credit, settings.currency) : '—'}
                    </td>
                    <td className="border border-slate-200 px-2 py-1.5 font-bold">
                      {formatMoney(row.balance, settings.currency)}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
            <tfoot>
              <tr className="bg-slate-50 font-bold">
                <td colSpan={2} className="border border-slate-200 px-2 py-1.5">
                  مانده نهایی
                </td>
                <td className="border border-slate-200 px-2 py-1.5">
                  {formatMoney(stats.totalSales, settings.currency)}
                </td>
                <td className="border border-slate-200 px-2 py-1.5">
                  {formatMoney(stats.totalPaid, settings.currency)}
                </td>
                <td className="border border-slate-200 px-2 py-1.5 text-rose-700">
                  {formatMoney(stats.balance, settings.currency)}
                </td>
              </tr>
            </tfoot>
          </table>
          <p className="text-center text-[11px] text-slate-400">
            این صورت‌حساب از داده‌های همین برنامه ساخته شده است.
          </p>
        </div>
      </Modal>

      <Modal
        open={!!photo}
        onClose={() => setPhoto(null)}
        title={photo?.fileName ?? 'سند'}
        size="xl"
      >
        {photo && (
          <div className="space-y-2">
            <img
              src={photo.originalDataUrl}
              alt={photo.fileName}
              className="mx-auto max-h-[70vh] w-auto rounded-xl"
            />
            <p className="flex items-center justify-center gap-1 text-[11px] text-slate-400">
              <ImageIcon size={12} />
              {photo.kind === 'receipt' ? 'رسید پرداخت' : 'صفحه دفتر'}
            </p>
          </div>
        )}
      </Modal>
    </>
  )
}
