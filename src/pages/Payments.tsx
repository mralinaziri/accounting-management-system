import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useLiveQuery } from 'dexie-react-hooks'
import { Download, HandCoins, Plus, Printer, ScanLine, Trash2, WalletCards, X } from 'lucide-react'
import { db } from '../db/db'
import type { Attachment, Payment, PaymentMethod } from '../db/types'
import { addPayment, deletePayment } from '../db/queries'
import { useAppSettings } from '../context/SettingsContext'
import { combineJalaliDateTime, formatJalali, splitDateTime } from '../lib/jalali'
import { formatMoney, formatNumber, toEnDigits } from '../lib/format'
import { customerTotals, paymentsBySale } from '../lib/stats'
import { PAYMENT_METHODS, paymentMethodLabel } from '../lib/constants'
import { exportExcel, printArea } from '../lib/export'
import { takePaymentPrefill } from '../lib/prefill'
import { DateRangeFilter, EMPTY_RANGE, inRange, rangeToMs, type DateRange } from '../components/DateFilters'
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  Field,
  Input,
  LoadingBlock,
  Modal,
  NumericInput,
  PageHeader,
  SearchInput,
  Select,
  Textarea,
} from '../components/ui'

interface PaymentFormState {
  customerId: number | ''
  saleId: number | ''
  amount: number
  dateText: string
  timeText: string
  method: PaymentMethod
  posName: string
  referenceNo: string
  note: string
  attachmentId?: number
}

interface ReceiptData {
  payment: Payment
  customerName: string
  invoiceNo: string
}

const emptyForm = (posName: string): PaymentFormState => {
  const now = splitDateTime(Date.now())
  return {
    customerId: '',
    saleId: '',
    amount: 0,
    dateText: now.date,
    timeText: now.time,
    method: 'cash',
    posName,
    referenceNo: '',
    note: '',
    attachmentId: undefined,
  }
}

