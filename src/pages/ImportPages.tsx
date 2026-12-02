import { useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useLiveQuery } from 'dexie-react-hooks'
import {
  Camera,
  CheckCircle2,
  ImagePlus,
  Loader2,
  RefreshCw,
  ScanLine,
  Trash2,
  Upload,
} from 'lucide-react'
import { db } from '../db/db'
import type { ImportPage } from '../db/types'
import { formatJalali } from '../lib/jalali'
import { formatNumber, toFaDigits } from '../lib/format'
import {
  deleteImportPage,
  listImportPages,
} from '../db/aiData'
import { enqueueLedgerImages, processPendingImportPages, retryImportPage } from '../lib/ai/ledgerQueue'
import { getActiveAiProfile } from '../lib/ai/profiles'
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  LoadingBlock,
  PageHeader,
} from '../components/ui'

const STATUS_LABELS: Record<ImportPage['status'], { label: string; tone: 'slate' | 'amber' | 'emerald' | 'rose' | 'sky' | 'brand' }> = {
  pending: { label: 'در انتظار پردازش', tone: 'amber' },
  processing: { label: 'در حال پردازش', tone: 'sky' },
  done: { label: 'پردازش‌شده', tone: 'brand' },
  error: { label: 'خطا', tone: 'rose' },
  reviewed: { label: 'بازبینی‌شده', tone: 'emerald' },
}

