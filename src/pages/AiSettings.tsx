import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useLiveQuery } from 'dexie-react-hooks'
import {
  Activity,
  ArrowRight,
  CheckCircle2,
  KeyRound,
  Plus,
  Save,
  Sparkles,
  Trash2,
  XCircle,
} from 'lucide-react'
import { db } from '../db/db'
import type { AiProfile } from '../db/types'
import { formatJalali } from '../lib/jalali'
import { formatNumber, toFaDigits } from '../lib/format'
import {
  describeAiError,
  testAiConnection,
  type ConnectionTestResult,
} from '../lib/ai/client'
import {
  deleteAiProfile,
  listAiProfiles,
  makeProfileActive,
  maskApiKey,
  saveAiProfile,
} from '../lib/ai/profiles'
import { AI_KIND_LABELS, recordAiRequest } from '../lib/ai/usage'
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  Field,
  Input,
  LoadingBlock,
  PageHeader,
} from '../components/ui'

interface Draft {
  id?: number
  name: string
  baseUrl: string
  model: string
  visionModel: string
  apiKey: string
  active: boolean
}

const EMPTY_DRAFT: Draft = {
  name: '',
  baseUrl: 'https://api.openai.com/v1',
  model: '',
  visionModel: '',
  apiKey: '',
  active: true,
}

