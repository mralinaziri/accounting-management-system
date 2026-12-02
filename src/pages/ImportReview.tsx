import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useLiveQuery } from 'dexie-react-hooks'
import {
  ArrowRight,
  Check,
  CheckCheck,
  ChevronDown,
  Image as ImageIcon,
  Loader2,
  Maximize2,
  RotateCcw,
  Save,
  Trash2,
  X,
} from 'lucide-react'
import { db } from '../db/db'
import type { ImportPage, ImportRow, PaymentMethod } from '../db/types'
import { getAttachment, getImportRows, listImportPages, updateImportRow } from '../db/aiData'
import { commitApprovedRows, validateImportRow } from '../lib/ai/importCommit'
import { findDuplicate, rowsLookDuplicate, suggestCustomers } from '../lib/ai/matching'
import { normalizeJalaliText } from '../lib/ai/extract'
import { formatJalali } from '../lib/jalali'
import { formatNumber, toFaDigits } from '../lib/format'
import { customerTotals } from '../lib/stats'
import {
  Badge,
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

const STATUS_LABELS: Record<ImportRow['status'], { label: string; tone: 'slate' | 'amber' | 'emerald' | 'rose' | 'sky' | 'brand' }> = {
  pending: { label: 'در انتظار تأیید', tone: 'amber' },
  approved: { label: 'تأییدشده', tone: 'emerald' },
  rejected: { label: 'رد شده', tone: 'slate' },
  committed: { label: 'ثبت‌شده', tone: 'brand' },
}

const CURRENCY_OPTIONS = [
  { value: 'toman', label: 'تومان' },
  { value: 'rial', label: 'ریال' },
]

function classFor(unclear: boolean): string {
  return unclear ? 'border-amber-300 bg-amber-50/40' : ''
}

export default function ImportReview() {
  const params = useParams()
  const navigate = useNavigate()
  const pageId = Number(params.id)
  const pages = useLiveQuery(() => listImportPages(), []) as ImportPage[] | undefined
  const page = pages?.find((item) => item.id === pageId)
  const attachment = useLiveQuery(
    () => (page?.attachmentId ? getAttachment(page.attachmentId) : Promise.resolve(undefined)),
    [page?.attachmentId],
  )
  const customers = useLiveQuery(() => db.customers.filter((c) => !c.deletedAt).toArray(), [])
  const sales = useLiveQuery(() => db.sales.filter((s) => !s.deletedAt).toArray(), [])
  const payments = useLiveQuery(() => db.payments.filter((p) => !p.deletedAt).toArray(), [])
  const dbRows = useLiveQuery(() => getImportRows(pageId), [pageId]) as ImportRow[] | undefined

  const [rows, setRows] = useState<ImportRow[] | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [imageOpen, setImageOpen] = useState(false)
  const [result, setResult] = useState<{ sales: number; payments: number; customers: number; errors: string[] } | null>(null)

  useEffect(() => {
    if (rows === null && dbRows) setRows(dbRows)
  }, [dbRows, rows])

  const duplicateMap = useMemo(() => {
    const map = new Map<number, string>()
    const list = rows ?? []
    if (!customers || !sales || !payments) return map
    for (const row of list) {
      if (!row.kind || !row.amount) continue
      const existing = findDuplicate({
        kind: row.kind,
        amount: row.amount,
        dateText: row.dateText,
        customerId: row.customerId,
        customerName: row.customerName,
        sales,
        payments,
        customers,
      })
      if (existing.duplicate) {
        map.set(row.id!, existing.reason)
        continue
      }
      const twin = list.find(
        (other) =>
          other.id !== row.id &&
          other.status !== 'rejected' &&
          row.status !== 'rejected' &&
          rowsLookDuplicate(row, other),
      )
      if (twin) map.set(row.id!, 'ردیف مشابهی در همین صفحه وجود دارد')
    }
    return map
  }, [rows, customers, sales, payments])

  const totals = useMemo(() => {
    const list = rows ?? []
    return {
      total: list.length,
      approved: list.filter((row) => row.status === 'approved').length,
      committed: list.filter((row) => row.status === 'committed').length,
      unclear: list.filter((row) => row.unclear.length > 0).length,
      duplicates: list.filter((row) => duplicateMap.has(row.id!)).length,
    }
  }, [rows, duplicateMap])

  if (pages && !page) {
    return (
      <Card className="p-8 text-center">
        <p className="font-medium text-slate-700">این صفحه پیدا نشد یا حذف شده است.</p>
        <Link to="/import" className="mt-3 inline-block text-sm text-brand-700 hover:underline">
          بازگشت به صف صفحات
        </Link>
      </Card>
    )
  }

  if (!page || !rows || !customers || !sales || !payments) {
    return (
      <>
        <PageHeader title="بازبینی صفحه دفتر" />
        <LoadingBlock />
      </>
    )
  }

  const patchLocal = (id: number, patch: Partial<ImportRow>) => {
    setRows((current) =>
      (current ?? []).map((row) => (row.id === id ? { ...row, ...patch } : row)),
    )
    void updateImportRow(id, patch)
  }

  const persistRow = async (row: ImportRow) => {
    await updateImportRow(row.id!, {
      kind: row.kind,
      personName: row.personName,
      customerName: row.customerName,
      customerId: row.customerId,
      productName: row.productName,
      model: row.model,
      amount: row.amount,
      amountText: row.amountText,
      currency: row.currency,
      percent: row.percent,
      dateText: row.dateText,
      timeText: row.timeText,
      posName: row.posName,
      confidence: row.confidence,
      unclear: row.unclear,
      status: row.status,
      duplicate: duplicateMap.has(row.id!),
      duplicateReason: duplicateMap.get(row.id!) ?? '',
    })
  }

  const approveAll = () => {
    const list = rows.filter((row) => row.status !== 'committed')
    for (const row of list) {
      const validation = validateImportRow(row)
      if (validation.ok) {
        patchLocal(row.id!, { status: 'approved' })
      }
    }
  }

  const rejectAll = () => {
    for (const row of rows.filter((item) => item.status !== 'committed')) {
      patchLocal(row.id!, { status: 'rejected' })
    }
  }

  const removeRow = async (id: number) => {
    await db.importRows.delete(id)
    setRows((current) => (current ?? []).filter((row) => row.id !== id))
  }

  const commit = async () => {
    setError('')
    const approved = rows.filter((row) => row.status === 'approved')
    if (!approved.length) {
      setError('هیچ ردیفی تأیید نشده است. ابتدا ردیف‌های درست را تأیید کنید.')
      return
    }
    const invalid = approved
      .map((row) => ({ row, validation: validateImportRow(row) }))
      .filter((item) => !item.validation.ok)
    if (invalid.length) {
      setError(
        `${toFaDigits(invalid.length)} ردیف تأییدشده ناقص است: ` +
          invalid
            .slice(0, 3)
            .map((item) => `ردیف ${item.row.id}: ${item.validation.reason}`)
            .join('، '),
      )
      return
    }
    setBusy(true)
    try {
      for (const row of rows.filter((item) => item.status !== 'committed')) {
        await persistRow(row)
      }
      const outcome = await commitApprovedRows(pageId)
      const refreshed = await getImportRows(pageId)
      setRows(refreshed)
      setResult(outcome)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'ثبت ردیف‌ها انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        title="بازبینی و ثبت ردیف‌ها"
        description={`${page.fileName} — ${formatJalali(page.createdAt, 'datetime')}`}
        actions={
          <Link
            to="/import"
            className="inline-flex h-11 items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 text-sm text-slate-700 hover:bg-slate-50"
          >
            <ArrowRight size={16} />
            بازگشت به صف
          </Link>
        }
      />

      <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs leading-6 text-amber-800">
        این جدول فقط پیش‌نویس است. تا وقتی دکمه «ثبت ردیف‌های تأییدشده» را نزنید هیچ فاکتور یا پرداختی
        ساخته نمی‌شود. فیلدهای زردرنگ ناخوانا یا کم‌اطمینان‌اند؛ خالی را با حدس پر نکنید.
      </div>

      {error && (
        <div className="mb-3 rounded-xl bg-rose-50 px-4 py-2.5 text-sm leading-6 text-rose-700">{error}</div>
      )}

      <div className="grid gap-4 xl:grid-cols-[minmax(280px,360px)_1fr]">
        <div className="space-y-3 xl:sticky xl:top-6 xl:h-fit">
          <Card className="overflow-hidden">
            <button
              type="button"
              onClick={() => setImageOpen(true)}
              className="relative block h-56 w-full bg-slate-100 sm:h-64"
            >
              {attachment ? (
                <img
                  src={attachment.compressedDataUrl}
                  alt={page.fileName}
                  className="h-full w-full object-contain"
                />
              ) : (
                <span className="grid h-full place-items-center text-slate-400">
                  <ImageIcon size={28} />
                </span>
              )}
              <span className="absolute bottom-2 left-2 flex items-center gap-1 rounded-lg bg-slate-900/70 px-2 py-1 text-[10px] text-white">
                <Maximize2 size={12} />
                مشاهده اصل عکس
              </span>
            </button>
            <div className="space-y-1 p-3 text-[11px] text-slate-500">
              <p>{page.fileName}</p>
              {attachment && (
                <p>
                  {formatNumber(attachment.size)} بایت · {toFaDigits(attachment.width)}×
                  {toFaDigits(attachment.height)}
                </p>
              )}
              <p>عکس پس از ثبت به رکوردها متصل می‌شود.</p>
            </div>
          </Card>

          <Card className="p-4">
            <h2 className="mb-2 text-sm font-bold text-slate-800">جمع‌بندی بازبینی</h2>
            <dl className="space-y-1.5 text-xs">
              <Row label="کل ردیف‌ها" value={formatNumber(totals.total)} />
              <Row label="تأییدشده" value={formatNumber(totals.approved)} tone="text-emerald-700" />
              <Row label="ثبت‌شده" value={formatNumber(totals.committed)} tone="text-brand-700" />
              <Row label="نیازمند بررسی" value={formatNumber(totals.unclear)} tone="text-amber-700" />
              <Row label="احتمال تکرار" value={formatNumber(totals.duplicates)} tone="text-rose-700" />
            </dl>
            <div className="mt-3 flex flex-wrap gap-1.5">
              <Button size="sm" variant="secondary" onClick={approveAll} disabled={busy}>
                <CheckCheck size={14} />
                تأیید همه معتبرها
              </Button>
              <Button size="sm" variant="secondary" onClick={rejectAll} disabled={busy}>
                <X size={14} />
                رد همه
              </Button>
            </div>
            <Button className="mt-3 w-full" onClick={() => void commit()} disabled={busy || totals.approved === 0}>
              {busy ? <Loader2 size={17} className="animate-spin" /> : <Save size={17} />}
              {busy ? 'در حال ثبت…' : 'ثبت ردیف‌های تأییدشده'}
            </Button>
            <p className="mt-2 text-[11px] leading-5 text-slate-400">
              فقط ردیف‌هایی با وضعیت «تأییدشده» ثبت می‌شوند. ردیف‌های مبهم یا ردشده نادیده گرفته
              می‌شوند.
            </p>
          </Card>

          {page.rawResponse && (
            <details className="rounded-xl border border-slate-200 bg-white p-3 text-xs text-slate-500">
              <summary className="flex cursor-pointer items-center gap-1 font-medium text-slate-600">
                <ChevronDown size={14} />
                پاسخ خام مدل (برای عیب‌یابی)
              </summary>
              <pre dir="ltr" className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap break-all text-[10px] leading-5">
                {page.rawResponse}
              </pre>
            </details>
          )}
        </div>

        <div className="space-y-3">
          {rows.length === 0 ? (
            <Card className="p-8 text-center text-sm text-slate-500">
              ردیفی برای این صفحه استخراج نشده است. اگر خطا داشتید، از صف صفحه را دوباره پردازش کنید.
            </Card>
          ) : (
            rows.map((row, index) => {
              const validation = validateImportRow(row)
              const duplicateReason = duplicateMap.get(row.id!)
              const locked = row.status === 'committed'
              const meta = STATUS_LABELS[row.status]
              const uncertain = row.unclear.length > 0 || (row.confidence !== null && row.confidence < 0.7)
              const matches = row.customerName ? suggestCustomers(row.customerName, customers, 3) : []
              const amountUnclear = row.amount === null || row.unclear.some((item) => item.includes('مبلغ'))
              const dateUnclear = !normalizeJalaliText(row.dateText)
              const customerUnclear = !row.customerName.trim() && !row.customerId
              const productUnclear = row.kind === 'sale' && !(row.productName || row.model).trim()

              return (
                <Card
                  key={row.id}
                  className={`p-4 ${uncertain ? 'border-amber-200' : ''} ${locked ? 'opacity-80' : ''}`}
                >
                  <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-xs font-bold text-slate-400">ردیف {toFaDigits(index + 1)}</span>
                      <Badge tone={meta.tone}>{meta.label}</Badge>
                      {row.confidence !== null && (
                        <Badge tone={row.confidence < 0.7 ? 'amber' : 'emerald'}>
                          اطمینان {toFaDigits(Math.round(row.confidence * 100))}٪
                        </Badge>
                      )}
                      {duplicateReason && <Badge tone="rose">احتمال تکرار</Badge>}
                    </div>
                    <div className="flex items-center gap-1">
                      {locked ? (
                        <Badge tone="brand">ثبت نهایی شده</Badge>
                      ) : row.status === 'approved' ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => patchLocal(row.id!, { status: 'pending' })}
                        >
                          <RotateCcw size={13} />
                          لغو تأیید
                        </Button>
                      ) : (
                        <Button
                          size="sm"
                          onClick={() => patchLocal(row.id!, { status: 'approved' })}
                          disabled={!validation.ok}
                        >
                          <Check size={14} />
                          تأیید
                        </Button>
                      )}
                      {!locked && (
                        <button
                          type="button"
                          onClick={() => void removeRow(row.id!)}
                          className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                          aria-label="حذف ردیف"
                        >
                          <Trash2 size={14} />
                        </button>
                      )}
                    </div>
                  </div>

                  {duplicateReason && (
                    <p className="mb-2 rounded-lg bg-rose-50 px-3 py-2 text-[11px] leading-5 text-rose-700">
                      هشدار تکرار: {duplicateReason}. اگر مطمئنید ردیف جدید است، می‌توانید تأیید کنید.
                    </p>
                  )}

                  {!validation.ok && !locked && (
                    <p className="mb-2 rounded-lg bg-amber-50 px-3 py-2 text-[11px] leading-5 text-amber-800">
                      برای تأیید، این موارد را کامل کنید: {validation.reason}
                    </p>
                  )}

                  <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
                    <Field label="نوع ردیف *">
                      <Select
                        value={row.kind ?? ''}
                        disabled={locked}
                        className={classFor(!row.kind)}
                        onChange={(event) =>
                          patchLocal(row.id!, {
                            kind: event.target.value ? (event.target.value as 'sale' | 'payment') : null,
                          })
                        }
                      >
                        <option value="">نامشخص</option>
                        <option value="sale">فروش</option>
                        <option value="payment">پرداخت قسط</option>
                      </Select>
                    </Field>
                    <Field label="تاریخ شمسی *" className={classFor(dateUnclear)}>
                      <Input
                        dir="ltr"
                        className={`text-center tnum ${classFor(dateUnclear)}`}
                        value={row.dateText}
                        disabled={locked}
                        placeholder="1403/05/12"
                        onChange={(event) => patchLocal(row.id!, { dateText: event.target.value })}
                      />
                    </Field>
                    <Field label="ساعت">
                      <Input
                        type="time"
                        dir="ltr"
                        className="text-center tnum"
                        value={row.timeText}
                        disabled={locked}
                        onChange={(event) => patchLocal(row.id!, { timeText: event.target.value })}
                      />
                    </Field>
                    <Field label="واحد پول">
                      <Select
                        value={row.currency ?? ''}
                        disabled={locked}
                        onChange={(event) =>
                          patchLocal(row.id!, {
                            currency: event.target.value ? (event.target.value as 'toman' | 'rial') : null,
                          })
                        }
                      >
                        <option value="">نامشخص</option>
                        {CURRENCY_OPTIONS.map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.label}
                          </option>
                        ))}
                      </Select>
                    </Field>
                  </div>

                  <div className="mt-2.5 grid gap-2.5 sm:grid-cols-2">
                    <Field label="نام مشتری">
                      <Input
                        value={row.customerName}
                        disabled={locked}
                        className={classFor(customerUnclear)}
                        onChange={(event) =>
                          patchLocal(row.id!, { customerName: event.target.value })
                        }
                      />
                    </Field>
                    <Field label="تطبیق با مشتری موجود">
                      <Select
                        value={row.customerId ?? ''}
                        disabled={locked}
                        onChange={(event) =>
                          patchLocal(row.id!, {
                            customerId: event.target.value ? Number(event.target.value) : undefined,
                          })
                        }
                      >
                        <option value="">بدون تطبیق (مشتری جدید ساخته می‌شود)</option>
                        {customers.map((customer) => (
                          <option key={customer.id} value={customer.id}>
                            {customer.name}
                          </option>
                        ))}
                      </Select>
                    </Field>
                  </div>

                  {matches.length > 0 && !locked && (
                    <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
                      <span className="text-slate-400">پیشنهاد یکی‌سازی:</span>
                      {matches.map((match) => (
                        <button
                          key={match.customer.id}
                          type="button"
                          onClick={() =>
                            patchLocal(row.id!, {
                              customerId: match.customer.id,
                              customerName: row.customerName || match.customer.name,
                            })
                          }
                          className={`rounded-lg border px-2 py-1 ${
                            row.customerId === match.customer.id
                              ? 'border-emerald-300 bg-emerald-50 text-emerald-700'
                              : 'border-slate-200 text-slate-600 hover:bg-slate-50'
                          }`}
                        >
                          {match.customer.name}
                          {match.kind === 'exact' ? ' (دقیق)' : ` (${toFaDigits(Math.round(match.score * 100))}٪)`}
                        </button>
                      ))}
                    </div>
                  )}

                  <div className="mt-2.5 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
                    <Field label="مبلغ *" className={classFor(amountUnclear)}>
                      <NumericInput
                        value={row.amount ?? 0}
                        words
                        currency={row.currency ?? 'toman'}
                        disabled={locked}
                        className={classFor(amountUnclear)}
                        onValueChange={(amount) =>
                          patchLocal(row.id!, { amount: amount > 0 ? amount : null })
                        }
                      />
                    </Field>
                    <Field label="متن مبلغ در دفتر">
                      <Input
                        value={row.amountText}
                        disabled={locked}
                        placeholder="مثلاً ۲ م"
                        onChange={(event) => patchLocal(row.id!, { amountText: event.target.value })}
                      />
                    </Field>
                    {row.kind === 'sale' ? (
                      <>
                        <Field label="نام کالا *" className={classFor(productUnclear)}>
                          <Input
                            value={row.productName}
                            disabled={locked}
                            className={classFor(productUnclear)}
                            onChange={(event) =>
                              patchLocal(row.id!, { productName: event.target.value })
                            }
                          />
                        </Field>
                        <Field label="مدل">
                          <Input
                            dir="ltr"
                            className="text-left"
                            value={row.model}
                            disabled={locked}
                            onChange={(event) => patchLocal(row.id!, { model: event.target.value })}
                          />
                        </Field>
                      </>
                    ) : (
                      <>
                        <Field label="پوز / بانک">
                          <Input
                            value={row.posName}
                            disabled={locked}
                            onChange={(event) => patchLocal(row.id!, { posName: event.target.value })}
                          />
                        </Field>
                        <Field label="نام فرد در دفتر">
                          <Input
                            value={row.personName}
                            disabled={locked}
                            onChange={(event) =>
                              patchLocal(row.id!, { personName: event.target.value })
                            }
                          />
                        </Field>
                      </>
                    )}
                  </div>

                  {row.kind === 'sale' && (
                    <div className="mt-2.5 grid gap-2.5 sm:grid-cols-3">
                      <Field label="درصد کمیسیون در دفتر">
                        <NumericInput
                          value={row.percent ?? 0}
                          disabled={locked}
                          onValueChange={(percent) =>
                            patchLocal(row.id!, { percent: percent > 0 ? percent : null })
                          }
                        />
                      </Field>
                      <Field label="نام فرد در دفتر">
                        <Input
                          value={row.personName}
                          disabled={locked}
                          onChange={(event) => patchLocal(row.id!, { personName: event.target.value })}
                        />
                      </Field>
                    </div>
                  )}

                  <details className="mt-3">
                    <summary className="cursor-pointer text-[11px] font-medium text-slate-400">
                      توضیح و موارد نامشخص
                    </summary>
                    <div className="mt-2 space-y-2">
                      {row.unclear.length > 0 ? (
                        <div className="flex flex-wrap gap-1">
                          {row.unclear.map((item) => (
                            <Badge key={item} tone="amber">
                              {item}
                            </Badge>
                          ))}
                        </div>
                      ) : (
                        <p className="text-[11px] text-slate-400">مورد نامشخصی ثبت نشده است.</p>
                      )}
                      <Textarea
                        value={row.duplicateReason}
                        readOnly
                        placeholder="یادداشت سیستمی"
                        className="hidden"
                      />
                    </div>
                  </details>
                </Card>
              )
            })
          )}
        </div>
      </div>

      <Modal
        open={imageOpen}
        onClose={() => setImageOpen(false)}
        title="عکس اصلی صفحه"
        size="xl"
      >
        {attachment && (
          <img
            src={attachment.originalDataUrl}
            alt={page.fileName}
            className="mx-auto max-h-[70vh] w-auto rounded-xl"
          />
        )}
      </Modal>

      <Modal
        open={!!result}
        onClose={() => setResult(null)}
        title="نتیجه ثبت"
        footer={
          <>
            <Button variant="secondary" onClick={() => setResult(null)}>
              ماندن در صفحه
            </Button>
            <Button onClick={() => navigate('/import')}>بازگشت به صف</Button>
          </>
        }
      >
        {result && (
          <div className="space-y-2 text-sm leading-7 text-slate-700">
            <p className="flex items-center gap-2 font-medium text-emerald-700">
              <Check size={16} />
              ثبت انجام شد.
            </p>
            <p>{toFaDigits(result.sales)} فاکتور فروش ثبت شد.</p>
            <p>{toFaDigits(result.payments)} پرداخت ثبت شد.</p>
            <p>{toFaDigits(result.customers)} مشتری جدید ساخته شد.</p>
            {result.errors.length > 0 && (
              <div className="rounded-xl bg-rose-50 p-3 text-xs leading-6 text-rose-700">
                <p className="mb-1 font-bold">{toFaDigits(result.errors.length)} ردیف ثبت نشد:</p>
                <ul className="list-inside list-disc space-y-1">
                  {result.errors.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
            )}
            <p className="text-xs text-slate-400">
              عکس این صفحه به رکوردهای ثبت‌شده متصل شد و در پروفایل مشتری دیده می‌شود.
            </p>
          </div>
        )}
      </Modal>
    </>
  )
}

function Row({ label, value, tone = 'text-slate-800' }: { label: string; value: string; tone?: string }) {
  return (
    <div className="flex items-center justify-between">
      <dt className="text-slate-500">{label}</dt>
      <dd className={`font-bold ${tone}`}>{value}</dd>
    </div>
  )
}
