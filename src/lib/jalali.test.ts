import { describe, expect, it } from 'vitest'
import {
  combineJalaliDateTime,
  formatJalali,
  jalaliMonthLength,
  jalaliToMs,
  parseJalali,
  splitDateTime,
  toGregorian,
  toJalali,
} from './jalali'

describe('تبدیل تاریخ شمسی و میلادی', () => {
  it('۱ فروردین ۱۴۰۳ برابر ۲۰ مارس ۲۰۲۴ است', () => {
    expect(toGregorian(1403, 1, 1)).toEqual({ gy: 2024, gm: 3, gd: 20 })
  })

  it('۳۰ اسفند ۱۴۰۳ (سال کبیسه) برابر ۲۰ مارس ۲۰۲۵ است', () => {
    expect(jalaliMonthLength(1403, 12)).toBe(30)
    expect(toGregorian(1403, 12, 30)).toEqual({ gy: 2025, gm: 3, gd: 20 })
  })

  it('۱ فروردین ۱۴۰۴ برابر ۲۱ مارس ۲۰۲۵ است', () => {
    expect(toGregorian(1404, 1, 1)).toEqual({ gy: 2025, gm: 3, gd: 21 })
  })

  it('طول ماه‌ها درست است', () => {
    expect(jalaliMonthLength(1403, 1)).toBe(31)
    expect(jalaliMonthLength(1403, 6)).toBe(31)
    expect(jalaliMonthLength(1403, 7)).toBe(30)
    expect(jalaliMonthLength(1403, 11)).toBe(30)
    expect(jalaliMonthLength(1402, 12)).toBe(29)
  })

  it('تبدیل رفت و برگشت برای چند تاریخ', () => {
    const dates = [new Date(2024, 2, 20), new Date(2024, 8, 1), new Date(2025, 0, 1), new Date(2026, 10, 30)]
    for (const date of dates) {
      const jalali = toJalali(date)
      const back = toGregorian(jalali.jy, jalali.jm, jalali.jd)
      expect([back.gy, back.gm, back.gd]).toEqual([
        date.getFullYear(),
        date.getMonth() + 1,
        date.getDate(),
      ])
    }
  })
})

describe('نمایش و خواندن تاریخ', () => {
  const ms = jalaliToMs(1403, 5, 12, 14, 30)

  it('قالب کوتاه با ارقام فارسی', () => {
    expect(formatJalali(ms)).toBe('۱۴۰۳/۰۵/۱۲')
  })

  it('قالب بلند با نام ماه', () => {
    expect(formatJalali(ms, 'long')).toBe('۱۲ مرداد ۱۴۰۳')
  })

  it('قالب تاریخ و ساعت', () => {
    expect(formatJalali(ms, 'datetime')).toBe('۱۴۰۳/۰۵/۱۲ — ۱۴:۳۰')
    expect(formatJalali(ms, 'time')).toBe('۱۴:۳۰')
  })

  it('ورودی با ارقام فارسی', () => {
    expect(parseJalali('۱۴۰۳/۰۵/۱۲')).toEqual({ jy: 1403, jm: 5, jd: 12 })
    expect(parseJalali('1403-5-12')).toEqual({ jy: 1403, jm: 5, jd: 12 })
  })

  it('تاریخ نامعتبر رد می‌شود', () => {
    expect(parseJalali('')).toBeNull()
    expect(parseJalali('1403/13/01')).toBeNull()
    expect(parseJalali('1403/12/31')).toBeNull()
    expect(parseJalali('abc')).toBeNull()
  })

  it('ترکیب تاریخ و ساعت', () => {
    const combined = combineJalaliDateTime('1403/05/12', '09:05')
    expect(combined).not.toBeNull()
    expect(formatJalali(combined!, 'time')).toBe('۰۹:۰۵')
    expect(splitDateTime(combined!).date).toBe('1403/05/12')
    expect(combineJalaliDateTime('نامعتبر', '10:00')).toBeNull()
  })
})
