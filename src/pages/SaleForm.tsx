import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams, Link } from 'react-router-dom'
import { useLiveQuery } from 'dexie-react-hooks'
import { ArrowRight, Plus, Save, Trash2, UserPlus } from 'lucide-react'
import { db } from '../db/db'
import type { Due, Payment, PaymentMethod, Sale, SaleItem, SalePaymentType } from '../db/types'
import { createSale, saveCustomer, saveProduct, updateSale } from '../db/queries'
import { useAppSettings } from '../context/SettingsContext'
import { commissionAmount, resolveCommissionRate, rowTotal, sumRowTotals } from '../lib/calc'
import { addJalaliMonths } from '../lib/dues'
import { combineJalaliDateTime, formatJalali, splitDateTime } from '../lib/jalali'
import { takeSalePrefill } from '../lib/prefill'
import { normalizePersonName } from '../lib/ai/matching'
import { formatMoney, formatPercent, parseNumber } from '../lib/format'
import { PAYMENT_METHODS } from '../lib/constants'
import {
  Button,
  Card,
  Field,
  Input,
  LoadingBlock,
  Modal,
  NumericInput,
  PageHeader,
  Select,
  Textarea,
} from '../components/ui'

interface ItemRow {
  key: string
  productId: number | null
  name: string
  quantity: number
  unitPrice: number
  rowDiscount: number
}

const newKey = () => Math.random().toString(36).slice(2)

const emptyRow = (): ItemRow => ({
  key: newKey(),
  productId: null,
  name: '',
  quantity: 1,
  unitPrice: 0,
  rowDiscount: 0,
})