export default function ImportPages() {
  const navigate = useNavigate()
  const pages = useLiveQuery(() => listImportPages(), [])
  const attachments = useLiveQuery(() => db.attachments.toArray(), [])
  const rows = useLiveQuery(() => db.importRows.toArray(), [])
  const profile = useLiveQuery(() => getActiveAiProfile(), [])
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [deleteTarget, setDeleteTarget] = useState<ImportPage | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const cameraInputRef = useRef<HTMLInputElement>(null)

  const rowCounts = useMemo(() => {
    const map = new Map<number, { total: number; approved: number; committed: number }>()
    for (const row of rows ?? []) {
      const entry = map.get(row.pageId) ?? { total: 0, approved: 0, committed: 0 }
      entry.total += 1
      if (row.status === 'approved') entry.approved += 1
      if (row.status === 'committed') entry.committed += 1
      map.set(row.pageId, entry)
    }
    return map
  }, [rows])

  const attachmentOf = (page: ImportPage) =>
    attachments?.find((attachment) => attachment.id === page.attachmentId)

  const handleFiles = async (files: FileList | null) => {
    if (!files?.length) return
    setBusy(true)
    setNotice('')
    setError('')
    try {
      const newIds = await enqueueLedgerImages(Array.from(files))
      setNotice(`${toFaDigits(newIds.length)} عکس به صف اضافه شد. در حال پردازش…`)
      const result = await processPendingImportPages()
      setNotice(
        `صف پردازش شد: ${toFaDigits(result.processed)} صفحه پردازش‌شده و ${toFaDigits(
          result.failed,
        )} خطا. ردیف‌ها را قبل از ثبت بازبینی کنید.`,
      )
    } catch (err) {
      setError(err instanceof Error ? err.message : 'افزودن یا پردازش عکس انجام نشد')
    } finally {
      setBusy(false)
      if (fileInputRef.current) fileInputRef.current.value = ''
      if (cameraInputRef.current) cameraInputRef.current.value = ''
    }
  }

  const processQueue = async () => {
    setBusy(true)
    setError('')
    try {
      const result = await processPendingImportPages()
      setNotice(
        `پردازش انجام شد: ${toFaDigits(result.processed)} موفق، ${toFaDigits(result.failed)} خطا.`,
      )
    } finally {
      setBusy(false)
    }
  }

  const retry = async (page: ImportPage) => {
    setBusy(true)
    setError('')
    try {
      await retryImportPage(page.id!)
      setNotice('صفحه دوباره پردازش شد.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'تلاش دوباره انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  const remove = async () => {
    if (!deleteTarget?.id) return
    setBusy(true)
    try {
      await deleteImportPage(deleteTarget.id)
      setDeleteTarget(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'حذف صفحه انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  if (!pages || !attachments || profile === undefined) {
    return (
      <>
        <PageHeader title="ورود از عکس" />
        <LoadingBlock />
      </>
    )
  }

  return (
    <>
      <PageHeader
        title="ورود از عکس دفتر"
        description="عکس صفحات دفتر را اضافه کنید؛ نتیجه فقط پس از تأیید شما ثبت می‌شود."
        actions={
          <Button variant="secondary" onClick={() => navigate('/receipt')}>
            <ScanLine size={16} />
            خواندن رسید پوز
          </Button>
        }
      />

      <div className="mb-4 rounded-xl bg-sky-50 p-4 text-xs leading-6 text-sky-800">
        عکس‌ها فشرده و برای خواندن به سرویس هوش مصنوعی فعال فرستاده می‌شوند. هیچ ردیفی خودکار ثبت
        نمی‌شود؛ ابتدا در جدول بازبینی ویرایش و تأیید می‌کنید. عکس اصلی برای سند در دستگاه می‌ماند.
      </div>

      {!profile && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-800">
          <span>برای خواندن عکس، ابتدا یک پروفایل هوش مصنوعی فعال بسازید.</span>
          <Link to="/settings/ai" className="font-medium underline">
            تنظیمات هوش مصنوعی
          </Link>
        </div>
      )}

      {notice && (
        <div className="mb-3 rounded-xl bg-emerald-50 px-4 py-2.5 text-sm text-emerald-700">{notice}</div>
      )}
      {error && (
        <div className="mb-3 rounded-xl bg-rose-50 px-4 py-2.5 text-sm text-rose-700">{error}</div>
      )}

      <Card className="p-4">
        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={() => fileInputRef.current?.click()} disabled={busy}>
            <ImagePlus size={17} />
            انتخاب عکس‌ها
          </Button>
          <Button variant="secondary" onClick={() => cameraInputRef.current?.click()} disabled={busy}>
            <Camera size={17} />
            گرفتن عکس با دوربین
          </Button>
          <Button variant="secondary" onClick={() => void processQueue()} disabled={busy}>
            {busy ? <Loader2 size={16} className="animate-spin" /> : <RefreshCw size={16} />}
            پردازش صفحات در انتظار
          </Button>
          <span className="text-[11px] text-slate-400">
            می‌توانید چند عکس را هم‌زمان انتخاب کنید؛ به ترتیب پردازش می‌شوند.
          </span>
        </div>
        <input
          ref={fileInputRef}
          type="file"
          accept="image/*"
          multiple
          className="hidden"
          onChange={(event) => void handleFiles(event.target.files)}
        />
        <input
          ref={cameraInputRef}
          type="file"
          accept="image/*"
          capture="environment"
          className="hidden"
          onChange={(event) => void handleFiles(event.target.files)}
        />
      </Card>

      <Card className="mt-4 overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
          <h2 className="text-sm font-bold text-slate-800">صف صفحات</h2>
          <span className="text-[11px] text-slate-400">
            {formatNumber(pages.length)} صفحه
          </span>
        </div>
        {pages.length === 0 ? (
          <EmptyState
            icon={Upload}
            title="هنوز عکسی اضافه نشده"
            description="از دفتر کاغذی عکس بگیرید یا فایل JPG/PNG را انتخاب کنید."
          />
        ) : (
          <ul className="divide-y divide-slate-100">
            {pages.map((page) => {
              const attachment = attachmentOf(page)
              const counts = rowCounts.get(page.id!) ?? { total: 0, approved: 0, committed: 0 }
              const meta = STATUS_LABELS[page.status]
              return (
                <li key={page.id} className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center">
                  <button
                    type="button"
                    onClick={() => navigate(`/import/${page.id}`)}
                    className="h-20 w-24 shrink-0 overflow-hidden rounded-xl border border-slate-200 bg-slate-50"
                  >
                    {attachment ? (
                      <img
                        src={attachment.compressedDataUrl}
                        alt={page.fileName}
                        className="h-full w-full object-cover"
                      />
                    ) : (
                      <span className="grid h-full place-items-center text-slate-300">
                        <ImagePlus size={20} />
                      </span>
                    )}
                  </button>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="truncate text-sm font-medium text-slate-800">{page.fileName}</p>
                      <Badge tone={meta.tone}>
                        {page.status === 'processing' && (
                          <Loader2 size={11} className="ml-1 animate-spin" />
                        )}
                        {meta.label}
                      </Badge>
                    </div>
                    <p className="mt-1 text-[11px] text-slate-400">
                      {formatJalali(page.createdAt, 'datetime')} · {formatNumber(counts.total)} ردیف ·{' '}
                      {formatNumber(counts.approved)} تأییدشده · {formatNumber(counts.committed)} ثبت‌شده
                    </p>
                    {page.error && <p className="mt-1 text-[11px] text-rose-600">{page.error}</p>}
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    <Button size="sm" variant="secondary" onClick={() => navigate(`/import/${page.id}`)}>
                      بازبینی
                    </Button>
                    {(page.status === 'error' || page.status === 'pending') && (
                      <button
                        type="button"
                        onClick={() => void retry(page)}
                        disabled={busy}
                        className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                        aria-label="تلاش دوباره"
                      >
                        <RefreshCw size={15} />
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => setDeleteTarget(page)}
                      disabled={counts.committed > 0}
                      className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-30"
                      aria-label="حذف صفحه"
                    >
                      <Trash2 size={15} />
                    </button>
                  </div>
                </li>
              )
            })}
          </ul>
        )}
      </Card>

      <p className="mt-3 flex items-center gap-1 text-[11px] text-slate-400">
        <CheckCircle2 size={13} />
        وضعیت «بازبینی‌شده» یعنی ردیف‌های تأییدشده به فاکتور/پرداخت تبدیل شده‌اند و عکس به آن‌ها متصل است.
      </p>

      <ConfirmDialog
        open={!!deleteTarget}
        title="حذف صفحه"
        message="این صفحه و عکس آن حذف شود؟ ردیف‌های ثبت‌نشده پاک می‌شوند؛ صفحات ثبت‌شده قابل حذف نیستند."
        confirmLabel="حذف صفحه"
        busy={busy}
        onConfirm={remove}
        onClose={() => setDeleteTarget(null)}
      />
    </>
  )
}
