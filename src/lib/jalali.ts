import { toFaDigits, toEnDigits } from './format'

export interface JDate {
  jy: number
  jm: number
  jd: number
}

const BREAKS = [
  -61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210, 1635, 2060, 2097, 2192, 2262, 2324, 2394,
  2456, 3178,
]

export const JALALI_MONTHS = [
  'فروردین',
  'اردیبهشت',
  'خرداد',
  'تیر',
  'مرداد',
  'شهریور',
  'مهر',
  'آبان',
  'آذر',
  'دی',
  'بهمن',
  'اسفند',
]

export const WEEK_DAYS = ['یکشنبه', 'دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه', 'شنبه']

const div = (a: number, b: number) => Math.trunc(a / b)
const mod = (a: number, b: number) => a - Math.trunc(a / b) * b

interface JalCal {
  leap: number
  gy: number
  march: number
}

function jalCal(jy: number): JalCal {
  const bl = BREAKS.length
  const gy = jy + 621
  if (jy < BREAKS[0] || jy >= BREAKS[bl - 1]) {
    throw new Error(`سال شمسی نامعتبر است: ${jy}`)
  }

  let leapJ = -14
  let jp = BREAKS[0]
  let jump = 0
  for (let i = 1; i < bl; i++) {
    const jm = BREAKS[i]
    jump = jm - jp
    if (jy < jm) break
    leapJ += div(jump, 33) * 8 + div(mod(jump, 33), 4)
    jp = jm
  }

  let n = jy - jp
  leapJ += div(n, 33) * 8 + div(mod(n, 33) + 3, 4)
  if (mod(jump, 33) === 4 && jump - n === 4) leapJ += 1

  const leapG = div(gy, 4) - div((div(gy, 100) + 1) * 3, 4) - 150
  const march = 20 + leapJ - leapG

  if (jump - n < 6) n = n - jump + div(jump + 4, 33) * 33
  let leap = mod(mod(n + 1, 33) - 1, 4)
  if (leap === -1) leap = 4

  return { leap, gy, march }
}

/** شماره روز جولیَن از تاریخ میلادی */
function g2d(gy: number, gm: number, gd: number): number {
  let d =
    div((gy + div(gm - 8, 6) + 100100) * 1461, 4) +
    div(153 * mod(gm + 9, 12) + 2, 5) +
    gd -
    34840408
  d = d - div(div(gy + 100100 + div(gm - 8, 6), 100) * 3, 4) + 752
  return d
}

/** تاریخ میلادی از شماره روز جولیَن */
function d2g(jdn: number): { gy: number; gm: number; gd: number } {
  let j = 4 * jdn + 139361631
  j = j + div(div(4 * jdn + 183187720, 146097) * 3, 4) * 4 - 3908
  const i = div(mod(j, 1461), 4) * 5 + 308
  const gd = div(mod(i, 153), 5) + 1
  const gm = mod(div(i, 153), 12) + 1
  const gy = div(j, 1461) - 100100 + div(8 - gm, 6)
  return { gy, gm, gd }
}

function j2d(jy: number, jm: number, jd: number): number {
  const r = jalCal(jy)
  return g2d(r.gy, 3, r.march) + (jm - 1) * 31 - div(jm, 7) * (jm - 7) + jd - 1
}

function d2j(jdn: number): JDate {
  const gy = d2g(jdn).gy
  let jy = gy - 621
  const r = jalCal(jy)
  const jdn1f = g2d(gy, 3, r.march)
  let k = jdn - jdn1f
  let jm: number
  let jd: number

  if (k >= 0) {
    if (k <= 185) {
      jm = 1 + div(k, 31)
      jd = mod(k, 31) + 1
      return { jy, jm, jd }
    }
    k -= 186
  } else {
    jy -= 1
    k += 179
    if (r.leap === 1) k += 1
  }

  jm = 7 + div(k, 30)
  jd = mod(k, 30) + 1
  return { jy, jm, jd }
}

export function isLeapJalaliYear(jy: number): boolean {
  return jalCal(jy).leap === 0
}

export function jalaliMonthLength(jy: number, jm: number): number {
  if (jm <= 6) return 31
  if (jm <= 11) return 30
  return isLeapJalaliYear(jy) ? 30 : 29
}

export function toJalali(date: Date): JDate {
  return d2j(g2d(date.getFullYear(), date.getMonth() + 1, date.getDate()))
}

