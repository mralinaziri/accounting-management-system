import { useMemo } from 'react'
import { Input } from './ui'
import {
  addDays,
  endOfDay,
  formatJalali,
  jalaliMonthRange,
  jalaliToMs,
  jalaliYearRange,
  msToJalali,
  parseJalali,
  startOfDay,
} from '../lib/jalali'
import { toFaDigits } from '../lib/format'

export interface DateRange {
  from: string
  to: string
}

export const EMPTY_RANGE: DateRange = { from: '', to: '' }

export function rangeToMs(range: DateRange): { start?: number; end?: number; invalid: boolean } {
  const from = range.from ? parseJalali(range.from) : null
  const to = range.to ? parseJalali(range.to) : null
  const invalid = (!!range.from && !from) || (!!range.to && !to)
  return {
    start: from ? jalaliToMs(from.jy, from.jm, from.jd, 0, 0) : undefined,
    end: to ? endOfDay(jalaliToMs(to.jy, to.jm, to.jd)) : undefined,
    invalid,
  }
}

export function inRange(value: number, start?: number, end?: number): boolean {
  if (start !== undefined && value < start) return false
  if (end !== undefined && value > end) return false
  return true
}

export function rangeLabel(range: DateRange): string {
  if (!range.from && !range.to) return 'همه تاریخ‌ها'
  if (range.from && range.to) {
    return `${formatJalali(jalaliToMs(parseJalali(range.from)!.jy, parseJalali(range.from)!.jm, parseJalali(range.from)!.jd))} تا ${formatJalali(jalaliToMs(parseJalali(range.to)!.jy, parseJalali(range.to)!.jm, parseJalali(range.to)!.jd))}`
  }
  if (range.from) return `از ${formatJalali(jalaliToMs(parseJalali(range.from)!.jy, parseJalali(range.from)!.jm, parseJalali(range.from)!.jd))}`
  return `تا ${formatJalali(jalaliToMs(parseJalali(range.to)!.jy, parseJalali(range.to)!.jm, parseJalali(range.to)!.jd))}`
}

const pad2 = (n: number) => String(n).padStart(2, '0')

function dateText(ms: number): string {
  const { jy, jm, jd } = msToJalali(ms)
  return `${jy}/${pad2(jm)}/${pad2(jd)}`
}

export function JalaliDateInput({
  value,
  onChange,
  label,
  placeholder = '۱۴۰۳/۰۱/۰۱',
  className,
  invalid = false,
}: {
  value: string
  onChange: (value: string) => void
  label?: string
  placeholder?: string
  className?: string
  invalid?: boolean
}) {
  return (
    <div className={className}>
      {label && <span className="field-label">{label}</span>}
      <Input
        dir="ltr"
        inputMode="numeric"
        className={`text-center tnum ${invalid ? 'border-rose-400 focus:border-rose-500' : ''}`}
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        onBlur={() => {
          const parsed = parseJalali(value)
          if (parsed) onChange(dateText(jalaliToMs(parsed.jy, parsed.jm, parsed.jd)))
        }}
      />
    </div>
  )
}

export function DateRangeFilter({
  range,
  onChange,
  compact = false,
}: {
  range: DateRange
  onChange: (range: DateRange) => void
  compact?: boolean
}) {
  const now = Date.now()
  const presets = useMemo(() => {
    const today = startOfDay(now)
    const month = jalaliMonthRange(now)
    const year = jalaliYearRange(now)
    const prevMonthDate = jalaliToMs(msToJalali(month.from).jy, msToJalali(month.from).jm, 1) - 1
    const prevMonth = jalaliMonthRange(prevMonthDate)
    return [
      { key: 'all', label: 'همه', range: EMPTY_RANGE },
      { key: 'today', label: 'امروز', range: { from: dateText(today), to: dateText(today) } },
      {
        key: 'week',
        label: '۷ روز اخیر',
        range: { from: dateText(addDays(today, -6)), to: dateText(today) },
      },
      {
        key: 'month',
        label: 'این ماه',
        range: { from: dateText(month.from), to: dateText(month.to) },
      },
      {
        key: 'prevMonth',
        label: 'ماه گذشته',
        range: { from: dateText(prevMonth.from), to: dateText(prevMonth.to) },
      },
      { key: 'year', label: 'امسال', range: { from: dateText(year.from), to: dateText(year.to) } },
    ]
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const activeKey = presets.find(
    (preset) => preset.range.from === range.from && preset.range.to === range.to,
  )?.key
  const check = rangeToMs(range)

  return (
    <div className={compact ? '' : 'card p-3'}>
      <div className="flex flex-wrap items-end gap-2">
        <JalaliDateInput
          label="از تاریخ"
          value={range.from}
          onChange={(from) => onChange({ ...range, from })}
          className="w-[122px]"
          invalid={!!range.from && !parseJalali(range.from)}
        />
        <JalaliDateInput
          label="تا تاریخ"
          value={range.to}
          onChange={(to) => onChange({ ...range, to })}
          className="w-[122px]"
          invalid={!!range.to && !parseJalali(range.to)}
        />
        <div className="flex flex-wrap items-center gap-1 pb-0.5">
          {presets.map((preset) => (
            <button
              key={preset.key}
              type="button"
              onClick={() => onChange(preset.range)}
              className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors ${
                activeKey === preset.key
                  ? 'bg-brand-700 text-white'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
              }`}
            >
              {preset.label}
            </button>
          ))}
        </div>
      </div>
      {check.invalid && (
        <p className="mt-2 text-xs text-rose-600">
          تاریخ نامعتبر است. قالب درست: {toFaDigits('1403/05/12')}
        </p>
      )}
      {!check.invalid && (range.from || range.to) && (
        <p className="mt-2 text-xs text-slate-400">
          بازه: {rangeLabel(range)}
        </p>
      )}
    </div>
  )
}
