import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useLiveQuery } from 'dexie-react-hooks'
import {
  CreditCard,
  Database,
  Download,
  FolderOpen,
  KeyRound,
  Palette,
  Plus,
  Save,
  ShieldCheck,
  Sparkles,
  Store,
  Trash2,
  Upload,
  Users,
} from 'lucide-react'
import { db } from '../db/db'
import type { PaymentMethod } from '../db/types'
import type { Currency } from '../lib/format'
import { formatJalali } from '../lib/jalali'
import { formatPercent, toFaDigits } from '../lib/format'
import { hashPin, normalizePin } from '../lib/pin'
import { createBackupJson, readFileAsText, restoreBackupJson } from '../lib/backup'
import {
  getSavedDirectoryName,
  isAutoBackupSupported,
  pickBackupDirectory,
  runAutoBackup,
} from '../lib/autoBackup'
import { listAiProfiles } from '../lib/ai/profiles'
import { downloadJson, exportExcel } from '../lib/export'
import { addSeller, saveSettings, toggleSellerActive } from '../db/queries'
import { useAppSettings } from '../context/SettingsContext'
import { PAYMENT_METHODS } from '../lib/constants'
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  Field,
  Input,
  Modal,
  NumericInput,
  PageHeader,
  Select,
} from '../components/ui'

function Section({
  icon: Icon,
  title,
  description,
  children,
}: {
  icon: typeof Store
  title: string
  description?: string
  children: React.ReactNode
}) {
  return (
    <Card className="p-4 lg:p-5">
      <div className="mb-4 flex items-start gap-3">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-brand-50 text-brand-700">
          <Icon size={18} />
        </span>
        <div>
          <h2 className="text-sm font-bold text-slate-800">{title}</h2>
          {description && <p className="mt-0.5 text-xs text-slate-400">{description}</p>}
        </div>
      </div>
      {children}
    </Card>
  )
}