export function toGregorian(jy: number, jm: number, jd: number): { gy: number; gm: number; gd: number } {
  return d2g(j2d(jy, jm, jd))
}

export function msToJalali(ms: number): JDate {
  return toJalali(new Date(ms))
}

export function jalaliToMs(
  jy: number,
  jm: number,
  jd: number,
  hour = 0,
  minute = 0,
): number {
  const { gy, gm, gd } = toGregorian(jy, jm, jd)
  return new Date(gy, gm - 1, gd, hour, minute, 0, 0).getTime()
}

const pad2 = (n: number) => String(n).padStart(2, '0')

/** ورودی استاندارد تاریخ برای فیلدها: 1403/05/12 */
export function jalaliInputValue(ms: number): string {
  const { jy, jm, jd } = msToJalali(ms)
  return `${jy}/${pad2(jm)}/${pad2(jd)}`
}

/** خواندن تاریخ شمسی نوشته‌شده توسط کاربر */
export function parseJalali(text: string): JDate | null {
  if (!text) return null
  const normalized = toEnDigits(text).trim()
  const match = normalized.match(/^(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})$/)
  if (!match) return null
  const jy = Number(match[1])
  const jm = Number(match[2])
  const jd = Number(match[3])
  if (jy < 1000 || jy > 1700) return null
  if (jm < 1 || jm > 12) return null
  if (jd < 1 || jd > jalaliMonthLength(jy, jm)) return null
  return { jy, jm, jd }
}

export function formatJalali(
  ms: number,
  style: 'short' | 'long' | 'datetime' | 'time' = 'short',
): string {
  if (!Number.isFinite(ms)) return '—'
  const { jy, jm, jd } = msToJalali(ms)
  const date = new Date(ms)
  const time = `${pad2(date.getHours())}:${pad2(date.getMinutes())}`
  if (style === 'time') return toFaDigits(time)
  if (style === 'long') return `${toFaDigits(jd)} ${JALALI_MONTHS[jm - 1]} ${toFaDigits(jy)}`
  if (style === 'datetime') {
    return `${toFaDigits(`${jy}/${pad2(jm)}/${pad2(jd)}`)} — ${toFaDigits(time)}`
  }
  return toFaDigits(`${jy}/${pad2(jm)}/${pad2(jd)}`)
}

export function weekdayLabel(ms: number): string {
  return WEEK_DAYS[new Date(ms).getDay()]
}

export function startOfDay(ms: number): number {
  const d = new Date(ms)
  d.setHours(0, 0, 0, 0)
  return d.getTime()
}

export function endOfDay(ms: number): number {
  const d = new Date(ms)
  d.setHours(23, 59, 59, 999)
  return d.getTime()
}

export function jalaliMonthRange(ms: number): { from: number; to: number } {
  const { jy, jm } = msToJalali(ms)
  return {
    from: jalaliToMs(jy, jm, 1),
    to: endOfDay(jalaliToMs(jy, jm, jalaliMonthLength(jy, jm))),
  }
}

export function jalaliYearRange(ms: number): { from: number; to: number } {
  const { jy } = msToJalali(ms)
  return {
    from: jalaliToMs(jy, 1, 1),
    to: endOfDay(jalaliToMs(jy, 12, jalaliMonthLength(jy, 12))),
  }
}

export function addDays(ms: number, days: number): number {
  return ms + days * 24 * 60 * 60 * 1000
}

/** تاریخ شمسی وارد شده + ساعت وارد شده → تایم‌استمپ */
export function combineJalaliDateTime(dateText: string, timeText: string): number | null {
  const date = parseJalali(dateText)
  if (!date) return null
  const normalizedTime = toEnDigits(timeText || '00:00')
  const timeMatch = normalizedTime.match(/^(\d{1,2}):(\d{1,2})$/)
  const hour = timeMatch ? Math.min(23, Number(timeMatch[1])) : 0
  const minute = timeMatch ? Math.min(59, Number(timeMatch[2])) : 0
  return jalaliToMs(date.jy, date.jm, date.jd, hour, minute)
}

export function splitDateTime(ms: number): { date: string; time: string } {
  const d = new Date(ms)
  return {
    date: jalaliInputValue(ms),
    time: `${pad2(d.getHours())}:${pad2(d.getMinutes())}`,
  }
}

/** برچسب کوتاه شمسی برای محور نمودار: 05/12 */
export function shortJalali(ms: number): string {
  const { jm, jd } = msToJalali(ms)
  return toFaDigits(`${pad2(jm)}/${pad2(jd)}`)
}
