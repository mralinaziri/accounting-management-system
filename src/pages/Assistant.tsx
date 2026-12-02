import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useLiveQuery } from 'dexie-react-hooks'
import {
  AlertTriangle,
  Bot,
  CalendarClock,
  Clipboard,
  ClipboardCheck,
  Loader2,
  Mic,
  MicOff,
  Send,
  Sparkles,
  TrendingDown,
  TrendingUp,
  WalletCards,
} from 'lucide-react'
import { db } from '../db/db'
import type { AiProfile, PaymentMethod } from '../db/types'
import { useAppSettings } from '../context/SettingsContext'
import { formatJalali } from '../lib/jalali'
import { formatMoney, formatNumber, toFaDigits } from '../lib/format'
import { getActiveAiProfile } from '../lib/ai/profiles'
import { askAssistant, type AssistantHistoryMessage } from '../lib/ai/assistant'
import type { ToolSource } from '../lib/ai/tools'
import { buildMonthlySummary, localMonthlySummaryText } from '../lib/ai/tools'
import { describeAiError } from '../lib/ai/client'
import { parseQuickEntry, type ExtractedQuickEntry } from '../lib/ai/extract'
import { recordAiRequest } from '../lib/ai/usage'
import { generateReminderMessage, generateMonthlySummary, getOverdueCustomers, type OverdueCustomer } from '../lib/ai/writing'
import { detectAnomalies } from '../lib/ai/insights'
import { setPaymentPrefill, setSalePrefill } from '../lib/prefill'
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Field,
  Input,
  LoadingBlock,
  Modal,
  NumericInput,
  PageHeader,
  Textarea,
} from '../components/ui'

type TabKey = 'chat' | 'quick' | 'reminder' | 'summary' | 'anomalies'

const TABS: Array<{ key: TabKey; label: string }> = [
  { key: 'chat', label: 'پرسش و پاسخ' },
  { key: 'quick', label: 'ثبت سریع' },
  { key: 'reminder', label: 'یادآوری اقساط' },
  { key: 'summary', label: 'خلاصه ماهانه' },
  { key: 'anomalies', label: 'موارد مشکوک' },
]

interface ChatItem {
  id: string
  role: 'user' | 'assistant'
  text: string
  sources?: ToolSource[]
  usedTools?: string[]
  fallback?: boolean
  error?: boolean
}

const SUGGESTIONS = [
  'این ماه چقدر پورسانت گرفتم؟',
  'بدهی کل مشتری‌ها چقدر است؟',
  'دیروز چقدر به پوز ملت کارت کشیده شد؟',
  'فروش این ماه با ماه قبل چه تفاوتی دارد؟',
]

interface SpeechRecognitionLike {
  lang: string
  continuous: boolean
  interimResults: boolean
  start: () => void
  stop: () => void
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null
  onend: (() => void) | null
  onerror: (() => void) | null
}