export default function Settings() {
  const settings = useAppSettings()
  const sellers = useLiveQuery(() => db.sellers.toArray(), [])
  const auditCount = useLiveQuery(() => db.auditLogs.count(), [])
  const aiProfiles = useLiveQuery(() => listAiProfiles(), [])
  const [backupDirName, setBackupDirName] = useState('')

  const [store, setStore] = useState({
    storeName: settings.storeName,
    storePhone: settings.storePhone,
    storeAddress: settings.storeAddress,
    currency: settings.currency,
  })
  const [commission, setCommission] = useState({
    commissionNormal: settings.commissionNormal,
    commissionSelf: settings.commissionSelf,
    commissionMode: settings.commissionMode,
  })
  const [newPos, setNewPos] = useState('')
  const [newSeller, setNewSeller] = useState('')
  const [newSellerIsSelf, setNewSellerIsSelf] = useState(false)

  const [pin, setPin] = useState('')
  const [pinConfirm, setPinConfirm] = useState('')
  const [removePinOpen, setRemovePinOpen] = useState(false)

  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [restoreFile, setRestoreFile] = useState<{ name: string; text: string } | null>(null)
  const [restoreCounts, setRestoreCounts] = useState<Record<string, number> | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const setSuccess = (text: string) => {
    setNotice(text)
    setError('')
    window.setTimeout(() => setNotice(''), 4000)
  }

  useEffect(() => {
    void getSavedDirectoryName().then(setBackupDirName)
  }, [])

  const activeAi = aiProfiles?.find((profile) => profile.active)

  const togglePaymentMethod = async (method: PaymentMethod) => {
    const current = settings.paymentMethods ?? []
    const next = current.includes(method)
      ? current.filter((item) => item !== method)
      : [...current, method]
    if (!next.length) {
      setError('حداقل یک روش پرداخت باید فعال بماند')
      return
    }
    setBusy(true)
    try {
      await saveSettings({
        paymentMethods: PAYMENT_METHODS.map((item) => item.value).filter((value) =>
          next.includes(value),
        ),
      })
      setSuccess('روش‌های پرداخت ذخیره شد.')
    } finally {
      setBusy(false)
    }
  }

  const pickFolder = async () => {
    setBusy(true)
    setError('')
    try {
      const name = await pickBackupDirectory()
      setBackupDirName(name ?? '')
      await saveSettings({ autoBackup: true })
      setSuccess('پوشه پشتیبان انتخاب شد؛ پشتیبان خودکار روزانه فعال است.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'انتخاب پوشه انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  const backupNow = async () => {
    setBusy(true)
    try {
      const result = await runAutoBackup(true)
      if (result.ran) setSuccess(result.message)
      else setError(result.message)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'پشتیبان‌گیری انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  const saveStore = async () => {
    if (!store.storeName.trim()) {
      setError('نام فروشگاه را وارد کنید')
      return
    }
    setBusy(true)
    try {
      await saveSettings({
        storeName: store.storeName.trim(),
        storePhone: store.storePhone.trim(),
        storeAddress: store.storeAddress.trim(),
        currency: store.currency,
      })
      setSuccess('اطلاعات فروشگاه ذخیره شد.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'ذخیره تنظیمات انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  const saveCommission = async () => {
    if (commission.commissionNormal < 0 || commission.commissionSelf < 0) {
      setError('درصد کمیسیون نمی‌تواند منفی باشد')
      return
    }
    setBusy(true)
    try {
      await saveSettings(commission)
      setSuccess('تنظیمات کمیسیون ذخیره شد. روی فاکتورهای جدید اعمال می‌شود.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'ذخیره تنظیمات انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  const addPos = async () => {
    const name = newPos.trim()
    if (!name) return
    if (settings.posList.includes(name)) {
      setError('این پوز قبلاً ثبت شده است')
      return
    }
    setBusy(true)
    try {
      await saveSettings({ posList: [...settings.posList, name] })
      setNewPos('')
      setSuccess(`پوز «${name}» اضافه شد.`)
    } finally {
      setBusy(false)
    }
  }

  const removePos = async (name: string) => {
    if (settings.posList.length <= 1) {
      setError('حداقل یک پوز باید باقی بماند')
      return
    }
    setBusy(true)
    try {
      await saveSettings({ posList: settings.posList.filter((pos) => pos !== name) })
    } finally {
      setBusy(false)
    }
  }

  const addSellerHandler = async () => {
    if (!newSeller.trim()) return
    setBusy(true)
    try {
      await addSeller(newSeller, newSellerIsSelf)
      setNewSeller('')
      setNewSellerIsSelf(false)
      setSuccess('فروشنده اضافه شد.')
    } finally {
      setBusy(false)
    }
  }

  const savePin = async () => {
    const normalized = normalizePin(pin)
    if (normalized.length < 4 || normalized.length > 8) {
      setError('PIN باید بین ۴ تا ۸ رقم باشد')
      return
    }
    if (normalized !== normalizePin(pinConfirm)) {
      setError('تکرار PIN مطابقت ندارد')
      return
    }
    setBusy(true)
    try {
      const pinHash = await hashPin(normalized)
      await saveSettings({ pinHash })
      setPin('')
      setPinConfirm('')
      setSuccess('رمز ورود تنظیم شد. از این پس هنگام باز کردن برنامه پرسیده می‌شود.')
    } finally {
      setBusy(false)
    }
  }

  const removePin = async () => {
    setBusy(true)
    try {
      await saveSettings({ pinHash: '' })
      setRemovePinOpen(false)
      setSuccess('رمز ورود حذف شد.')
    } finally {
      setBusy(false)
    }
  }

  const backup = async () => {
    setBusy(true)
    try {
      const json = await createBackupJson()
      const stamp = formatJalali(Date.now()).replace(/\//g, '-')
      downloadJson(`hesabdar-backup-${stamp}.json`, json)
      setSuccess('فایل پشتیبان ساخته شد.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'تهیه پشتیبان انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  const pickRestoreFile = async (file: File | undefined) => {
    if (!file) return
    try {
      const text = await readFileAsText(file)
      setRestoreFile({ name: file.name, text })
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'خواندن فایل انجام نشد')
    } finally {
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  const doRestore = async () => {
    if (!restoreFile) return
    setBusy(true)
    try {
      const result = await restoreBackupJson(restoreFile.text)
      setRestoreFile(null)
      setRestoreCounts(result.counts)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'بازیابی انجام نشد')
      setRestoreFile(null)
    } finally {
      setBusy(false)
    }
  }

  const exportEverything = async () => {
    setBusy(true)
    try {
      const [customers, products, salesData, saleItems, payments, sellersData] = await Promise.all([
        db.customers.toArray(),
        db.products.toArray(),
        db.sales.toArray(),
        db.saleItems.toArray(),
        db.payments.toArray(),
        db.sellers.toArray(),
      ])
      exportExcel('اطلاعات-کامل-حسابدار', [
        {
          name: 'مشتریان',
          rows: customers.map((customer) => ({
            شناسه: customer.id ?? 0,
            نام: customer.name,
            موبایل: customer.phone,
            آدرس: customer.address,
            توضیحات: customer.note,
            'تاریخ ایجاد': formatJalali(customer.createdAt, 'long'),
            'حذف‌شده': customer.deletedAt ? 'بله' : 'خیر',
          })),
        },
        {
          name: 'کالاها',
          rows: products.map((product) => ({
            شناسه: product.id ?? 0,
            نام: product.name,
            برند: product.brand,
            مدل: product.model,
            دسته: product.category,
            'قیمت پیش‌فرض': product.defaultPrice,
            'حذف‌شده': product.deletedAt ? 'بله' : 'خیر',
          })),
        },
        {
          name: 'فروش‌ها',
          rows: salesData.map((sale) => ({
            'شماره فاکتور': sale.invoiceNo,
            'تاریخ': formatJalali(sale.saleDate, 'long'),
            'مشتری': customers.find((customer) => customer.id === sale.customerId)?.name ?? '',
            'فروشنده': sellersData.find((seller) => seller.id === sale.sellerId)?.name ?? '',
            'جمع ردیف‌ها': sale.subtotal,
            'تخفیف': sale.discount,
            'مبلغ نهایی': sale.total,
            'درصد کمیسیون': sale.commissionRate,
            'کمیسیون': sale.commissionAmount,
            'نوع پرداخت': sale.paymentType === 'cash' ? 'نقدی' : 'اقساطی',
            'حذف‌شده': sale.deletedAt ? 'بله' : 'خیر',
          })),
        },
        {
          name: 'اقلام فاکتور',
          rows: saleItems.map((item) => ({
            'شماره فاکتور':
              salesData.find((sale) => sale.id === item.saleId)?.invoiceNo ?? item.saleId,
            کالا: item.productNameSnapshot,
            تعداد: item.quantity,
            'قیمت واحد': item.unitPrice,
            'تخفیف ردیف': item.rowDiscount,
            'جمع ردیف': item.rowTotal,
          })),
        },
        {
          name: 'پرداخت‌ها',
          rows: payments.map((payment) => ({
            'تاریخ': formatJalali(payment.paymentDate, 'long'),
            مشتری: customers.find((customer) => customer.id === payment.customerId)?.name ?? '',
            مبلغ: payment.amount,
            روش: PAYMENT_METHODS.find((method) => method.value === payment.method)?.label ?? '',
            پوز: payment.posName,
            'شماره پیگیری': payment.referenceNo,
            فاکتور: payment.saleId
              ? salesData.find((sale) => sale.id === payment.saleId)?.invoiceNo ?? ''
              : 'عمومی',
            'حذف‌شده': payment.deletedAt ? 'بله' : 'خیر',
          })),
        },
        {
          name: 'فروشندگان',
          rows: sellersData.map((seller) => ({
            نام: seller.name,
            'خودم': seller.isSelf ? 'بله' : 'خیر',
            'فعال': seller.active ? 'بله' : 'خیر',
          })),
        },
      ])
      setSuccess('خروجی اکسل کامل ساخته شد.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'خروجی اکسل انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        title="تنظیمات"
        description="اطلاعات فروشگاه، درصد کمیسیون، پوزها، امنیت و پشتیبان‌گیری"
      />

      {notice && (
        <div className="mb-3 rounded-xl bg-emerald-50 px-4 py-2.5 text-sm text-emerald-700">{notice}</div>
      )}
      {error && (
        <div className="mb-3 rounded-xl bg-rose-50 px-4 py-2.5 text-sm text-rose-700">{error}</div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Section icon={Store} title="اطلاعات فروشگاه" description="در سربرگ فاکتور و رسید چاپ می‌شود.">
          <div className="space-y-3">
            <Field label="نام فروشگاه">
              <Input
                value={store.storeName}
                onChange={(event) => setStore({ ...store, storeName: event.target.value })}
              />
            </Field>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="تلفن / موبایل">
                <Input
                  value={store.storePhone}
                  onChange={(event) => setStore({ ...store, storePhone: event.target.value })}
                  dir="ltr"
                  className="text-left tnum"
                />
              </Field>
              <Field label="واحد پول" hint="واحد فقط برچسب نمایش است؛ اعداد تغییر نمی‌کنند.">
                <Select
                  value={store.currency}
                  onChange={(event) => setStore({ ...store, currency: event.target.value as Currency })}
                >
                  <option value="toman">تومان</option>
                  <option value="rial">ریال</option>
                </Select>
              </Field>
            </div>
            <Field label="آدرس">
              <Input
                value={store.storeAddress}
                onChange={(event) => setStore({ ...store, storeAddress: event.target.value })}
              />
            </Field>
            <Button onClick={saveStore} disabled={busy}>
              <Save size={16} />
              ذخیره اطلاعات فروشگاه
            </Button>
          </div>
        </Section>

        <Section
          icon={Palette}
          title="تنظیمات کمیسیون"
          description="برای فاکتورهای جدید استفاده می‌شود؛ فاکتورهای قبلی تغییر نمی‌کنند."
        >
          <div className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="درصد کمیسیون فروش عادی">
                <NumericInput
                  value={commission.commissionNormal}
                  onValueChange={(commissionNormal) => setCommission({ ...commission, commissionNormal })}
                />
              </Field>
              <Field label="درصد کمیسیون فروش خودم">
                <NumericInput
                  value={commission.commissionSelf}
                  onValueChange={(commissionSelf) => setCommission({ ...commission, commissionSelf })}
                />
              </Field>
            </div>
            <div>
              <span className="field-label">حالت محاسبه کمیسیون</span>
              <div className="grid gap-2 sm:grid-cols-2">
                {(
                  [
                    {
                      value: 'replace' as const,
                      title: 'جایگزین',
                      hint: 'خودم: ۳٪ — دیگران: ۱٪',
                    },
                    {
                      value: 'sum' as const,
                      title: '۱٪ + ۳٪ (جمع)',
                      hint: 'خودم: ۴٪ — دیگران: ۱٪',
                    },
                  ]
                ).map((option) => (
                  <button
                    key={option.value}
                    type="button"
                    onClick={() => setCommission({ ...commission, commissionMode: option.value })}
                    className={`rounded-xl border p-3 text-right text-sm transition-colors ${
                      commission.commissionMode === option.value
                        ? 'border-brand-600 bg-brand-50 text-brand-800'
                        : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                    }`}
                  >
                    <span className="block font-medium">{option.title}</span>
                    <span className="mt-0.5 block text-[11px] opacity-70">{option.hint}</span>
                  </button>
                ))}
              </div>
            </div>
            <p className="rounded-lg bg-slate-50 p-2.5 text-[11px] leading-5 text-slate-500">
              کمیسیون هر فاکتور = مبلغ نهایی فروش × درصد. درصد و مبلغ در فاکتور ذخیره می‌شود تا تغییر
              تنظیمات، سابقه را تغییر ندهد.
            </p>
            <Button onClick={saveCommission} disabled={busy}>
              <Save size={16} />
              ذخیره تنظیمات کمیسیون
            </Button>
          </div>
        </Section>

        <Section
          icon={Sparkles}
          title="هوش مصنوعی (اختیاری)"
          description="خواندن عکس دفتر و رسید، دستیار و خلاصه ماهانه. برنامه بدون آن کامل کار می‌کند."
        >
          <div className="space-y-3">
            <p className="rounded-xl bg-slate-50 px-3 py-2.5 text-xs leading-6 text-slate-600">
              {activeAi ? (
                <>
                  پروفایل فعال: <strong>{activeAi.name}</strong> — مدل {activeAi.model}
                </>
              ) : (
                'هیچ پروفایل هوش مصنوعی فعالی تنظیم نشده است.'
              )}
            </p>
            <Link
              to="/settings/ai"
              className="inline-flex h-11 items-center gap-2 rounded-xl bg-brand-700 px-4 text-sm font-medium text-white hover:bg-brand-800"
            >
              <Sparkles size={16} />
              تنظیمات هوش مصنوعی
            </Link>
            <p className="rounded-lg bg-amber-50 p-2.5 text-[11px] leading-5 text-amber-800">
              عکس‌ها و متن‌ها برای پردازش به سرویس بیرونی انتخاب‌شده فرستاده می‌شوند. کلید API در فایل
              پشتیبان و خروجی‌ها قرار نمی‌گیرد.
            </p>
          </div>
        </Section>

        <Section icon={KeyRound} title="پوزهای کارت‌خوان" description="در فرم پرداخت قابل انتخاب است.">
          <div className="space-y-2">
            {settings.posList.map((pos) => (
              <div
                key={pos}
                className="flex items-center justify-between rounded-xl border border-slate-200 px-3 py-2"
              >
                <span className="text-sm text-slate-700">پوز {pos}</span>
                <button
                  type="button"
                  onClick={() => void removePos(pos)}
                  className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                  aria-label={`حذف پوز ${pos}`}
                >
                  <Trash2 size={15} />
                </button>
              </div>
            ))}
            <div className="flex gap-2 pt-1">
              <Input
                value={newPos}
                onChange={(event) => setNewPos(event.target.value)}
                placeholder="نام پوز جدید، مثلاً سامان"
                onKeyDown={(event) => {
                  if (event.key === 'Enter') {
                    event.preventDefault()
                    void addPos()
                  }
                }}
              />
              <Button variant="secondary" onClick={addPos} disabled={busy || !newPos.trim()}>
                <Plus size={16} />
                افزودن
              </Button>
            </div>
          </div>
        </Section>

        <Section
          icon={CreditCard}
          title="روش‌های پرداخت"
          description="روش‌های غیرفعال در فرم‌های فروش و پرداخت نمایش داده نمی‌شوند."
        >
          <div className="grid gap-2 sm:grid-cols-2">
            {PAYMENT_METHODS.map((method) => {
              const checked = settings.paymentMethods.includes(method.value)
              return (
                <label
                  key={method.value}
                  className={`flex cursor-pointer items-center gap-2 rounded-xl border px-3 py-2.5 text-sm ${
                    checked ? 'border-brand-200 bg-brand-50/50 text-slate-800' : 'border-slate-200 text-slate-500'
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => void togglePaymentMethod(method.value)}
                    className="h-4 w-4 rounded border-slate-300"
                  />
                  {method.label}
                </label>
              )
            })}
          </div>
        </Section>

        <Section icon={Users} title="فروشنده‌ها" description="درصد کمیسیون بر اساس «خودم» بودن تعیین می‌شود.">
          <div className="space-y-2">
            {sellers?.map((seller) => (
              <div
                key={seller.id}
                className="flex items-center justify-between gap-2 rounded-xl border border-slate-200 px-3 py-2"
              >
                <div>
                  <p className="text-sm text-slate-700">
                    {seller.name}{' '}
                    {seller.isSelf && <Badge tone="brand">خودم</Badge>}
                  </p>
                  <p className="mt-0.5 text-[11px] text-slate-400">
                    نرخ پیش‌فرض {formatPercent(seller.defaultCommissionRate)}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => void toggleSellerActive(seller.id!)}
                  className={`rounded-lg px-2.5 py-1 text-xs font-medium ${
                    seller.active
                      ? 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                      : 'bg-emerald-50 text-emerald-700 hover:bg-emerald-100'
                  }`}
                >
                  {seller.active ? 'غیرفعال کردن' : 'فعال کردن'}
                </button>
              </div>
            ))}
            <div className="flex gap-2 pt-1">
              <Input
                value={newSeller}
                onChange={(event) => setNewSeller(event.target.value)}
                placeholder="نام فروشنده جدید"
                onKeyDown={(event) => {
                  if (event.key === 'Enter') {
                    event.preventDefault()
                    void addSellerHandler()
                  }
                }}
              />
              <Button
                variant="secondary"
                onClick={() => void addSellerHandler()}
                disabled={busy || !newSeller.trim()}
              >
                <Plus size={16} />
                افزودن
              </Button>
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-500">
              <input
                type="checkbox"
                checked={newSellerIsSelf}
                onChange={(event) => setNewSellerIsSelf(event.target.checked)}
                className="h-4 w-4 rounded border-slate-300"
              />
              این فروشنده خودم هستم (کمیسیون بالاتر)
            </label>
          </div>
        </Section>

        <Section
          icon={ShieldCheck}
          title="رمز ورود (PIN)"
          description="اختیاری — برای باز کردن برنامه روی همین دستگاه"
        >
          {settings.pinHash ? (
            <div className="space-y-3">
              <div className="flex items-center justify-between rounded-xl bg-emerald-50 px-3 py-2.5">
                <span className="text-sm text-emerald-800">رمز ورود فعال است</span>
                <Button variant="danger" size="sm" onClick={() => setRemovePinOpen(true)}>
                  حذف رمز
                </Button>
              </div>
              <p className="text-xs leading-5 text-slate-400">
                برای تغییر رمز، رمز جدید را وارد و ذخیره کنید.
              </p>
              <PinFields pin={pin} pinConfirm={pinConfirm} setPin={setPin} setPinConfirm={setPinConfirm} />
              <Button onClick={savePin} disabled={busy}>
                <KeyRound size={16} />
                تغییر رمز
              </Button>
            </div>
          ) : (
            <div className="space-y-3">
              <PinFields pin={pin} pinConfirm={pinConfirm} setPin={setPin} setPinConfirm={setPinConfirm} />
              <p className="text-xs leading-5 text-slate-400">
                PIN به‌صورت هش محلی ذخیره می‌شود؛ اگر آن را فراموش کردید با پشتیبان قابل بازگردانی است
                ولی رمز قابل بازیابی نیست.
              </p>
              <Button onClick={savePin} disabled={busy}>
                <KeyRound size={16} />
                تنظیم رمز
              </Button>
            </div>
          )}
        </Section>

        <Section icon={Database} title="پشتیبان‌گیری و خروجی" description="همه داده‌ها روی همین دستگاه هستند.">
          <div className="space-y-3">
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => void backup()} disabled={busy}>
                <Download size={16} />
                پشتیبان JSON
              </Button>
              <Button variant="secondary" onClick={() => fileInputRef.current?.click()} disabled={busy}>
                <Upload size={16} />
                بازیابی پشتیبان
              </Button>
              <Button variant="secondary" onClick={() => void exportEverything()} disabled={busy}>
                <Download size={16} />
                خروجی اکسل کامل
              </Button>
            </div>
            <input
              ref={fileInputRef}
              type="file"
              accept="application/json,.json"
              className="hidden"
              onChange={(event) => void pickRestoreFile(event.target.files?.[0])}
            />
            <div className="space-y-2 rounded-xl border border-slate-200 p-3">
              <p className="text-xs font-bold text-slate-700">پشتیبان خودکار روزانه</p>
              <p className="text-[11px] leading-5 text-slate-400">
                پوشه: {backupDirName || 'انتخاب نشده'} — ۷ نسخه آخر نگهداری می‌شود. این قابلیت در
                مرورگرهایی که انتخاب پوشه را پشتیبانی می‌کنند فعال است.
              </p>
              {isAutoBackupSupported() ? (
                <div className="flex flex-wrap items-center gap-2">
                  <Button variant="secondary" size="sm" onClick={() => void pickFolder()} disabled={busy}>
                    <FolderOpen size={15} />
                    انتخاب پوشه
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => void backupNow()}
                    disabled={busy || !backupDirName}
                  >
                    <Download size={15} />
                    پشتیبان همین حالا
                  </Button>
                </div>
              ) : (
                <p className="text-[11px] text-amber-700">
                  این مرورگر انتخاب پوشه را پشتیبانی نمی‌کند؛ از دکمه پشتیبان JSON استفاده کنید.
                </p>
              )}
              <label className="flex items-center gap-2 text-xs text-slate-500">
                <input
                  type="checkbox"
                  checked={settings.autoBackup}
                  onChange={(event) => void saveSettings({ autoBackup: event.target.checked })}
                  className="h-4 w-4 rounded border-slate-300"
                />
                هر روز یک نسخه خودکار بگیر (حداکثر ۷ فایل)
              </label>
            </div>
            <p className="rounded-lg bg-amber-50 p-2.5 text-[11px] leading-5 text-amber-800">
              بازیابی، همه داده‌های فعلی را با محتوای فایل جایگزین می‌کند. پیش از بازیابی از داده‌های
              فعلی پشتیبان بگیرید. فایل پشتیبان شامل همه مشتری‌ها، کالاها، فروش‌ها، پرداخت‌ها، اقساط،
              عکس‌ها و تنظیمات است؛ پروفایل هوش مصنوعی و کلید API در آن نیست.
            </p>
            <p className="text-[11px] text-slate-400">
              {toFaDigits(auditCount ?? 0)} رکورد در لاگ عملیات ثبت شده است.
            </p>
          </div>
        </Section>
      </div>

      <ConfirmDialog
        open={!!restoreFile}
        title="بازیابی پشتیبان"
        message={`همه داده‌های فعلی با فایل «${restoreFile?.name ?? ''}» جایگزین شود؟ این کار قابل بازگشت نیست.`}
        confirmLabel="بازیابی کامل"
        busy={busy}
        onConfirm={() => void doRestore()}
        onClose={() => setRestoreFile(null)}
      />

      <ConfirmDialog
        open={removePinOpen}
        title="حذف رمز ورود"
        message="رمز ورود حذف شود؟ از این پس برنامه بدون رمز باز می‌شود."
        confirmLabel="حذف رمز"
        busy={busy}
        onConfirm={() => void removePin()}
        onClose={() => setRemovePinOpen(false)}
      />

      <Modal
        open={!!restoreCounts}
        onClose={() => setRestoreCounts(null)}
        title="بازیابی با موفقیت انجام شد"
        footer={
          <Button
            onClick={() => {
              window.location.reload()
            }}
          >
            بازخوانی برنامه
          </Button>
        }
      >
        <div className="space-y-2 text-sm text-slate-600">
          <p>داده‌ها جایگزین شدند:</p>
          <ul className="list-inside list-disc space-y-1 text-slate-500">
            <li>{toFaDigits(restoreCounts?.customers ?? 0)} مشتری</li>
            <li>{toFaDigits(restoreCounts?.products ?? 0)} کالا</li>
            <li>{toFaDigits(restoreCounts?.sales ?? 0)} فاکتور</li>
            <li>{toFaDigits(restoreCounts?.payments ?? 0)} پرداخت</li>
            <li>{toFaDigits(restoreCounts?.dues ?? 0)} قسط</li>
            <li>{toFaDigits(restoreCounts?.attachments ?? 0)} عکس/سند</li>
          </ul>
          <p className="text-xs text-slate-400">برای اطمینان از بارگذاری کامل، برنامه بازخوانی می‌شود.</p>
        </div>
      </Modal>
    </>
  )
}

function PinFields({
  pin,
  pinConfirm,
  setPin,
  setPinConfirm,
}: {
  pin: string
  pinConfirm: string
  setPin: (value: string) => void
  setPinConfirm: (value: string) => void
}) {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label="PIN جدید (۴ تا ۸ رقم)">
        <Input
          type="password"
          inputMode="numeric"
          dir="ltr"
          className="text-center tnum"
          value={pin}
          onChange={(event) => setPin(event.target.value)}
        />
      </Field>
      <Field label="تکرار PIN">
        <Input
          type="password"
          inputMode="numeric"
          dir="ltr"
          className="text-center tnum"
          value={pinConfirm}
          onChange={(event) => setPinConfirm(event.target.value)}
        />
      </Field>
    </div>
  )
}