export default function AiSettings() {
  const profiles = useLiveQuery(() => listAiProfiles(), [])
  const logs = useLiveQuery(() => db.aiRequests.orderBy('createdAt').reverse().limit(80).toArray(), [])
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT)
  const [busy, setBusy] = useState(false)
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState<ConnectionTestResult | null>(null)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [deleteTarget, setDeleteTarget] = useState<AiProfile | null>(null)
  const [clearOpen, setClearOpen] = useState(false)

  const selected = profiles?.find((profile) => profile.id === draft.id)

  const stats = useMemo(() => {
    const rows = logs ?? []
    return {
      requests: rows.length,
      tokens: rows.reduce((sum, row) => sum + row.tokens, 0),
      prompt: rows.reduce((sum, row) => sum + row.promptTokens, 0),
      completion: rows.reduce((sum, row) => sum + row.completionTokens, 0),
      errors: rows.filter((row) => row.status === 'error').length,
    }
  }, [logs])

  const selectProfile = (profile: AiProfile) => {
    setDraft({
      id: profile.id,
      name: profile.name,
      baseUrl: profile.baseUrl,
      model: profile.model,
      visionModel: profile.visionModel,
      apiKey: '',
      active: profile.active,
    })
    setTestResult(null)
    setError('')
    setNotice('')
  }

  const newProfile = () => {
    setDraft({ ...EMPTY_DRAFT, active: !(profiles ?? []).some((item) => item.active) })
    setTestResult(null)
    setError('')
    setNotice('')
  }

  const save = async () => {
    setError('')
    if (!draft.baseUrl.trim()) {
      setError('آدرس سرویس (Base URL) را وارد کنید')
      return
    }
    if (!draft.model.trim()) {
      setError('نام مدل را وارد کنید')
      return
    }
    setBusy(true)
    try {
      const id = await saveAiProfile({ ...draft, active: draft.active || !profiles?.length })
      setDraft((current) => ({ ...current, id, apiKey: '' }))
      setNotice('پروفایل ذخیره شد. کلید API فقط به‌صورت پوشانده نمایش داده می‌شود و در پشتیبان و لاگ نیست.')
      setTestResult(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'ذخیره پروفایل انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  const test = async () => {
    setError('')
    setTestResult(null)
    const testProfile: AiProfile = {
      id: draft.id,
      name: draft.name || 'تست',
      baseUrl: draft.baseUrl,
      model: draft.model,
      visionModel: draft.visionModel,
      apiKey: draft.apiKey.trim() || selected?.apiKey || '',
      active: true,
      createdAt: Date.now(),
      updatedAt: Date.now(),
    }
    setTesting(true)
    const started = Date.now()
    try {
      const result = await testAiConnection(testProfile)
      setTestResult(result)
      await recordAiRequest({
        kind: 'test',
        profile: testProfile,
        model: testProfile.model,
        status: result.ok ? 'success' : 'error',
        errorCode: result.ok ? undefined : result.code,
        durationMs: Date.now() - started,
      })
    } catch (err) {
      setTestResult({ ok: false, code: 'badResponse', message: describeAiError(err) })
    } finally {
      setTesting(false)
    }
  }

  const remove = async () => {
    if (!deleteTarget?.id) return
    setBusy(true)
    try {
      await deleteAiProfile(deleteTarget.id)
      if (draft.id === deleteTarget.id) newProfile()
      setDeleteTarget(null)
    } finally {
      setBusy(false)
    }
  }

  const activate = async (id: number) => {
    await makeProfileActive(id)
    setDraft((current) => (current.id === id ? { ...current, active: true } : current))
  }

  if (!profiles) {
    return (
      <>
        <PageHeader title="تنظیمات هوش مصنوعی" />
        <LoadingBlock />
      </>
    )
  }

  return (
    <>
      <PageHeader
        title="تنظیمات هوش مصنوعی"
        description="اتصال سازگار با OpenAI برای خواندن عکس و دستیار — اختیاری؛ برنامه بدون آن هم کار می‌کند."
        actions={
          <Link
            to="/settings"
            className="inline-flex h-11 items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 text-sm text-slate-700 hover:bg-slate-50"
          >
            <ArrowRight size={16} />
            بازگشت به تنظیمات
          </Link>
        }
      />

      <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs leading-6 text-amber-800">
        <p className="mb-1 flex items-center gap-1.5 font-bold">
          <Sparkles size={14} />
          هشدار حریم خصوصی
        </p>
        عکس صفحات دفتر و رسیدها، متن سؤال‌ها و خلاصه‌های مالی برای پردازش به سرویس بیرونی انتخاب‌شده
        فرستاده می‌شوند. اگر سرویس ابری است، اطلاعات از این دستگاه خارج می‌شود. برای داده‌های حساس از
        مدل محلی استفاده کنید. کلید API فقط برای تماس با همان سرویس استفاده می‌شود، در فایل پشتیبان و
        خروجی‌ها قرار نمی‌گیرد و در لاگ درخواست‌ها ثبت نمی‌شود.
      </div>

      {notice && (
        <div className="mb-3 rounded-xl bg-emerald-50 px-4 py-2.5 text-sm text-emerald-700">{notice}</div>
      )}
      {error && (
        <div className="mb-3 rounded-xl bg-rose-50 px-4 py-2.5 text-sm text-rose-700">{error}</div>
      )}

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="space-y-3 p-4 lg:col-span-2">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-bold text-slate-800">
              {draft.id ? 'ویرایش پروفایل' : 'پروفایل جدید'}
            </h2>
            <Button variant="secondary" size="sm" onClick={newProfile}>
              <Plus size={14} />
              پروفایل جدید
            </Button>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="نام پروفایل">
              <Input
                value={draft.name}
                onChange={(event) => setDraft({ ...draft, name: event.target.value })}
                placeholder="مثلاً OpenAI یا مدل محلی"
              />
            </Field>
            <Field
              label="Base URL"
              hint="آدرس سازگار OpenAI؛ معمولاً به /v1 ختم می‌شود یا مسیر کامل chat/completions."
            >
              <Input
                dir="ltr"
                className="text-left"
                value={draft.baseUrl}
                onChange={(event) => setDraft({ ...draft, baseUrl: event.target.value })}
                placeholder="https://api.openai.com/v1"
              />
            </Field>
          </div>

          <Field
            label="کلید API"
            hint={
              selected?.apiKey
                ? `کلید ذخیره‌شده: ${maskApiKey(selected.apiKey)} — برای تغییر، کلید جدید وارد کنید؛ خالی بماند کلید فعلی حفظ می‌شود.`
                : 'برای سرویس‌های محلی می‌تواند خالی باشد. کلید هرگز در پشتیبان و لاگ ذخیره نمی‌شود.'
            }
          >
            <div className="relative">
              <KeyRound className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <Input
                type="password"
                dir="ltr"
                className="pr-9 text-left"
                value={draft.apiKey}
                onChange={(event) => setDraft({ ...draft, apiKey: event.target.value })}
                placeholder={selected?.apiKey ? maskApiKey(selected.apiKey) : 'sk-...'}
                autoComplete="off"
              />
            </div>
          </Field>

          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="نام مدل اصلی *">
              <Input
                dir="ltr"
                className="text-left"
                value={draft.model}
                onChange={(event) => setDraft({ ...draft, model: event.target.value })}
                placeholder="gpt-4o-mini"
              />
            </Field>
            <Field label="مدل خواندن عکس (اختیاری)" hint="خالی بماند از مدل اصلی استفاده می‌شود.">
              <Input
                dir="ltr"
                className="text-left"
                value={draft.visionModel}
                onChange={(event) => setDraft({ ...draft, visionModel: event.target.value })}
                placeholder="gpt-4o"
              />
            </Field>
          </div>

          <label className="flex items-center gap-2 text-sm text-slate-600">
            <input
              type="checkbox"
              checked={draft.active}
              onChange={(event) => setDraft({ ...draft, active: event.target.checked })}
              className="h-4 w-4 rounded border-slate-300"
            />
            این پروفایل فعال باشد
          </label>

          {testResult && (
            <div
              className={`flex items-start gap-2 rounded-xl p-3 text-xs leading-6 ${
                testResult.ok
                  ? 'bg-emerald-50 text-emerald-800'
                  : 'bg-rose-50 text-rose-700'
              }`}
            >
              {testResult.ok ? (
                <CheckCircle2 size={16} className="mt-0.5 shrink-0" />
              ) : (
                <XCircle size={16} className="mt-0.5 shrink-0" />
              )}
              <span>{testResult.message}</span>
            </div>
          )}

          <div className="flex flex-wrap gap-2 pt-1">
            <Button onClick={save} disabled={busy}>
              <Save size={16} />
              {busy ? 'در حال ذخیره…' : 'ذخیره پروفایل'}
            </Button>
            <Button variant="secondary" onClick={test} disabled={testing || busy}>
              <Activity size={16} />
              {testing ? 'در حال تست…' : 'تست اتصال'}
            </Button>
          </div>
          <p className="text-[11px] leading-5 text-slate-400">
            تست اتصال یک درخواست کوتاه متنی و یک تصویر ۱×۱ می‌فرستد تا کلید، وجود مدل و پشتیبانی از
            عکس بررسی شود. ممکن است در سرویس شما هزینه ناچیزی ایجاد کند.
          </p>
        </Card>

        <Card className="p-4">
          <h2 className="mb-3 text-sm font-bold text-slate-800">پروفایل‌های ذخیره‌شده</h2>
          {profiles.length === 0 ? (
            <p className="rounded-xl bg-slate-50 p-3 text-xs leading-6 text-slate-500">
              هنوز پروفایلی نساخته‌اید. می‌توانید چند پروفایل بسازید و یکی را فعال کنید.
            </p>
          ) : (
            <ul className="space-y-2">
              {profiles.map((profile) => (
                <li
                  key={profile.id}
                  className={`rounded-xl border p-3 ${
                    profile.active ? 'border-brand-300 bg-brand-50/50' : 'border-slate-200'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-slate-800">
                        {profile.name}
                        {profile.active && (
                          <span className="mr-1">
                            <Badge tone="brand">فعال</Badge>
                          </span>
                        )}
                      </p>
                      <p className="mt-0.5 truncate text-[11px] text-slate-400" dir="ltr">
                        {profile.model} · {profile.baseUrl}
                      </p>
                      {profile.apiKey && (
                        <p className="mt-0.5 text-[11px] text-slate-400" dir="ltr">
                          کلید: {maskApiKey(profile.apiKey)}
                        </p>
                      )}
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      <button
                        type="button"
                        onClick={() => selectProfile(profile)}
                        className="rounded-lg px-2 py-1 text-xs font-medium text-brand-700 hover:bg-brand-100"
                      >
                        ویرایش
                      </button>
                      <button
                        type="button"
                        onClick={() => setDeleteTarget(profile)}
                        className="grid h-7 w-7 place-items-center rounded-lg text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                        aria-label="حذف پروفایل"
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  </div>
                  {!profile.active && (
                    <button
                      type="button"
                      onClick={() => void activate(profile.id!)}
                      className="mt-2 text-[11px] font-medium text-brand-700 hover:underline"
                    >
                      فعال کردن این پروفایل
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <Card className="mt-4 overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
          <div>
            <h2 className="text-sm font-bold text-slate-800">مصرف و تاریخچه درخواست‌ها</h2>
            <p className="mt-0.5 text-[11px] text-slate-400">
              کلید API در این جدول ذخیره نمی‌شود؛ فقط نوع، وضعیت، توکن و زمان.
            </p>
          </div>
          <Button variant="secondary" size="sm" onClick={() => setClearOpen(true)} disabled={!logs?.length}>
            پاک کردن تاریخچه
          </Button>
        </div>

        <div className="grid grid-cols-2 gap-3 p-4 lg:grid-cols-4">
          <div className="rounded-xl bg-slate-50 p-3">
            <p className="text-xs text-slate-400">تعداد درخواست</p>
            <p className="mt-1 text-lg font-bold">{formatNumber(stats.requests)}</p>
          </div>
          <div className="rounded-xl bg-slate-50 p-3">
            <p className="text-xs text-slate-400">کل توکن</p>
            <p className="mt-1 text-lg font-bold">{toFaDigits(stats.tokens)}</p>
          </div>
          <div className="rounded-xl bg-slate-50 p-3">
            <p className="text-xs text-slate-400">توکن ورودی / خروجی</p>
            <p className="mt-1 text-sm font-bold">
              {toFaDigits(stats.prompt)} / {toFaDigits(stats.completion)}
            </p>
          </div>
          <div className="rounded-xl bg-slate-50 p-3">
            <p className="text-xs text-slate-400">خطاها</p>
            <p className="mt-1 text-lg font-bold text-rose-600">{formatNumber(stats.errors)}</p>
          </div>
        </div>

        {logs?.length ? (
          <div className="scroll-x border-t border-slate-100">
            <table className="w-full min-w-[720px] border-collapse">
              <thead className="bg-slate-50">
                <tr>
                  <th className="table-head">زمان</th>
                  <th className="table-head">نوع</th>
                  <th className="table-head">پروفایل</th>
                  <th className="table-head">مدل</th>
                  <th className="table-head">وضعیت</th>
                  <th className="table-head">توکن</th>
                  <th className="table-head">مدت</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {logs.map((row) => (
                  <tr key={row.id}>
                    <td className="table-cell">{formatJalali(row.createdAt, 'datetime')}</td>
                    <td className="table-cell">{AI_KIND_LABELS[row.kind]}</td>
                    <td className="table-cell text-slate-500">{row.profileName || '—'}</td>
                    <td className="table-cell text-slate-500" dir="ltr">
                      {row.model}
                    </td>
                    <td className="table-cell">
                      {row.status === 'success' ? (
                        <Badge tone="emerald">موفق</Badge>
                      ) : (
                        <Badge tone="rose">{row.errorCode ?? 'خطا'}</Badge>
                      )}
                    </td>
                    <td className="table-cell">{formatNumber(row.tokens)}</td>
                    <td className="table-cell text-slate-400">{formatNumber(row.durationMs)} ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="px-4 py-8 text-center text-sm text-slate-400">هنوز درخواستی ثبت نشده است.</p>
        )}
      </Card>

      <ConfirmDialog
        open={!!deleteTarget}
        title="حذف پروفایل هوش مصنوعی"
        message={`پروفایل «${deleteTarget?.name ?? ''}» و کلید ذخیره‌شده آن حذف شود؟ داده‌های حسابداری دست‌نخورده می‌مانند.`}
        confirmLabel="حذف پروفایل"
        busy={busy}
        onConfirm={remove}
        onClose={() => setDeleteTarget(null)}
      />

      <ConfirmDialog
        open={clearOpen}
        title="پاک کردن تاریخچه هوش مصنوعی"
        message="تاریخچه درخواست‌ها و شمارنده مصرف پاک شود؟ این کار روی داده‌های حسابداری اثری ندارد."
        confirmLabel="پاک کردن"
        busy={busy}
        onConfirm={async () => {
          await db.aiRequests.clear()
          setClearOpen(false)
        }}
        onClose={() => setClearOpen(false)}
      />
    </>
  )
}
