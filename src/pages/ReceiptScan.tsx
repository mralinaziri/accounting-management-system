import { useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useLiveQuery } from 'dexie-react-hooks'
import { ArrowRight, Camera, ImagePlus, Loader2, ScanLine, ShieldAlert } from 'lucide-react'
import type { PaymentMethod } from '../db/types'
import { processImageFile } from '../lib/images'
import { getActiveAiProfile } from '../lib/ai/profiles'
import { extractReceiptFromImage } from '../lib/ai/extract'
import { describeAiError } from '../lib/ai/client'
import { recordAiRequest } from '../lib/ai/usage'
import { setPaymentPrefill } from '../lib/prefill'
import { formatJalali } from '../lib/jalali'
import { Button, Card, Field, Input, NumericInput, PageHeader } from '../components/ui'

export default function ReceiptScan() {
  const navigate = useNavigate()
  const profile = useLiveQuery(() => getActiveAiProfile(), [])
  const [preview, setPreview] = useState<string>('')
  const [fileName, setFileName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [manualAmount, setManualAmount] = useState(0)
  const [manualPos, setManualPos] = useState('')
  const fileInputRef = useRef<HTMLInputElement>(null)
  const cameraInputRef = useRef<HTMLInputElement>(null)

  const chooseFile = (file: File | null) => {
    if (!file) return
    setError('')
    setSelectedFile(file)
    setFileName(file.name)
    const reader = new FileReader()
    reader.onload = () => setPreview(String(reader.result ?? ''))
    reader.readAsDataURL(file)
  }

  const scan = async () => {
    const file = selectedFile
    if (!file) {
      setError('ابتدا عکس رسید را انتخاب کنید')
      return
    }
    if (!profile) {
      setError('پروفایل هوش مصنوعی فعالی تنظیم نشده است.')
      return
    }
    setBusy(true)
    setError('')
    const started = Date.now()
    try {
      const image = await processImageFile(file)
      const extraction = await extractReceiptFromImage(profile, image.compressedDataUrl)
      const receipt = extraction.receipt
      const fallbackPos = manualPos.trim()
      const posName = receipt.posName || receipt.bankName || fallbackPos
      const prefill = {
        amount: receipt.amount ?? manualAmount,
        dateText: receipt.dateText || formatJalali(Date.now()),
        timeText: receipt.timeText || formatJalali(Date.now(), 'time'),
        method: (posName ? 'pos' : 'cash') as PaymentMethod,
        posName,
        referenceNo: receipt.referenceNo,
        note: `اسکن رسید${receipt.amountText ? ` — مبلغ در رسید: ${receipt.amountText}` : ''}`,
      }
      setPaymentPrefill(prefill)
      await recordAiRequest({
        kind: 'receipt',
        profile,
        model: profile.visionModel || profile.model,
        status: 'success',
        usage: extraction.usage,
        durationMs: Date.now() - started,
      })
      navigate('/payments?new=1')
    } catch (err) {
      setError(describeAiError(err))
      await recordAiRequest({
        kind: 'receipt',
        profile,
        model: profile.visionModel || profile.model,
        status: 'error',
        errorCode: 'badResponse',
        durationMs: Date.now() - started,
      })
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        title="خواندن رسید پوز"
        description="مبلغ، تاریخ، ساعت، پوز و شماره پیگیری از رسید خوانده و فرم پرداخت از قبل پر می‌شود."
        actions={
          <Link
            to="/payments"
            className="inline-flex h-11 items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 text-sm text-slate-700 hover:bg-slate-50"
          >
            <ArrowRight size={16} />
            بازگشت به پرداخت‌ها
          </Link>
        }
      />

      <div className="mb-4 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs leading-6 text-amber-800">
        <ShieldAlert size={16} className="mt-0.5 shrink-0" />
        <span>
          عکس رسید فقط برای پردازش به سرویس هوش مصنوعی فرستاده می‌شود و روی دستگاه ذخیره نمی‌شود.
          شماره کارت مشتری استخراج یا ذخیره نمی‌شود؛ فقط مبلغ، تاریخ، ساعت، پوز و شماره پیگیری به فرم
          پرداخت می‌رود. ثبت نهایی پرداخت فقط با تأیید شما انجام می‌شود.
        </span>
      </div>

      {!profile && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-xl bg-rose-50 p-4 text-xs text-rose-700">
          <span>برای خواندن رسید، ابتدا یک پروفایل هوش مصنوعی فعال بسازید.</span>
          <Link to="/settings/ai" className="font-medium underline">
            تنظیمات هوش مصنوعی
          </Link>
        </div>
      )}

      {error && (
        <div className="mb-3 rounded-xl bg-rose-50 px-4 py-2.5 text-sm leading-6 text-rose-700">{error}</div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="p-4">
          <h2 className="mb-3 text-sm font-bold text-slate-800">عکس رسید</h2>
          <div className="flex min-h-52 items-center justify-center overflow-hidden rounded-xl border border-dashed border-slate-300 bg-slate-50">
            {preview ? (
              <img src={preview} alt={fileName} className="max-h-72 w-auto object-contain" />
            ) : (
              <span className="flex flex-col items-center gap-2 p-8 text-center text-xs text-slate-400">
                <ScanLine size={28} />
                عکس رسید کارت‌خوان را انتخاب یا با دوربین بگیرید
              </span>
            )}
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/*"
              className="hidden"
              onChange={(event) => chooseFile(event.target.files?.[0] ?? null)}
            />
            <input
              ref={cameraInputRef}
              type="file"
              accept="image/*"
              capture="environment"
              className="hidden"
              onChange={(event) => chooseFile(event.target.files?.[0] ?? null)}
            />
            <Button variant="secondary" onClick={() => fileInputRef.current?.click()} disabled={busy}>
              <ImagePlus size={16} />
              انتخاب فایل
            </Button>
            <Button variant="secondary" onClick={() => cameraInputRef.current?.click()} disabled={busy}>
              <Camera size={16} />
              گرفتن عکس
            </Button>
          </div>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <Field label="مبلغ دستی (اگر خوانده نشد)">
              <NumericInput
                value={manualAmount}
                onValueChange={setManualAmount}
                placeholder="اختیاری"
                words
              />
            </Field>
            <Field label="پوز دستی (اگر خوانده نشد)">
              <Input
                value={manualPos}
                onChange={(event) => setManualPos(event.target.value)}
                placeholder="مثلاً ملت"
              />
            </Field>
          </div>
          <Button
            className="mt-3 w-full"
            size="lg"
            onClick={() => void scan()}
            disabled={busy || !preview}
          >
            {busy ? <Loader2 size={18} className="animate-spin" /> : <ScanLine size={18} />}
            {busy ? 'در حال خواندن رسید…' : 'خواندن رسید و پر کردن فرم پرداخت'}
          </Button>
        </Card>

        <Card className="space-y-3 p-4 text-xs leading-6 text-slate-500">
          <h2 className="text-sm font-bold text-slate-800">چطور کار می‌کند؟</h2>
          <p>۱. عکس رسید را انتخاب کنید؛ عکس قبل از ارسال فشرده می‌شود.</p>
          <p>۲. مدل بینایی مبلغ، تاریخ شمسی، ساعت، نام بانک/پوز و شماره پیگیری را می‌خواند.</p>
          <p>۳. فرم ثبت پرداخت با همین مقادیر باز می‌شود؛ مشتری را انتخاب و مبلغ را بررسی می‌کنید.</p>
          <p>۴. عکس رسید برای حفظ حریم خصوصی ذخیره نمی‌شود؛ فقط اطلاعات استخراج‌شده در پرداخت می‌ماند.</p>
          <div className="rounded-xl bg-slate-50 p-3">
            اگر مبلغ یا پوز خوانده نشد، همان‌جا در فرم پرداخت وارد کنید. هیچ مبلغی حدس زده نمی‌شود.
          </div>
          <p className="text-[11px] text-slate-400">
            در صورت خطای سرویس یا قطع اینترنت، برنامه متوقف نمی‌شود؛ می‌توانید پرداخت را دستی ثبت کنید.
          </p>
        </Card>
      </div>
    </>
  )
}