export default function SaleForm() {
  const settings = useAppSettings()
  const navigate = useNavigate()
  const params = useParams()
  const saleId = params.id ? Number(params.id) : null

  const customers = useLiveQuery(() => db.customers.filter((c) => !c.deletedAt).toArray(), [])
  const products = useLiveQuery(() => db.products.filter((p) => !p.deletedAt).toArray(), [])
  const sellers = useLiveQuery(() => db.sellers.toArray(), [])
  const existing = useLiveQuery(
    () =>
      saleId
        ? db.sales.get(saleId).then((sale) => sale ?? null)
        : Promise.resolve(null),
    [saleId],
  ) as Sale | null | undefined
  const existingItems = useLiveQuery(
    () =>
      saleId
        ? db.saleItems.where('saleId').equals(saleId).toArray()
        : Promise.resolve([] as SaleItem[]),
    [saleId],
  ) as SaleItem[] | undefined
  const existingDues = useLiveQuery(
    () =>
      saleId
        ? db.dues
            .where('saleId')
            .equals(saleId)
            .filter((due) => !due.deletedAt)
            .toArray()
        : Promise.resolve([] as Due[]),
    [saleId],
  ) as Due[] | undefined
  const salePayments = useLiveQuery(
    () =>
      saleId
        ? db.payments
            .filter((payment) => !payment.deletedAt && payment.saleId === saleId)
            .toArray()
        : Promise.resolve([] as Payment[]),
    [saleId],
  ) as Payment[] | undefined

  const [ready, setReady] = useState(false)
  const [notFound, setNotFound] = useState(false)
  const [customerId, setCustomerId] = useState<number | ''>('')
  const [sellerId, setSellerId] = useState<number | ''>('')
  const [dateText, setDateText] = useState('')
  const [timeText, setTimeText] = useState('')
  const [items, setItems] = useState<ItemRow[]>([emptyRow()])
  const [discount, setDiscount] = useState(0)
  const [paymentType, setPaymentType] = useState<SalePaymentType>('cash')
  const [note, setNote] = useState('')
  const [initialPayment, setInitialPayment] = useState(0)
  const [initialMethod, setInitialMethod] = useState<PaymentMethod>('cash')
  const [initialPos, setInitialPos] = useState('')
  const [installmentCount, setInstallmentCount] = useState(0)
  const [firstDueText, setFirstDueText] = useState('')
  const [missingCustomer, setMissingCustomer] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const [customerModalOpen, setCustomerModalOpen] = useState(false)
  const [customerForm, setCustomerForm] = useState({ name: '', phone: '' })
  const [productModalOpen, setProductModalOpen] = useState(false)
  const [productForm, setProductForm] = useState({
    name: '',
    brand: '',
    model: '',
    defaultPrice: 0,
  })

  useEffect(() => {
    if (ready) return
    if (!sellers || !customers) return
    if (saleId && existing === undefined) return
    if (saleId && existingDues === undefined) return
    if (saleId && existing === null) {
      setNotFound(true)
      return
    }
    if (saleId && existing && existingItems && existingDues) {
      setCustomerId(existing.customerId)
      setSellerId(existing.sellerId)
      const dt = splitDateTime(existing.saleDate)
      setDateText(dt.date)
      setTimeText(dt.time)
      setDiscount(existing.discount)
      setPaymentType(existing.paymentType)
      setNote(existing.note)
      setFirstDueText(splitDateTime(addJalaliMonths(existing.saleDate, 1)).date)
      const sortedDues = [...existingDues].sort((a, b) => a.dueDate - b.dueDate)
      if (sortedDues.length) {
        setInstallmentCount(sortedDues.length)
        setFirstDueText(splitDateTime(sortedDues[0].dueDate).date)
      }
      setItems(
        existingItems.length
          ? existingItems.map((item) => ({
              key: newKey(),
              productId: item.productId ?? null,
              name: item.productNameSnapshot,
              quantity: item.quantity,
              unitPrice: item.unitPrice,
              rowDiscount: item.rowDiscount,
            }))
          : [emptyRow()],
      )
      setReady(true)
      return
    }
    if (!saleId) {
      const now = splitDateTime(Date.now())
      setDateText(now.date)
      setTimeText(now.time)
      setSellerId(sellers.find((seller) => seller.isSelf)?.id ?? sellers[0]?.id ?? '')
      setInitialPos(settings.posList[0] ?? '')
      setFirstDueText(splitDateTime(addJalaliMonths(Date.now(), 1)).date)
      if (customers.length === 1) setCustomerId(customers[0].id ?? '')
      setReady(true)
    }
  }, [ready, sellers, customers, saleId, existing, existingItems, existingDues, settings.posList])

  // پیش‌نویس ثبت سریع/دستیار: فقط فرم را پر می‌کند، ثبت نهایی با دکمه کاربر است
  useEffect(() => {
    if (!ready || saleId || !customers || !sellers) return
    const prefill = takeSalePrefill()
    if (!prefill) return
    if (prefill.dateText) setDateText(prefill.dateText)
    if (prefill.timeText) setTimeText(prefill.timeText)
    if (prefill.sellerSelf) {
      const self = sellers.find((seller) => seller.isSelf)
      if (self?.id) setSellerId(self.id)
    }
    if (prefill.customerName) {
      const match = customers.find(
        (customer) =>
          normalizePersonName(customer.name) === normalizePersonName(prefill.customerName ?? ''),
      )
      if (match?.id) {
        setCustomerId(match.id)
      } else {
        setMissingCustomer(prefill.customerName)
        setCustomerForm({ name: prefill.customerName, phone: '' })
      }
    }
    if (prefill.itemName) {
      setItems([
        {
          ...emptyRow(),
          name: [prefill.itemName, prefill.model].filter(Boolean).join(' — '),
          unitPrice: prefill.amount ?? 0,
        },
      ])
    } else if (prefill.amount) {
      setItems([{ ...emptyRow(), unitPrice: prefill.amount }])
    }
    if (prefill.note) setNote(prefill.note)
  }, [ready, saleId, customers, sellers])

  const subtotal = useMemo(() => sumRowTotals(items), [items])
  const total = subtotal - Math.max(0, discount || 0)
  const selectedSeller = sellers?.find((seller) => seller.id === sellerId)
  const commissionRate = selectedSeller
    ? resolveCommissionRate({
        mode: settings.commissionMode,
        isSelf: selectedSeller.isSelf,
        normalRate: settings.commissionNormal,
        selfRate: settings.commissionSelf,
      })
    : 0
  const commission = commissionAmount(total, commissionRate)
  const paymentOptions = settings.paymentMethods?.length
    ? PAYMENT_METHODS.filter((method) => settings.paymentMethods.includes(method.value))
    : PAYMENT_METHODS
  const paidOnSale = (salePayments ?? []).reduce((sum, payment) => sum + payment.amount, 0)
  const remainingForPlan = Math.max(0, total - (saleId ? paidOnSale : initialPayment))
  const installmentPreview =
    installmentCount > 0 ? Math.ceil(remainingForPlan / installmentCount) : 0

  const updateItem = (key: string, patch: Partial<ItemRow>) => {
    setItems((rows) => rows.map((row) => (row.key === key ? { ...row, ...patch } : row)))
  }

  const pickProduct = (key: string, rawValue: string) => {
    if (!rawValue) {
      updateItem(key, { productId: null })
      return
    }
    const product = products?.find((p) => p.id === Number(rawValue))
    if (!product) return
    updateItem(key, {
      productId: product.id ?? null,
      name: product.name,
      unitPrice: product.defaultPrice,
    })
  }

  const submit = async () => {
    setError('')
    if (!customerId) {
      setError('مشتری را انتخاب کنید. اگر مشتری جدید است، از دکمه «مشتری جدید» استفاده کنید.')
      return
    }
    if (!sellerId) {
      setError('فروشنده را انتخاب کنید')
      return
    }
    const saleDateMs = combineJalaliDateTime(dateText, timeText)
    if (saleDateMs === null) {
      setError('تاریخ فروش معتبر نیست. نمونه درست: ۱۴۰۳/۰۵/۱۲')
      return
    }
    const validItems = items.filter((item) => item.name.trim() && item.quantity > 0)
    if (!validItems.length) {
      setError('حداقل یک قلم کالا با نام و تعداد معتبر لازم است')
      return
    }
    if (discount > subtotal) {
      setError('تخفیف کل نمی‌تواند از جمع ردیف‌ها بیشتر باشد')
      return
    }
    if (!saleId && initialPayment > total) {
      setError('پرداخت اولیه نمی‌تواند از مبلغ فاکتور بیشتر باشد')
      return
    }
    const firstDueMs = combineJalaliDateTime(firstDueText, '12:00')
    if (paymentType === 'installment') {
      if (installmentCount < 1) {
        setError('برای فروش اقساطی، تعداد اقساط را وارد کنید')
        return
      }
      if (firstDueMs === null) {
        setError('تاریخ اولین قسط معتبر نیست. نمونه درست: ۱۴۰۳/۰۶/۱۲')
        return
      }
    }

    setBusy(true)
    try {
      const payload = {
        customerId: Number(customerId),
        sellerId: Number(sellerId),
        saleDate: saleDateMs,
        items: validItems.map((item) => ({
          productId: item.productId,
          productNameSnapshot: item.name.trim(),
          quantity: item.quantity,
          unitPrice: item.unitPrice,
          rowDiscount: item.rowDiscount,
        })),
        discount: Math.max(0, discount || 0),
        paymentType,
        note,
        initialPayment:
          !saleId && initialPayment > 0
            ? {
                amount: initialPayment,
                method: initialMethod,
                posName: initialMethod === 'pos' ? initialPos : '',
              }
            : undefined,
        installmentPlan:
          paymentType === 'installment' && installmentCount > 0 && firstDueMs !== null
            ? { count: installmentCount, firstDueDate: firstDueMs }
            : null,
      }
      if (saleId) {
        await updateSale(saleId, payload)
        navigate(`/sales/${saleId}`, { replace: true })
      } else {
        const sale = await createSale(payload)
        navigate(`/sales/${sale.id}`, { replace: true })
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'ثبت فروش انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  const addCustomer = async () => {
    if (!customerForm.name.trim()) return
    const id = await saveCustomer({
      name: customerForm.name,
      phone: customerForm.phone,
      address: '',
      note: '',
    })
    setCustomerId(id)
    setCustomerModalOpen(false)
    setMissingCustomer('')
    setCustomerForm({ name: '', phone: '' })
  }

  const addProductQuick = async () => {
    if (!productForm.name.trim()) return
    const id = await saveProduct({
      name: productForm.name,
      brand: productForm.brand,
      model: productForm.model,
      category: '',
      defaultPrice: productForm.defaultPrice,
      note: '',
    })
    const product = await db.products.get(id)
    setItems((rows) => [
      ...rows.filter((row) => row.name.trim() || row.unitPrice > 0 || row.productId),
      {
        key: newKey(),
        productId: id,
        name: product?.name ?? productForm.name,
        quantity: 1,
        unitPrice: product?.defaultPrice ?? productForm.defaultPrice,
        rowDiscount: 0,
      },
    ])
    setProductModalOpen(false)
    setProductForm({ name: '', brand: '', model: '', defaultPrice: 0 })
  }

  if (notFound) {
    return (
      <Card className="p-8 text-center">
        <p className="font-medium text-slate-700">این فاکتور پیدا نشد یا حذف شده است.</p>
        <Link to="/sales" className="mt-3 inline-block text-sm text-brand-700 hover:underline">
          بازگشت به فروش‌ها
        </Link>
      </Card>
    )
  }

  if (!ready || !customers || !sellers) {
    return (
      <>
        <PageHeader title={saleId ? 'ویرایش فاکتور' : 'ثبت فروش جدید'} />
        <LoadingBlock />
      </>
    )
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        void submit()
      }}
    >
      <PageHeader
        title={saleId ? 'ویرایش فاکتور' : 'ثبت فروش جدید'}
        description={
          existing?.invoiceNo
            ? `شماره فاکتور: ${existing.invoiceNo} — تاریخ: ${formatJalali(existing.saleDate, 'long')}`
            : 'چند قلم کالا، تخفیف و کمیسیون به‌صورت خودکار محاسبه می‌شود.'
        }
        actions={
          <Link
            to={saleId ? `/sales/${saleId}` : '/sales'}
            className="inline-flex h-11 items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 text-sm text-slate-700 hover:bg-slate-50"
          >
            <ArrowRight size={16} />
            بازگشت
          </Link>
        }
      />

      <datalist id="sale-customer-names">
        {customers.map((customer) => (
          <option key={customer.id} value={customer.name} />
        ))}
      </datalist>
      <datalist id="sale-product-names">
        {products?.map((product) => (
          <option key={product.id} value={product.name}>
            {product.model}
          </option>
        ))}
      </datalist>
      <datalist id="sale-product-models">
        {products
          ?.filter((product) => product.model)
          .map((product) => (
            <option key={product.id} value={product.model}>
              {product.name}
            </option>
          ))}
      </datalist>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Card className="p-4">
            <h2 className="mb-3 text-sm font-bold text-slate-800">مشخصات فاکتور</h2>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <div className="mb-1.5 flex items-center justify-between">
                  <span className="text-sm font-medium text-slate-600">مشتری *</span>
                  <button
                    type="button"
                    onClick={() => setCustomerModalOpen(true)}
                    className="inline-flex items-center gap-1 text-xs font-medium text-brand-700 hover:underline"
                  >
                    <UserPlus size={13} />
                    مشتری جدید
                  </button>
                </div>
                <Select
                  value={customerId}
                  onChange={(event) =>
                    setCustomerId(event.target.value ? Number(event.target.value) : '')
                  }
                  required
                >
                  <option value="">انتخاب مشتری…</option>
                  {customers.map((customer) => (
                    <option key={customer.id} value={customer.id}>
                      {customer.name}
                      {customer.phone ? ` — ${customer.phone}` : ''}
                    </option>
                  ))}
                </Select>
                {customers.length === 0 && (
                  <p className="mt-1 text-xs text-amber-600">
                    هنوز مشتری ندارید؛ با «مشتری جدید» اضافه کنید.
                  </p>
                )}
                {missingCustomer && !customerId && (
                  <div className="mt-2 flex items-center justify-between gap-2 rounded-lg bg-amber-50 px-2.5 py-2 text-[11px] text-amber-800">
                    <span>مشتری «{missingCustomer}» در فهرست نبود.</span>
                    <button
                      type="button"
                      onClick={() => setCustomerModalOpen(true)}
                      className="shrink-0 font-medium underline"
                    >
                      افزودن مشتری
                    </button>
                  </div>
                )}
              </div>

              <Field label="فروشنده *">
                <Select
                  value={sellerId}
                  onChange={(event) =>
                    setSellerId(event.target.value ? Number(event.target.value) : '')
                  }
                  required
                >
                  <option value="">انتخاب فروشنده…</option>
                  {sellers.map((seller) => (
                    <option
                      key={seller.id}
                      value={seller.id}
                      disabled={!seller.active && seller.id !== sellerId}
                    >
                      {seller.name}
                      {seller.isSelf ? ' (خودم)' : ''}
                      {!seller.active ? ' — غیرفعال' : ''}
                    </option>
                  ))}
                </Select>
              </Field>

              <Field label="تاریخ فروش *">
                <Input
                  dir="ltr"
                  inputMode="numeric"
                  className="text-center tnum"
                  value={dateText}
                  onChange={(event) => setDateText(event.target.value)}
                  placeholder="1403/05/12"
                />
              </Field>

              <Field label="ساعت">
                <Input
                  type="time"
                  dir="ltr"
                  className="text-center tnum"
                  value={timeText}
                  onChange={(event) => setTimeText(event.target.value)}
                />
              </Field>

              <Field label="نوع فروش">
                <div className="grid grid-cols-2 gap-2">
                  {(
                    [
                      { value: 'cash', label: 'نقدی' },
                      { value: 'installment', label: 'اقساطی / نسیه' },
                    ] as { value: SalePaymentType; label: string }[]
                  ).map((option) => (
                    <button
                      key={option.value}
                      type="button"
                      onClick={() => setPaymentType(option.value)}
                      className={`h-11 rounded-xl border text-sm font-medium transition-colors ${
                        paymentType === option.value
                          ? 'border-brand-600 bg-brand-50 text-brand-800'
                          : 'border-slate-300 bg-white text-slate-600 hover:bg-slate-50'
                      }`}
                    >
                      {option.label}
                    </button>
                  ))}
                </div>
              </Field>

              <Field label="توضیحات فاکتور">
                <Input
                  value={note}
                  onChange={(event) => setNote(event.target.value)}
                  placeholder="اختیاری"
                />
              </Field>
            </div>
          </Card>

          <Card className="p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-bold text-slate-800">اقلام فاکتور</h2>
              <button
                type="button"
                onClick={() => setProductModalOpen(true)}
                className="inline-flex items-center gap-1 text-xs font-medium text-brand-700 hover:underline"
              >
                <Plus size={13} />
                ثبت سریع کالای جدید
              </button>
            </div>

            <div className="grid gap-3 md:grid-cols-2">
              {items.map((item, index) => (
                <div key={item.key} className="rounded-xl border border-slate-200 bg-slate-50/50 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium text-slate-400">ردیف {index + 1}</span>
                    <button
                      type="button"
                      onClick={() => setItems((rows) => rows.filter((row) => row.key !== item.key))}
                      className="grid h-7 w-7 place-items-center rounded-lg text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                      aria-label="حذف ردیف"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>

                  <div className="mt-1.5">
                    <Select
                      value={item.productId ?? ''}
                      onChange={(event) => pickProduct(item.key, event.target.value)}
                      className="bg-white"
                    >
                      <option value="">انتخاب از کالاها (اختیاری)</option>
                      {products?.map((product) => (
                        <option key={product.id} value={product.id}>
                          {product.name}
                          {product.model ? ` — ${product.model}` : ''}
                        </option>
                      ))}
                    </Select>
                  </div>

                  <div className="mt-2">
                    <Input
                      value={item.name}
                      list="sale-product-names"
                      onChange={(event) => updateItem(item.key, { name: event.target.value })}
                      placeholder="نام کالا *"
                      className="bg-white"
                    />
                  </div>

                  <div className="mt-2 grid grid-cols-3 gap-2">
                    <Field label="تعداد">
                      <NumericInput
                        value={item.quantity}
                        onValueChange={(quantity) => updateItem(item.key, { quantity })}
                        className="bg-white text-center"
                      />
                    </Field>
                    <Field label="قیمت واحد">
                      <NumericInput
                        value={item.unitPrice}
                        onValueChange={(unitPrice) => updateItem(item.key, { unitPrice })}
                        className="bg-white text-center"
                        words
                        currency={settings.currency}
                      />
                    </Field>
                    <Field label="تخفیف ردیف">
                      <NumericInput
                        value={item.rowDiscount}
                        onValueChange={(rowDiscount) => updateItem(item.key, { rowDiscount })}
                        className="bg-white text-center"
                      />
                    </Field>
                  </div>

                  <div className="mt-2 flex items-center justify-between border-t border-slate-200 pt-2 text-xs">
                    <span className="text-slate-500">جمع ردیف</span>
                    <span className="font-bold text-slate-800">
                      {formatMoney(
                        rowTotal(item.quantity, item.unitPrice, item.rowDiscount),
                        settings.currency,
                      )}
                    </span>
                  </div>
                </div>
              ))}
            </div>

            <Button
              variant="secondary"
              className="mt-3 w-full border-dashed"
              onClick={() => setItems((rows) => [...rows, emptyRow()])}
            >
              <Plus size={16} />
              افزودن ردیف
            </Button>
          </Card>

          {!saleId && (
            <Card className="p-4">
              <h2 className="mb-3 text-sm font-bold text-slate-800">پرداخت اولیه (اختیاری)</h2>
              <div className="grid gap-3 sm:grid-cols-3">
                <Field label="مبلغ پرداخت اولیه">
                  <NumericInput
                    value={initialPayment}
                    onValueChange={setInitialPayment}
                    placeholder="۰"
                    words
                    currency={settings.currency}
                  />
                </Field>
                <Field label="روش پرداخت">
                  <Select
                    value={initialMethod}
                    onChange={(event) => setInitialMethod(event.target.value as PaymentMethod)}
                  >
                    {paymentOptions.map((method) => (
                      <option key={method.value} value={method.value}>
                        {method.label}
                      </option>
                    ))}
                  </Select>
                </Field>
                {initialMethod === 'pos' && (
                  <Field label="پوز">
                    <Select
                      value={initialPos}
                      onChange={(event) => setInitialPos(event.target.value)}
                    >
                      {settings.posList.map((pos) => (
                        <option key={pos} value={pos}>
                          {pos}
                        </option>
                      ))}
                    </Select>
                  </Field>
                )}
              </div>
              <p className="mt-2 text-xs text-slate-400">
                این مبلغ به‌عنوان اولین پرداخت به همین فاکتور متصل می‌شود.
              </p>
            </Card>
          )}

          {paymentType === 'installment' && (
            <Card className="p-4">
              <h2 className="mb-1 text-sm font-bold text-slate-800">برنامه اقساط</h2>
              <p className="mb-3 text-[11px] leading-5 text-slate-400">
                اقساط از مانده پس از پرداخت اولیه ساخته می‌شوند و در سررسیدهای داشبورد دیده می‌شوند.
              </p>
              <div className="grid gap-3 sm:grid-cols-3">
                <Field label="تعداد اقساط *">
                  <NumericInput
                    value={installmentCount}
                    onValueChange={(value) => setInstallmentCount(Math.max(0, Math.floor(value)))}
                    placeholder="مثلاً ۶"
                  />
                </Field>
                <Field label="تاریخ اولین قسط *">
                  <Input
                    dir="ltr"
                    className="text-center tnum"
                    value={firstDueText}
                    onChange={(event) => setFirstDueText(event.target.value)}
                    placeholder="1403/06/12"
                  />
                </Field>
                <div className="rounded-xl bg-slate-50 p-2.5 text-center">
                  <p className="text-[11px] text-slate-400">هر قسط (تقریبی)</p>
                  <p className="mt-1 text-sm font-bold text-slate-800">
                    {formatMoney(installmentPreview, settings.currency)}
                  </p>
                </div>
              </div>
              <p className="mt-2 text-[11px] text-slate-400">
                مانده قابل تقسیم: {formatMoney(remainingForPlan, settings.currency)} — مبلغ هر قسط در
                نمایش گرد می‌شود و جمع اقساط با مانده یکسان است.
              </p>
            </Card>
          )}
        </div>

        <div className="space-y-3 lg:sticky lg:top-6 lg:h-fit">
          <Card className="p-4">
            <h2 className="mb-3 text-sm font-bold text-slate-800">جمع‌بندی</h2>
            <dl className="space-y-2.5 text-sm">
              <div className="flex items-center justify-between">
                <dt className="text-slate-500">جمع ردیف‌ها</dt>
                <dd className="font-medium text-slate-800">{formatMoney(subtotal, settings.currency)}</dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-slate-500">تخفیف کل</dt>
                <dd className="w-32">
                  <NumericInput
                    value={discount}
                    onValueChange={setDiscount}
                    className="h-9 py-1 text-center"
                    placeholder="۰"
                  />
                </dd>
              </div>
              <div className="flex items-center justify-between border-t border-slate-100 pt-2.5">
                <dt className="font-medium text-slate-700">مبلغ نهایی فروش</dt>
                <dd className="text-base font-bold text-brand-800">
                  {formatMoney(total, settings.currency)}
                </dd>
              </div>
              <div className="rounded-xl bg-emerald-50 p-3">
                <div className="flex items-center justify-between text-xs text-emerald-800">
                  <span>درصد کمیسیون ({selectedSeller?.isSelf ? 'فروش خودم' : 'فروش عادی'})</span>
                  <span className="font-bold">{formatPercent(commissionRate)}</span>
                </div>
                <div className="mt-1.5 flex items-center justify-between">
                  <span className="text-xs text-emerald-700">مبلغ کمیسیون</span>
                  <span className="text-sm font-bold text-emerald-800">
                    {formatMoney(commission, settings.currency)}
                  </span>
                </div>
                <p className="mt-2 text-[11px] leading-5 text-emerald-700/80">
                  {settings.commissionMode === 'sum'
                    ? 'حالت تنظیمات: ۱٪ + ۳٪ (جمع)'
                    : 'حالت تنظیمات: جایگزین'}
                  {initialPayment > 0 && !saleId
                    ? ` — مانده پس از پرداخت اولیه: ${formatMoney(
                        total - initialPayment,
                        settings.currency,
                      )}`
                    : ''}
                </p>
              </div>
            </dl>

            {error && (
              <p className="mt-3 rounded-lg bg-rose-50 p-2.5 text-xs leading-6 text-rose-700">{error}</p>
            )}

            <Button type="submit" className="mt-3 w-full" size="lg" disabled={busy}>
              <Save size={18} />
              {busy ? 'در حال ذخیره…' : saleId ? 'ذخیره تغییرات' : 'ثبت فاکتور'}
            </Button>
          </Card>
        </div>
      </div>

      <Modal
        open={customerModalOpen}
        onClose={() => setCustomerModalOpen(false)}
        title="مشتری جدید"
        footer={
          <>
            <Button variant="secondary" onClick={() => setCustomerModalOpen(false)}>
              انصراف
            </Button>
            <Button onClick={() => void addCustomer()} disabled={!customerForm.name.trim()}>
              افزودن و انتخاب
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="نام مشتری *">
            <Input
              value={customerForm.name}
              list="sale-customer-names"
              onChange={(event) => setCustomerForm({ ...customerForm, name: event.target.value })}
              autoFocus
            />
          </Field>
          <Field label="شماره موبایل">
            <Input
              value={customerForm.phone}
              onChange={(event) => setCustomerForm({ ...customerForm, phone: event.target.value })}
              dir="ltr"
              className="text-left tnum"
              inputMode="tel"
            />
          </Field>
        </div>
      </Modal>

      <Modal
        open={productModalOpen}
        onClose={() => setProductModalOpen(false)}
        title="ثبت سریع کالای جدید"
        footer={
          <>
            <Button variant="secondary" onClick={() => setProductModalOpen(false)}>
              انصراف
            </Button>
            <Button onClick={() => void addProductQuick()} disabled={!productForm.name.trim()}>
              افزودن به فاکتور
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="نام کالا *">
            <Input
              value={productForm.name}
              list="sale-product-names"
              onChange={(event) => setProductForm({ ...productForm, name: event.target.value })}
              autoFocus
            />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="برند">
              <Input
                value={productForm.brand}
                onChange={(event) => setProductForm({ ...productForm, brand: event.target.value })}
              />
            </Field>
            <Field label="مدل">
              <Input
                value={productForm.model}
                list="sale-product-models"
                onChange={(event) => setProductForm({ ...productForm, model: event.target.value })}
                dir="ltr"
                className="text-left"
              />
            </Field>
          </div>
          <Field label="قیمت پیش‌فرض">
            <NumericInput
              value={productForm.defaultPrice}
              onValueChange={(defaultPrice) => setProductForm({ ...productForm, defaultPrice })}
              placeholder="۰"
            />
          </Field>
        </div>
      </Modal>

      <p className="mt-4 text-center text-[11px] text-slate-400">
        {parseNumber(String(total)) >= 0
          ? 'مبالغ بدون گرد کردن ذخیره می‌شوند و فقط در نمایش گرد می‌شوند.'
          : ''}
      </p>
    </form>
  )
}