export default function Assistant() {
  const navigate = useNavigate()
  const settings = useAppSettings()
  const profile = useLiveQuery(() => getActiveAiProfile(), [])
  const [tab, setTab] = useState<TabKey>('chat')
  const [copied, setCopied] = useState('')

  const copy = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(key)
      window.setTimeout(() => setCopied(''), 1800)
    } catch {
      setCopied('')
    }
  }

  return (
    <>
      <PageHeader
        title="دستیار هوشمند"
        description="خواندنی و امن: اعداد فقط از پایگاه داده می‌آیند و هیچ داده‌ای بدون تأیید شما ثبت نمی‌شود."
      />

      {!profile ? (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs leading-6 text-amber-800">
          <span>
            پروفایل هوش مصنوعی فعال نیست. بخش یادآوری، خلاصه محلی و موارد مشکوک بدون هوش مصنوعی هم کار
            می‌کنند.
          </span>
          <Link to="/settings/ai" className="font-medium underline">
            تنظیمات هوش مصنوعی
          </Link>
        </div>
      ) : (
        <p className="mb-3 text-[11px] text-slate-400">
          پروفایل فعال: {profile.name} · مدل {profile.model}
          {profile.visionModel ? ` · مدل عکس ${profile.visionModel}` : ''}
        </p>
      )}

      <div className="scroll-x mb-4 flex gap-1 rounded-xl border border-slate-200 bg-white p-1">
        {TABS.map((item) => (
          <button
            key={item.key}
            type="button"
            onClick={() => setTab(item.key)}
            className={`whitespace-nowrap rounded-lg px-3 py-2 text-xs font-medium transition-colors ${
              tab === item.key ? 'bg-brand-700 text-white' : 'text-slate-600 hover:bg-slate-50'
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {tab === 'chat' && <ChatTab profile={profile} copy={copy} copied={copied} />}
      {tab === 'quick' && (
        <QuickEntryTab profile={profile} navigate={navigate} copy={copy} copied={copied} />
      )}
      {tab === 'reminder' && <ReminderTab profile={profile} copy={copy} copied={copied} />}
      {tab === 'summary' && <SummaryTab profile={profile} copy={copy} copied={copied} />}
      {tab === 'anomalies' && <AnomaliesTab />}
    </>
  )
}

/* ------------------------------ گفت‌وگو ------------------------------- */

function ChatTab({
  profile,
  copy,
  copied,
}: {
  profile: AiProfile | null | undefined
  copy: (key: string, text: string) => void
  copied: string
}) {
  const [items, setItems] = useState<ChatItem[]>([])
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const listRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: 'smooth' })
  }, [items, busy])

  const ask = async (text?: string) => {
    const clean = (text ?? question).trim()
    if (!clean || busy) return
    setError('')
    if (!profile) {
      setError('برای گفت‌وگو ابتدا پروفایل هوش مصنوعی را فعال کنید.')
      return
    }
    const history: AssistantHistoryMessage[] = items
      .filter((item) => !item.error)
      .slice(-6)
      .map((item) => ({ role: item.role, content: item.text }))
    setItems((current) => [...current, { id: `u-${Date.now()}`, role: 'user', text: clean }])
    setQuestion('')
    setBusy(true)
    const started = Date.now()
    try {
      const answer = await askAssistant(profile, clean, history)
      setItems((current) => [
        ...current,
        {
          id: `a-${Date.now()}`,
          role: 'assistant',
          text: answer.text,
          sources: answer.sources,
          usedTools: answer.usedTools,
          fallback: answer.fallback,
        },
      ])
      await recordAiRequest({
        kind: 'assistant',
        profile,
        model: profile.model,
        status: 'success',
        usage: answer.usage,
        durationMs: Date.now() - started,
      })
    } catch (err) {
      const message = describeAiError(err)
      setError(message)
      setItems((current) => [
        ...current,
        { id: `e-${Date.now()}`, role: 'assistant', text: message, error: true },
      ])
      await recordAiRequest({
        kind: 'assistant',
        profile,
        model: profile.model,
        status: 'error',
        errorCode: 'badResponse',
        durationMs: Date.now() - started,
      })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card className="flex h-[min(70vh,640px)] flex-col overflow-hidden">
      <div ref={listRef} className="flex-1 space-y-3 overflow-y-auto p-4">
        {items.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-3 text-center">
            <span className="grid h-12 w-12 place-items-center rounded-2xl bg-brand-50 text-brand-700">
              <Bot size={24} />
            </span>
            <div>
              <p className="text-sm font-medium text-slate-700">از دفترتان بپرسید</p>
              <p className="mt-1 max-w-sm text-xs leading-6 text-slate-400">
                دستیار فقط اعداد گزارش‌های همین برنامه را می‌خواند و هیچ عددی را حدس نمی‌زند.
              </p>
            </div>
            <div className="flex max-w-lg flex-wrap justify-center gap-1.5">
              {SUGGESTIONS.map((suggestion) => (
                <button
                  key={suggestion}
                  type="button"
                  onClick={() => void ask(suggestion)}
                  className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-[11px] text-slate-600 hover:bg-slate-50"
                >
                  {suggestion}
                </button>
              ))}
            </div>
          </div>
        ) : (
          items.map((item) => (
            <div
              key={item.id}
              className={`flex ${item.role === 'user' ? 'justify-start' : 'justify-end'}`}
            >
              <div
                className={`max-w-[85%] rounded-2xl px-3.5 py-2.5 text-sm leading-7 ${
                  item.role === 'user'
                    ? 'bg-slate-100 text-slate-800'
                    : item.error
                      ? 'bg-rose-50 text-rose-700'
                      : 'bg-brand-50 text-slate-800'
                }`}
              >
                <p className="whitespace-pre-wrap">{item.text}</p>
                {item.role === 'assistant' && !item.error && (
                  <div className="mt-2 space-y-1 border-t border-brand-100 pt-2">
                    {item.fallback && (
                      <p className="text-[10px] text-amber-700">
                        روش جایگزین امن (بدون tool calling) استفاده شد؛ اعداد از توابع برنامه است.
                      </p>
                    )}
                    {!!item.usedTools?.length && (
                      <p className="text-[10px] text-slate-400" dir="ltr">
                        {item.usedTools.join(', ')}
                      </p>
                    )}
                    {!!item.sources?.length && (
                      <ul className="space-y-0.5 text-[10px] leading-5 text-slate-500">
                        {item.sources.map((source) => (
                          <li key={`${source.label}-${source.range}`}>
                            منبع: {source.label} — {source.range}
                          </li>
                        ))}
                      </ul>
                    )}
                    <button
                      type="button"
                      onClick={() => copy(item.id, item.text)}
                      className="inline-flex items-center gap-1 text-[10px] font-medium text-brand-700 hover:underline"
                    >
                      {copied === item.id ? <ClipboardCheck size={11} /> : <Clipboard size={11} />}
                      {copied === item.id ? 'کپی شد' : 'کپی پاسخ'}
                    </button>
                  </div>
                )}
              </div>
            </div>
          ))
        )}
        {busy && (
          <div className="flex justify-end">
            <span className="inline-flex items-center gap-2 rounded-2xl bg-slate-50 px-3 py-2 text-xs text-slate-500">
              <Loader2 size={14} className="animate-spin" />
              در حال خواندن گزارش‌ها…
            </span>
          </div>
        )}
      </div>

      {error && <p className="border-t border-rose-100 bg-rose-50 px-4 py-2 text-xs text-rose-700">{error}</p>}

      <form
        className="flex items-end gap-2 border-t border-slate-100 p-3"
        onSubmit={(event) => {
          event.preventDefault()
          void ask()
        }}
      >
        <Textarea
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder="مثلاً: این ماه چقدر پورسانت گرفتم؟"
          className="min-h-[44px] flex-1 py-2.5"
          rows={1}
        />
        <Button type="submit" disabled={busy || !question.trim()} className="shrink-0">
          <Send size={16} />
          بپرس
        </Button>
      </form>
    </Card>
  )
}

/* ----------------------------- ثبت سریع ------------------------------ */

function QuickEntryTab({
  profile,
  navigate,
  copy,
  copied,
}: {
  profile: AiProfile | null | undefined
  navigate: (path: string) => void
  copy: (key: string, text: string) => void
  copied: string
}) {
  const settings = useAppSettings()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [entry, setEntry] = useState<ExtractedQuickEntry | null>(null)
  const [listening, setListening] = useState(false)
  const [voiceSupported, setVoiceSupported] = useState(false)
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null)

  useEffect(() => {
    const w = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionLike
      webkitSpeechRecognition?: new () => SpeechRecognitionLike
    }
    const Ctor = w.SpeechRecognition ?? w.webkitSpeechRecognition
    setVoiceSupported(!!Ctor)
    return () => recognitionRef.current?.stop()
  }, [])

  const toggleVoice = () => {
    const w = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionLike
      webkitSpeechRecognition?: new () => SpeechRecognitionLike
    }
    const Ctor = w.SpeechRecognition ?? w.webkitSpeechRecognition
    if (!Ctor) return
    if (listening) {
      recognitionRef.current?.stop()
      setListening(false)
      return
    }
    const recognition = new Ctor()
    recognition.lang = 'fa-IR'
    recognition.continuous = false
    recognition.interimResults = false
    recognition.onresult = (event) => {
      const transcript = Array.from({ length: event.results.length })
        .map((_, index) => event.results[index]?.[0]?.transcript ?? '')
        .join(' ')
      setText((current) => `${current} ${transcript}`.trim())
    }
    recognition.onend = () => setListening(false)
    recognition.onerror = () => setListening(false)
    recognitionRef.current = recognition
    recognition.start()
    setListening(true)
  }

  const parse = async () => {
    setError('')
    setEntry(null)
    if (!text.trim()) {
      setError('جمله را بنویسید')
      return
    }
    if (!profile) {
      setError('برای تفسیر جمله، پروفایل هوش مصنوعی فعال لازم است.')
      return
    }
    setBusy(true)
    const started = Date.now()
    try {
      const result = await parseQuickEntry(profile, text.trim())
      setEntry(result.entry)
      await recordAiRequest({
        kind: 'quickEntry',
        profile,
        model: profile.model,
        status: 'success',
        usage: result.usage,
        durationMs: Date.now() - started,
      })
    } catch (err) {
      setError(describeAiError(err))
      await recordAiRequest({
        kind: 'quickEntry',
        profile,
        model: profile.model,
        status: 'error',
        errorCode: 'badResponse',
        durationMs: Date.now() - started,
      })
    } finally {
      setBusy(false)
    }
  }

  const goSale = (data: ExtractedQuickEntry) => {
    const first = data.items[0]
    const amount = first?.unitPrice ?? data.amount
    setSalePrefill({
      customerName: data.customerName,
      itemName: first ? [first.name, first.model].filter(Boolean).join(' — ') : '',
      amount,
      sellerSelf: data.sellerSelf,
      dateText: data.dateText,
      timeText: data.timeText,
      note: `ثبت سریع از متن: ${text.trim()}`,
      percent: data.percent,
    })
    navigate('/sales/new')
  }

  const goPayment = (data: ExtractedQuickEntry) => {
    setPaymentPrefill({
      customerName: data.customerName,
      amount: data.amount,
      dateText: data.dateText,
      timeText: data.timeText,
      method: data.method ?? 'cash',
      posName: data.posName,
      note: `ثبت سریع از متن: ${text.trim()}`,
    })
    navigate('/payments?new=1')
  }

  const summary = entry
    ? [
        `نوع: ${entry.kind === 'sale' ? 'فروش' : entry.kind === 'payment' ? 'پرداخت' : 'نامشخص'}`,
        entry.customerName ? `مشتری: ${entry.customerName}` : 'مشتری: نامشخص',
        entry.items.length
          ? `کالا: ${entry.items
              .map((item) => `${item.name}${item.model ? ` ${item.model}` : ''} × ${toFaDigits(item.quantity)}`)
              .join('، ')}`
          : '',
        entry.items[0]?.unitPrice
          ? `مبلغ کالا: ${formatMoney(entry.items[0].unitPrice, settings.currency)}`
          : entry.amount
            ? `مبلغ: ${formatMoney(entry.amount, settings.currency)}`
            : 'مبلغ: نامشخص',
        entry.dateText ? `تاریخ: ${entry.dateText}` : 'تاریخ: امروز',
        entry.timeText ? `ساعت: ${entry.timeText}` : '',
        entry.method ? `روش پرداخت: ${entry.method}` : '',
        entry.posName ? `پوز: ${entry.posName}` : '',
      ]
        .filter(Boolean)
        .join('\n')
    : ''

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card className="space-y-3 p-4">
        <h2 className="text-sm font-bold text-slate-800">یک جمله بنویسید</h2>
        <p className="text-[11px] leading-6 text-slate-400">
          مثال: «امروز یک یخچال سامسونگ ۴۵ میلیون به خانم رضایی فروختم، خودم فروختم» یا «احمدی ساعت ۵
          دو میلیون کشید پوز رفاه».
        </p>
        <div className="relative">
          <Textarea
            value={text}
            onChange={(event) => setText(event.target.value)}
            rows={4}
            placeholder="جمله را اینجا بنویسید…"
          />
          {voiceSupported && (
            <button
              type="button"
              onClick={toggleVoice}
              className={`absolute bottom-2 left-2 grid h-8 w-8 place-items-center rounded-lg ${
                listening ? 'bg-rose-100 text-rose-600' : 'bg-slate-100 text-slate-500'
              }`}
              aria-label={listening ? 'توقف ضبط' : 'ورود صوتی'}
            >
              {listening ? <MicOff size={15} /> : <Mic size={15} />}
            </button>
          )}
        </div>
        {listening && <p className="text-[11px] text-rose-600">در حال شنیدن… دوباره بزنید تا متوقف شود.</p>}
        {error && <p className="rounded-lg bg-rose-50 p-2.5 text-xs leading-6 text-rose-700">{error}</p>}
        <Button onClick={() => void parse()} disabled={busy || !text.trim()}>
          {busy ? <Loader2 size={16} className="animate-spin" /> : <Sparkles size={16} />}
          {busy ? 'در حال تفسیر…' : 'تبدیل به پیش‌نویس'}
        </Button>
        <p className="text-[11px] leading-5 text-slate-400">
          نتیجه فقط پیش‌نویس است و فرم مربوطه باز می‌شود؛ ثبت نهایی با تأیید شما در همان فرم انجام
          می‌شود.
        </p>
      </Card>

      <Card className="p-4">
        <h2 className="mb-3 text-sm font-bold text-slate-800">پیش‌نویس</h2>
        {!entry ? (
          <EmptyState
            icon={Sparkles}
            title="هنوز پیش‌نویسی نیست"
            description="جمله را بنویسید و دکمه تبدیل را بزنید."
          />
        ) : (
          <div className="space-y-3">
            <pre className="whitespace-pre-wrap rounded-xl bg-slate-50 p-3 text-xs leading-7 text-slate-700">
              {summary}
            </pre>
            <div className="flex flex-wrap gap-1.5">
              {entry.confidence !== null && (
                <Badge tone={entry.confidence < 0.7 ? 'amber' : 'emerald'}>
                  اطمینان {toFaDigits(Math.round(entry.confidence * 100))}٪
                </Badge>
              )}
              {entry.unclear.map((item) => (
                <Badge key={item} tone="amber">
                  {item}
                </Badge>
              ))}
            </div>
            <div className="flex flex-wrap gap-2">
              {(entry.kind === 'sale' || entry.kind === null) && (
                <Button onClick={() => goSale(entry)}>باز کردن فرم فروش</Button>
              )}
              {(entry.kind === 'payment' || entry.kind === null) && (
                <Button variant="secondary" onClick={() => goPayment(entry)}>
                  باز کردن فرم پرداخت
                </Button>
              )}
              <Button variant="secondary" onClick={() => copy('quick', summary)}>
                {copied === 'quick' ? <ClipboardCheck size={15} /> : <Clipboard size={15} />}
                کپی
              </Button>
            </div>
            {!entry.amount && !entry.items.some((item) => item.unitPrice) && (
              <p className="rounded-lg bg-amber-50 p-2.5 text-[11px] leading-5 text-amber-800">
                مبلغ روشن نبود؛ در فرم باز شده آن را کامل کنید. برنامه هیچ مبلغی را حدس نزده است.
              </p>
            )}
          </div>
        )}
      </Card>
    </div>
  )
}

/* ----------------------------- یادآوری ------------------------------- */

function ReminderTab({
  profile,
  copy,
  copied,
}: {
  profile: AiProfile | null | undefined
  copy: (key: string, text: string) => void
  copied: string
}) {
  const settings = useAppSettings()
  const overdue = useLiveQuery(() => getOverdueCustomers(), []) as OverdueCustomer[] | undefined
  const [target, setTarget] = useState<OverdueCustomer | null>(null)
  const [message, setMessage] = useState('')
  const [usedAi, setUsedAi] = useState(false)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)

  const generate = async (customer: OverdueCustomer) => {
    setTarget(customer)
    setMessage('')
    setNote('')
    setBusy(true)
    try {
      const result = await generateReminderMessage(profile ?? null, customer)
      setMessage(result.text)
      setUsedAi(result.usedAi)
      if (result.error) setNote(`متن محلی استفاده شد؛ خطای سرویس: ${result.error}`)
    } finally {
      setBusy(false)
    }
  }

  if (!overdue) return <LoadingBlock />

  return (
    <>
      <Card className="overflow-hidden">
        <div className="border-b border-slate-100 px-4 py-3">
          <h2 className="text-sm font-bold text-slate-800">اقساط معوق</h2>
          <p className="mt-0.5 text-[11px] text-slate-400">
            محاسبه با کد و از سررسیدهای پایگاه داده؛ هوش مصنوعی فقط متن پیام را می‌نویسد. ارسال خودکار
            وجود ندارد.
          </p>
        </div>
        {overdue.length === 0 ? (
          <EmptyState icon={CalendarClock} title="قسط معوقی نیست" description="همه اقساط سررسیدشده تسویه شده‌اند." />
        ) : (
          <ul className="divide-y divide-slate-100">
            {overdue.map((customer) => (
              <li key={customer.customerId} className="flex flex-wrap items-center gap-3 p-4">
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium text-slate-800">{customer.name}</p>
                  <p className="mt-0.5 text-[11px] text-slate-400">
                    {toFaDigits(customer.daysOverdue)} روز تأخیر · سررسید{' '}
                    {formatJalali(customer.dueDate, 'long')} · فاکتور {customer.invoiceNos.join('، ')}
                  </p>
                </div>
                <span className="text-sm font-bold text-rose-700">
                  {formatMoney(customer.amount, settings.currency)}
                </span>
                <Button size="sm" variant="secondary" onClick={() => void generate(customer)}>
                  تولید پیام
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Modal
        open={!!target}
        onClose={() => setTarget(null)}
        title={`پیام یادآوری برای ${target?.name ?? ''}`}
        footer={
          <>
            <Button variant="secondary" onClick={() => setTarget(null)}>
              بستن
            </Button>
            <Button onClick={() => void copy('reminder', message)} disabled={!message}>
              {copied === 'reminder' ? <ClipboardCheck size={15} /> : <Clipboard size={15} />}
              {copied === 'reminder' ? 'کپی شد' : 'کپی متن'}
            </Button>
          </>
        }
      >
        {busy ? (
          <div className="flex items-center justify-center gap-2 py-10 text-sm text-slate-400">
            <Loader2 size={16} className="animate-spin" />
            در حال نوشتن پیام…
          </div>
        ) : (
          <div className="space-y-2">
            <p className="text-[11px] text-slate-400">
              {usedAi ? 'متن با هوش مصنوعی از داده همین مشتری نوشته شد.' : 'متن محلی استفاده شد.'}
            </p>
            {note && <p className="rounded-lg bg-amber-50 p-2 text-[11px] text-amber-800">{note}</p>}
            <Textarea value={message} onChange={(event) => setMessage(event.target.value)} rows={8} />
          </div>
        )}
      </Modal>
    </>
  )
}

/* --------------------------- خلاصه ماهانه ---------------------------- */

function SummaryTab({
  profile,
  copy,
  copied,
}: {
  profile: AiProfile | null | undefined
  copy: (key: string, text: string) => void
  copied: string
}) {
  const settings = useAppSettings()
  const data = useLiveQuery(() => buildMonthlySummary(0), [])
  const [text, setText] = useState('')
  const [usedAi, setUsedAi] = useState(false)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)

  const generate = async () => {
    setBusy(true)
    setNote('')
    try {
      const result = await generateMonthlySummary(profile ?? null, 0)
      setText(result.text)
      setUsedAi(result.usedAi)
      if (result.error) setNote(`متن محلی استفاده شد؛ خطای سرویس: ${result.error}`)
    } finally {
      setBusy(false)
    }
  }

  const local = async () => {
    setBusy(true)
    setText(await localMonthlySummaryText(0))
    setUsedAi(false)
    setBusy(false)
  }

  if (!data) return <LoadingBlock />

  const change = data.changePercent
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card className="p-4">
        <h2 className="mb-1 text-sm font-bold text-slate-800">خلاصه {data.rangeLabel}</h2>
        <p className="mb-3 text-[11px] text-slate-400">همه اعداد از پایگاه داده محاسبه شده‌اند.</p>
        <div className="grid grid-cols-2 gap-2">
          <Metric label="فروش" value={formatMoney(data.current.salesTotal, settings.currency)} />
          <Metric label="کمیسیون" value={formatMoney(data.current.commissionTotal, settings.currency)} />
          <Metric label="وصولی" value={formatMoney(data.current.paymentsTotal, settings.currency)} />
          <Metric label="تعداد فاکتور" value={formatNumber(data.current.salesCount)} />
        </div>
        <div className="mt-2 flex items-center gap-2 rounded-xl bg-slate-50 p-3 text-xs">
          {change === null ? (
            <span className="text-slate-500">مقایسه با ماه قبل ممکن نیست</span>
          ) : change >= 0 ? (
            <span className="flex items-center gap-1 text-emerald-700">
              <TrendingUp size={15} />
              {toFaDigits(Math.abs(change))}٪ بیشتر از ماه قبل
            </span>
          ) : (
            <span className="flex items-center gap-1 text-rose-700">
              <TrendingDown size={15} />
              {toFaDigits(Math.abs(change))}٪ کمتر از ماه قبل
            </span>
          )}
        </div>
        <div className="mt-3">
          <p className="mb-1 text-xs font-medium text-slate-600">بیشترین بدهکاران</p>
          {data.topDebtors.length === 0 ? (
            <p className="text-[11px] text-slate-400">بدهکاری نیست.</p>
          ) : (
            <ul className="space-y-1 text-[11px] text-slate-600">
              {data.topDebtors.slice(0, 5).map((debtor) => (
                <li key={debtor.id} className="flex justify-between">
                  <span>{debtor.name}</span>
                  <span className="font-bold">{formatMoney(debtor.balance, settings.currency)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <p className="mt-3 text-[11px] text-slate-500">
          اقساط معوق: {toFaDigits(data.overdueDues.count)} قسط ·{' '}
          {formatMoney(data.overdueDues.amount, settings.currency)}
        </p>
      </Card>

      <Card className="p-4">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-bold text-slate-800">متن خلاصه</h2>
          <div className="flex gap-1.5">
            <Button size="sm" onClick={() => void generate()} disabled={busy}>
              {busy ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />}
              تولید متن
            </Button>
            <Button size="sm" variant="secondary" onClick={() => void local()} disabled={busy}>
              متن محلی
            </Button>
          </div>
        </div>
        {note && <p className="mb-2 rounded-lg bg-amber-50 p-2 text-[11px] text-amber-800">{note}</p>}
        {text ? (
          <>
            <p className="mb-1 text-[11px] text-slate-400">
              {usedAi ? 'تولیدشده با هوش مصنوعی از داده تأییدشده' : 'متن محلی بدون هوش مصنوعی'}
            </p>
            <pre className="whitespace-pre-wrap rounded-xl bg-slate-50 p-3 text-xs leading-7 text-slate-700">
              {text}
            </pre>
            <Button size="sm" variant="secondary" className="mt-2" onClick={() => void copy('summary', text)}>
              {copied === 'summary' ? <ClipboardCheck size={14} /> : <Clipboard size={14} />}
              {copied === 'summary' ? 'کپی شد' : 'کپی متن'}
            </Button>
          </>
        ) : (
          <EmptyState
            icon={Sparkles}
            title="متن خلاصه ساخته نشده"
            description="با دکمه تولید متن، خلاصه ماه جاری نوشته می‌شود."
          />
        )}
      </Card>
    </div>
  )
}

/* ---------------------------- موارد مشکوک ---------------------------- */

function AnomaliesTab() {
  const settings = useAppSettings()
  const sales = useLiveQuery(() => db.sales.filter((sale) => !sale.deletedAt).toArray(), [])
  const payments = useLiveQuery(() => db.payments.filter((payment) => !payment.deletedAt).toArray(), [])
  const customers = useLiveQuery(() => db.customers.filter((customer) => !customer.deletedAt).toArray(), [])
  const anomalies = useMemo(
    () => detectAnomalies({ sales: sales ?? [], payments: payments ?? [], customers: customers ?? [] }),
    [sales, payments, customers],
  )

  if (!sales || !payments || !customers) return <LoadingBlock />

  if (anomalies.length === 0) {
    return (
      <Card>
        <EmptyState
          icon={AlertTriangle}
          title="مورد مشکوکی پیدا نشد"
          description="بررسی پرداخت بیش از بدهی، ثبت تکراری و مبلغ غیرعادی با کد انجام شد."
        />
      </Card>
    )
  }

  return (
    <Card className="overflow-hidden">
      <div className="border-b border-slate-100 px-4 py-3">
        <h2 className="text-sm font-bold text-slate-800">موارد نیازمند بررسی</h2>
        <p className="mt-0.5 text-[11px] text-slate-400">
          این بررسی‌ها با کد معمولی انجام شده و به هوش مصنوعی وابسته نیست.
        </p>
      </div>
      <ul className="divide-y divide-slate-100">
        {anomalies.map((anomaly, index) => (
          <li key={`${anomaly.kind}-${index}`} className="flex flex-wrap items-start gap-3 p-4">
            <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-amber-50 text-amber-700">
              <AlertTriangle size={15} />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium text-slate-800">{anomaly.title}</p>
              <p className="mt-0.5 text-[11px] leading-5 text-slate-500">{anomaly.detail}</p>
            </div>
            {anomaly.amount && (
              <span className="text-xs font-bold text-slate-700">
                {formatMoney(anomaly.amount, settings.currency)}
              </span>
            )}
            {anomaly.link && (
              <Link to={anomaly.link} className="text-xs font-medium text-brand-700 hover:underline">
                مشاهده
              </Link>
            )}
          </li>
        ))}
      </ul>
    </Card>
  )
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl bg-slate-50 p-3">
      <p className="text-[11px] text-slate-400">{label}</p>
      <p className="mt-1 text-sm font-bold text-slate-800">{value}</p>
    </div>
  )
}