export default function Payments() {
  const settings = useAppSettings()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()

  const payments = useLiveQuery(() => db.payments.filter((p) => !p.deletedAt).toArray(), [])
  const sales = useLiveQuery(() => db.sales.filter((s) => !s.deletedAt).toArray(), [])
  const customers = useLiveQuery(() => db.customers.filter((c) => !c.deletedAt).toArray(), [])

  const [search, setSearch] = useState('')
  const [range, setRange] = useState<DateRange>(EMPTY_RANGE)
  const [customerFilter, setCustomerFilter] = useState('')
  const [methodFilter, setMethodFilter] = useState('')
  const [posFilter, setPosFilter] = useState('')

  const [formOpen, setFormOpen] = useState(false)
  const [form, setForm] = useState<PaymentFormState>(emptyForm(settings.posList[0] ?? 'ملت'))
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [overpayOpen, setOverpayOpen] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<Payment | null>(null)
  const [receipt, setReceipt] = useState<ReceiptData | null>(null)
  const [prefillCustomerName, setPrefillCustomerName] = useState('')
  const formAttachment = useLiveQuery(
    () =>
      form.attachmentId
        ? db.attachments.get(form.attachmentId)
        : Promise.resolve(undefined),
    [form.attachmentId],
  ) as Attachment | undefined

  const paidMap = useMemo(() => paymentsBySale(payments ?? []), [payments])
  const totals = useMemo(() => customerTotals(sales ?? [], payments ?? []), [sales, payments])

  const openForm = (customerId?: number, saleId?: number) => {
    setForm({ ...emptyForm(settings.posList[0] ?? 'ملت'), customerId: customerId ?? '', saleId: saleId ?? '' })
    setError('')
    setPrefillCustomerName('')
    setFormOpen(true)
  }

  // پیش‌نویس اسکن رسید/ثبت سریع؛ فقط فرم را پر می‌کند و ثبت با تأیید کاربر است
  useEffect(() => {
    if (!formOpen || !customers) return
    const prefill = takePaymentPrefill()
    if (!prefill) return
    const match = prefill.customerName
      ? customers.find((customer) => customer.name.trim() === prefill.customerName?.trim())
      : undefined
    if (!match && prefill.customerName) setPrefillCustomerName(prefill.customerName)
    setForm((current) => ({
      ...current,
      customerId: match?.id ?? current.customerId,
      amount: prefill.amount && prefill.amount > 0 ? prefill.amount : current.amount,
      dateText: prefill.dateText || current.dateText,
      timeText: prefill.timeText || current.timeText,
      method: prefill.method ?? current.method,
      posName: prefill.posName || current.posName,
      referenceNo: prefill.referenceNo || current.referenceNo,
      note: prefill.note || current.note,
      attachmentId: prefill.attachmentId,
    }))
  }, [formOpen, customers])

  useEffect(() => {
    const wantsNew = searchParams.get('new') === '1'
    const customerParam = searchParams.get('customer')
    const saleParam = searchParams.get('sale')
    if (!wantsNew && !customerParam) return
    if (customerParam && !wantsNew) setCustomerFilter(customerParam)
    if (wantsNew) {
      openForm(
        customerParam ? Number(customerParam) : undefined,
        saleParam ? Number(saleParam) : undefined,
      )
    }
    setSearchParams({}, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams])

  const posOptions = useMemo(() => {
    const set = new Set(settings.posList)
    for (const payment of payments ?? []) {
      if (payment.posName) set.add(payment.posName)
    }
    return Array.from(set)
  }, [payments, settings.posList])

  const paymentOptions = settings.paymentMethods?.length
    ? PAYMENT_METHODS.filter((method) => settings.paymentMethods.includes(method.value))
    : PAYMENT_METHODS

  const filtered = useMemo(() => {
    if (!payments) return []
    const { start, end } = rangeToMs(range)
    const query = toEnDigits(search.trim()).toLowerCase()
    const nameOf = (id: number) => customers?.find((customer) => customer.id === id)?.name ?? ''
    return payments
      .filter((payment) => {
        if (!inRange(payment.paymentDate, start, end)) return false
        if (customerFilter && payment.customerId !== Number(customerFilter)) return false
        if (methodFilter && payment.method !== methodFilter) return false
        if (posFilter && payment.posName !== posFilter) return false
        if (query) {
          const haystack = `${nameOf(payment.customerId)} ${payment.referenceNo} ${payment.note}`.toLowerCase()
          if (!haystack.includes(query)) return false
        }
        return true
      })
      .sort((a, b) => b.paymentDate - a.paymentDate)
  }, [payments, customers, range, customerFilter, methodFilter, posFilter, search])

  const selectedCustomer = form.customerId ? Number(form.customerId) : null
  const selectedTotals = selectedCustomer ? totals.get(selectedCustomer) : undefined
  const customerDebt = selectedTotals
    ? selectedTotals.totalSales - selectedTotals.totalPaid
    : 0
  const customerSales = useMemo(
    () => (sales ?? []).filter((sale) => sale.customerId === selectedCustomer),
    [sales, selectedCustomer],
  )
  const selectedSale = customerSales.find((sale) => sale.id === form.saleId)
  const selectedSaleRemaining = selectedSale
    ? selectedSale.total - (paidMap.get(selectedSale.id!) ?? 0)
    : null

  const overpay =
    form.amount > 0 &&
    (form.amount > customerDebt || (selectedSaleRemaining !== null && form.amount > selectedSaleRemaining))

  const savePayment = async () => {
    setBusy(true)
    try {
      const paymentDate = combineJalaliDateTime(form.dateText, form.timeText)
      if (paymentDate === null) throw new Error('تاریخ پرداخت معتبر نیست')
      if (!form.customerId) throw new Error('مشتری را انتخاب کنید')
      if (!(form.amount > 0)) throw new Error('مبلغ پرداخت را وارد کنید')
      if (form.method === 'pos' && !form.posName) throw new Error('پوز کارت‌خوان را انتخاب کنید')
      const id = await addPayment({
        customerId: Number(form.customerId),
        saleId: form.saleId ? Number(form.saleId) : null,
        amount: form.amount,
        paymentDate,
        method: form.method,
        posName: form.method === 'pos' ? form.posName : '',
        referenceNo: form.referenceNo,
        note: form.note,
        attachmentId: form.attachmentId,
      })
      const saved = await db.payments.get(id)
      if (saved) {
        setReceipt({
          payment: saved,
          customerName:
            customers?.find((customer) => customer.id === saved.customerId)?.name ?? '',
          invoiceNo: saved.saleId
            ? sales?.find((sale) => sale.id === saved.saleId)?.invoiceNo ?? ''
            : '',
        })
      }
      setFormOpen(false)
      setOverpayOpen(false)
      setForm(emptyForm(settings.posList[0] ?? 'ملت'))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'ثبت پرداخت انجام نشد')
      setOverpayOpen(false)
    } finally {
      setBusy(false)
    }
  }

  const submit = () => {
    setError('')
    if (!form.customerId) {
      setError('مشتری را انتخاب کنید')
      return
    }
    if (!(form.amount > 0)) {
      setError('مبلغ پرداخت باید بزرگ‌تر از صفر باشد')
      return
    }
    if (overpay) {
      setOverpayOpen(true)
      return
    }
    void savePayment()
  }

  const remove = async () => {
    if (!deleteTarget?.id) return
    setBusy(true)
    try {
      await deletePayment(deleteTarget.id)
      setDeleteTarget(null)
    } finally {
      setBusy(false)
    }
  }

  const exportList = () => {
    exportExcel('پرداخت‌ها', [
      {
        name: 'پرداخت‌ها',
        rows: filtered.map((payment) => ({
          'تاریخ': formatJalali(payment.paymentDate, 'long'),
          'ساعت': formatJalali(payment.paymentDate, 'time'),
          مشتری: customers?.find((customer) => customer.id === payment.customerId)?.name ?? '',
          'مبلغ': payment.amount,
          'روش پرداخت': paymentMethodLabel(payment.method),
          'پوز': payment.posName,
          'شماره پیگیری': payment.referenceNo,
          'شماره فاکتور': payment.saleId
            ? sales?.find((sale) => sale.id === payment.saleId)?.invoiceNo ?? ''
            : 'پرداخت عمومی',
          توضیحات: payment.note,
        })),
      },
    ])
  }

  if (!payments || !sales || !customers) {
    return (
      <>
        <PageHeader title="پرداخت‌ها" />
        <LoadingBlock />
      </>
    )
  }

  const totalFiltered = filtered.reduce((sum, payment) => sum + payment.amount, 0)

  return (
    <>
      <PageHeader
        title="پرداخت‌ها و اقساط"
        description="ثبت پرداخت مشتری و به‌روزرسانی خودکار بدهی"
        actions={
          <>
            <Button variant="secondary" onClick={exportList} disabled={!filtered.length}>
              <Download size={16} />
              خروجی اکسل
            </Button>
            <Button variant="secondary" onClick={() => navigate('/receipt')}>
              <ScanLine size={16} />
              اسکن رسید
            </Button>
            <Button onClick={() => openForm()}>
              <Plus size={17} />
              ثبت پرداخت
            </Button>
          </>
        }
      />

      <Card className="space-y-3 p-3">
        <div className="grid gap-2 md:grid-cols-4">
          <SearchInput
            value={search}
            onChange={setSearch}
            placeholder="جستجو با نام، پیگیری یا توضیحات…"
          />
          <Select value={customerFilter} onChange={(event) => setCustomerFilter(event.target.value)}>
            <option value="">همه مشتری‌ها</option>
            {customers.map((customer) => (
              <option key={customer.id} value={customer.id}>
                {customer.name}
              </option>
            ))}
          </Select>
          <Select value={methodFilter} onChange={(event) => setMethodFilter(event.target.value)}>
            <option value="">همه روش‌ها</option>
            {PAYMENT_METHODS.map((method) => (
              <option key={method.value} value={method.value}>
                {method.label}
              </option>
            ))}
          </Select>
          <Select value={posFilter} onChange={(event) => setPosFilter(event.target.value)}>
            <option value="">همه پوزها</option>
            {posOptions.map((pos) => (
              <option key={pos} value={pos}>
                پوز {pos}
              </option>
            ))}
          </Select>
        </div>
        <DateRangeFilter range={range} onChange={setRange} compact />
      </Card>

      <Card className="mt-4 overflow-hidden">
        {filtered.length === 0 ? (
          <EmptyState
            icon={WalletCards}
            title="پرداختی مطابق فیلتر پیدا نشد"
            description="فیلترها را تغییر دهید یا پرداخت جدیدی ثبت کنید."
            action={
              <Button onClick={() => openForm()}>
                <Plus size={17} />
                ثبت پرداخت
              </Button>
            }
          />
        ) : (
          <div className="scroll-x">
            <table className="w-full min-w-[900px] border-collapse">
              <thead className="bg-slate-50">
                <tr>
                  <th className="table-head">تاریخ</th>
                  <th className="table-head">مشتری</th>
                  <th className="table-head">مبلغ</th>
                  <th className="table-head">روش / پوز</th>
                  <th className="table-head">فاکتور</th>
                  <th className="table-head">پیگیری</th>
                  <th className="table-head">عملیات</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filtered.map((payment) => (
                  <tr key={payment.id} className="hover:bg-slate-50/60">
                    <td className="table-cell">
                      <span className="block">{formatJalali(payment.paymentDate)}</span>
                      <span className="text-[11px] text-slate-400">
                        {formatJalali(payment.paymentDate, 'time')}
                      </span>
                    </td>
                    <td className="table-cell">
                      {customers.find((customer) => customer.id === payment.customerId)?.name ?? '—'}
                    </td>
                    <td className="table-cell font-bold text-emerald-700">
                      {formatMoney(payment.amount, settings.currency)}
                    </td>
                    <td className="table-cell">
                      <Badge tone={payment.method === 'pos' ? 'sky' : 'slate'}>
                        {paymentMethodLabel(payment.method, payment.posName)}
                      </Badge>
                    </td>
                    <td className="table-cell">
                      {payment.saleId ? (
                        <span dir="ltr" className="text-xs text-slate-600">
                          {sales.find((sale) => sale.id === payment.saleId)?.invoiceNo ?? '—'}
                        </span>
                      ) : (
                        <span className="text-xs text-slate-400">عمومی</span>
                      )}
                    </td>
                    <td className="table-cell text-xs text-slate-500" dir="ltr">
                      {payment.referenceNo || '—'}
                    </td>
                    <td className="table-cell">
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() =>
                            setReceipt({
                              payment,
                              customerName:
                                customers.find((customer) => customer.id === payment.customerId)
                                  ?.name ?? '',
                              invoiceNo: payment.saleId
                                ? sales.find((sale) => sale.id === payment.saleId)?.invoiceNo ?? ''
                                : '',
                            })
                          }
                          className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                          aria-label="رسید"
                        >
                          <Printer size={15} />
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleteTarget(payment)}
                          className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                          aria-label="حذف پرداخت"
                        >
                          <Trash2 size={15} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {filtered.length > 0 && (
        <Card className="mt-3 flex flex-wrap items-center justify-between gap-3 p-4 text-sm">
          <span className="text-slate-500">{formatNumber(filtered.length)} پرداخت</span>
          <span className="text-slate-500">
            جمع پرداخت‌های فیلترشده:{' '}
            <strong className="text-emerald-700">{formatMoney(totalFiltered, settings.currency)}</strong>
          </span>
        </Card>
      )}

      <Modal
        open={formOpen}
        onClose={() => setFormOpen(false)}
        title="ثبت پرداخت / قسط"
        description="پرداخت می‌تواند به یک فاکتور خاص یا به‌صورت عمومی برای مشتری ثبت شود."
        footer={
          <>
            <Button variant="secondary" onClick={() => setFormOpen(false)} disabled={busy}>
              انصراف
            </Button>
            <Button onClick={submit} disabled={busy}>
              {busy ? 'در حال ثبت…' : 'ثبت پرداخت'}
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          {prefillCustomerName && !form.customerId && (
            <p className="rounded-lg bg-amber-50 px-3 py-2 text-[11px] leading-5 text-amber-800">
              مشتری «{prefillCustomerName}» در فهرست پیدا نشد؛ از فهرست انتخاب کنید یا ابتدا در بخش
              مشتری‌ها اضافه کنید.
            </p>
          )}
          {form.attachmentId && (
            <div className="flex items-center gap-3 rounded-xl border border-emerald-200 bg-emerald-50/60 p-2.5">
              {formAttachment ? (
                <img
                  src={formAttachment.compressedDataUrl}
                  alt="رسید"
                  className="h-14 w-14 rounded-lg object-cover"
                />
              ) : null}
              <div className="min-w-0 flex-1 text-[11px] leading-5 text-emerald-800">
                تصویر رسید به این پرداخت متصل می‌شود؛ شماره کارت ذخیره نشده است.
              </div>
              <button
                type="button"
                onClick={() => setForm((current) => ({ ...current, attachmentId: undefined }))}
                className="grid h-7 w-7 place-items-center rounded-lg text-emerald-700 hover:bg-emerald-100"
                aria-label="حذف پیوست رسید"
              >
                <X size={14} />
              </button>
            </div>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="مشتری *">
              <Select
                value={form.customerId}
                onChange={(event) => {
                  const customerId = event.target.value ? Number(event.target.value) : ''
                  setForm((current) => ({ ...current, customerId, saleId: '' }))
                }}
              >
                <option value="">انتخاب مشتری…</option>
                {customers.map((customer) => (
                  <option key={customer.id} value={customer.id}>
                    {customer.name}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="فاکتور مرتبط (اختیاری)">
              <Select
                value={form.saleId}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    saleId: event.target.value ? Number(event.target.value) : '',
                  }))
                }
                disabled={!selectedCustomer}
              >
                <option value="">پرداخت عمومی مشتری</option>
                {customerSales.map((sale) => {
                  const remaining = sale.total - (paidMap.get(sale.id!) ?? 0)
                  return (
                    <option key={sale.id} value={sale.id}>
                      {sale.invoiceNo} — مانده {formatNumber(remaining, 0)}
                    </option>
                  )
                })}
              </Select>
            </Field>
          </div>

          {selectedCustomer && (
            <div className="rounded-xl bg-slate-50 px-3 py-2 text-xs text-slate-500">
              مانده حساب مشتری:{' '}
              <strong className={customerDebt > 0 ? 'text-rose-600' : 'text-emerald-600'}>
                {formatMoney(customerDebt, settings.currency)}
              </strong>
              {selectedSaleRemaining !== null && (
                <span className="mr-2">
                  · مانده این فاکتور:{' '}
                  <strong className="text-slate-700">
                    {formatMoney(selectedSaleRemaining, settings.currency)}
                  </strong>
                </span>
              )}
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="مبلغ پرداخت *">
              <NumericInput
                value={form.amount}
                onValueChange={(amount) => setForm((current) => ({ ...current, amount }))}
                placeholder="۰"
                words
                currency={settings.currency}
              />
            </Field>
            <Field label="روش پرداخت">
              <Select
                value={form.method}
                onChange={(event) =>
                  setForm((current) => ({ ...current, method: event.target.value as PaymentMethod }))
                }
              >
                {paymentOptions.map((method) => (
                  <option key={method.value} value={method.value}>
                    {method.label}
                  </option>
                ))}
              </Select>
            </Field>
          </div>

          {form.method === 'pos' && (
            <Field label="انتخاب پوز *">
              <Select
                value={form.posName}
                onChange={(event) => setForm((current) => ({ ...current, posName: event.target.value }))}
              >
                <option value="">انتخاب پوز…</option>
                {posOptions.map((pos) => (
                  <option key={pos} value={pos}>
                    پوز {pos}
                  </option>
                ))}
              </Select>
            </Field>
          )}

          {overpay && (
            <p className="rounded-lg bg-amber-50 p-2.5 text-xs leading-6 text-amber-700">
              مبلغ وارد‌شده از بدهی مشتری بیشتر است. ثبت با تأیید شما انجام می‌شود.
            </p>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="تاریخ پرداخت *">
              <Input
                dir="ltr"
                inputMode="numeric"
                className="text-center tnum"
                value={form.dateText}
                onChange={(event) =>
                  setForm((current) => ({ ...current, dateText: event.target.value }))
                }
                placeholder="1403/05/12"
              />
            </Field>
            <Field label="ساعت">
              <Input
                type="time"
                dir="ltr"
                className="text-center tnum"
                value={form.timeText}
                onChange={(event) =>
                  setForm((current) => ({ ...current, timeText: event.target.value }))
                }
              />
            </Field>
          </div>

          <Field label="شماره پیگیری / مرجع (اختیاری)">
            <Input
              dir="ltr"
              className="text-left tnum"
              value={form.referenceNo}
              onChange={(event) =>
                setForm((current) => ({ ...current, referenceNo: event.target.value }))
              }
            />
          </Field>

          <Field label="توضیحات">
            <Textarea
              value={form.note}
              onChange={(event) => setForm((current) => ({ ...current, note: event.target.value }))}
              placeholder="مثلاً: قسط دوم"
            />
          </Field>

          {error && <p className="text-sm text-rose-600">{error}</p>}
        </div>
      </Modal>

      <ConfirmDialog
        open={overpayOpen}
        title="مبلغ بیشتر از بدهی"
        message={`مبلغ پرداخت ${formatMoney(form.amount, settings.currency)} از بدهی فعلی مشتری (${formatMoney(
          customerDebt,
          settings.currency,
        )}) بیشتر است. با تأیید، پرداخت ثبت می‌شود و مانده مشتری بستانکار خواهد شد.`}
        confirmLabel="ثبت با تأیید"
        tone="primary"
        busy={busy}
        onConfirm={() => void savePayment()}
        onClose={() => setOverpayOpen(false)}
      />

      <ConfirmDialog
        open={!!deleteTarget}
        title="حذف پرداخت"
        message={`پرداخت ${formatMoney(
          deleteTarget?.amount ?? 0,
          settings.currency,
        )} حذف شود؟ حذف منطقی است، در لاگ ثبت می‌شود و بدهی مشتری دوباره محاسبه می‌شود.`}
        confirmLabel="حذف پرداخت"
        busy={busy}
        onConfirm={remove}
        onClose={() => setDeleteTarget(null)}
      />

      <Modal
        open={!!receipt}
        onClose={() => setReceipt(null)}
        title="رسید پرداخت"
        footer={
          <>
            <Button variant="secondary" onClick={() => setReceipt(null)}>
              بستن
            </Button>
            <Button onClick={() => printArea()}>
              <Printer size={16} />
              چاپ رسید
            </Button>
          </>
        }
      >
        {receipt && (
          <div className="print-area space-y-4">
            <div className="border-b border-dashed border-slate-300 pb-3 text-center">
              <p className="text-base font-bold text-slate-900">{settings.storeName}</p>
              {settings.storePhone && (
                <p className="mt-1 text-xs text-slate-500" dir="ltr">
                  {settings.storePhone}
                </p>
              )}
              <p className="mt-2 text-sm font-medium text-slate-700">رسید پرداخت مشتری</p>
            </div>
            <dl className="space-y-2 text-sm">
              <div className="flex justify-between">
                <dt className="text-slate-500">مشتری</dt>
                <dd className="font-medium">{receipt.customerName}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">مبلغ</dt>
                <dd className="font-bold text-emerald-700">
                  {formatMoney(receipt.payment.amount, settings.currency)}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">تاریخ و ساعت</dt>
                <dd>{formatJalali(receipt.payment.paymentDate, 'datetime')}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">روش پرداخت</dt>
                <dd>{paymentMethodLabel(receipt.payment.method, receipt.payment.posName)}</dd>
              </div>
              {receipt.invoiceNo && (
                <div className="flex justify-between">
                  <dt className="text-slate-500">فاکتور</dt>
                  <dd dir="ltr">{receipt.invoiceNo}</dd>
                </div>
              )}
              {receipt.payment.referenceNo && (
                <div className="flex justify-between">
                  <dt className="text-slate-500">شماره پیگیری</dt>
                  <dd dir="ltr">{receipt.payment.referenceNo}</dd>
                </div>
              )}
              {receipt.payment.note && (
                <div className="flex justify-between">
                  <dt className="text-slate-500">توضیحات</dt>
                  <dd>{receipt.payment.note}</dd>
                </div>
              )}
            </dl>
            <div className="flex justify-between border-t border-dashed border-slate-300 pt-6 text-xs text-slate-400">
              <span>امضای فروشنده</span>
              <span>امضای مشتری</span>
            </div>
          </div>
        )}
      </Modal>

      <div className="mt-3 flex items-center gap-2 text-xs text-slate-400">
        <HandCoins size={14} />
        پرداخت‌های عمومی در مانده کل مشتری لحاظ می‌شوند؛ برای به‌روزرسانی مانده هر فاکتور، پرداخت را
        به همان فاکتور متصل کنید.
      </div>
    </>
  )
}
