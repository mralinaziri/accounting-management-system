import { useState } from 'react'
import { Lock, Store } from 'lucide-react'
import type { AppSettings } from '../db/types'
import { hashPin, normalizePin } from '../lib/pin'
import { formatJalali } from '../lib/jalali'
import { Button, Field, Input } from '../components/ui'

export default function LockScreen({
  settings,
  onUnlocked,
}: {
  settings: AppSettings
  onUnlocked: () => void
}) {
  const [pin, setPin] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    setError('')
    const normalized = normalizePin(pin)
    if (!normalized) {
      setError('رمز ورود را وارد کنید')
      return
    }
    setBusy(true)
    try {
      const hash = await hashPin(normalized)
      if (hash === settings.pinHash) {
        onUnlocked()
      } else {
        setError('رمز ورود اشتباه است')
        setPin('')
      }
    } catch {
      setError('بررسی رمز ممکن نشد؛ دوباره تلاش کنید')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas px-4">
      <form onSubmit={submit} className="w-full max-w-sm">
        <div className="card p-6 text-center">
          <span className="mx-auto grid h-14 w-14 place-items-center rounded-2xl bg-brand-700 text-white">
            <Lock size={24} />
          </span>
          <h1 className="mt-4 flex items-center justify-center gap-1.5 text-lg font-bold text-slate-900">
            <Store size={17} className="text-slate-400" />
            {settings.storeName}
          </h1>
          <p className="mt-1 text-xs text-slate-400">{formatJalali(Date.now(), 'long')}</p>

          <div className="mt-5 text-right">
            <Field label="رمز ورود (PIN)">
              <Input
                type="password"
                inputMode="numeric"
                dir="ltr"
                className="text-center tnum"
                value={pin}
                onChange={(event) => setPin(event.target.value)}
                autoFocus
              />
            </Field>
          </div>

          {error && <p className="mt-2 text-sm text-rose-600">{error}</p>}

          <Button type="submit" className="mt-4 w-full" size="lg" disabled={busy}>
            {busy ? 'در حال بررسی…' : 'باز کردن دفتر'}
          </Button>
          <p className="mt-4 text-[11px] leading-5 text-slate-400">
            این رمز فقط روی همین دستگاه بررسی می‌شود و داده‌ها آفلاین می‌مانند.
          </p>
        </div>
      </form>
    </div>
  )
}
