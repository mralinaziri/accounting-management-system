import { describe, expect, it } from 'vitest'
import { amountInWords, numberToPersianWords } from './words'

describe('مبلغ به حروف', () => {
  it('اعداد پایه را درست می‌نویسد', () => {
    expect(numberToPersianWords(0)).toBe('صفر')
    expect(numberToPersianWords(1)).toBe('یک')
    expect(numberToPersianWords(19)).toBe('نوزده')
    expect(numberToPersianWords(21)).toBe('بیست و یک')
    expect(numberToPersianWords(105)).toBe('صد و پنج')
  })

  it('هزار و میلیون و میلیارد را جدا می‌کند', () => {
    expect(numberToPersianWords(1000)).toBe('یک هزار')
    expect(numberToPersianWords(2_500_000)).toBe('دو میلیون و پانصد هزار')
    expect(numberToPersianWords(45_000_000)).toBe('چهل و پنج میلیون')
    expect(numberToPersianWords(1_000_000_000)).toBe('یک میلیارد')
  })

  it('اعشار را به صدم می‌نویسد و منفی را می‌فهمد', () => {
    expect(numberToPersianWords(12.5)).toContain('صدم')
    expect(numberToPersianWords(-1000)).toBe('منفی یک هزار')
  })

  it('مبلغ صفر برای زیر فیلد خالی است', () => {
    expect(amountInWords(0)).toBe('')
    expect(amountInWords(45_000_000)).toBe('چهل و پنج میلیون')
  })
})
