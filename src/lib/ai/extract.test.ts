import { describe, expect, it } from 'vitest'
import {
  extractJsonValue,
  normalizeLedgerRow,
  normalizeQuickEntry,
  normalizeReceipt,
  parseAmountText,
  parseLedgerResponse,
  parseQuickEntryResponse,
  stripCardNumbers,
} from './extract'

describe('تفسیر مبلغ دست‌نویس', () => {
  it('«۲ م» و «۲ ملیون» را دو میلیون می‌خواند', () => {
    expect(parseAmountText('۲ م').value).toBe(2_000_000)
    expect(parseAmountText('۲ ملیون تومان').value).toBe(2_000_000)
    expect(parseAmountText('۲ میلیون').value).toBe(2_000_000)
    expect(parseAmountText('۴۵ میلیون').value).toBe(45_000_000)
  })

  it('ارقام فارسی و انگلیسی و واحد را می‌فهمد', () => {
    expect(parseAmountText('۱٬۲۵۰٬۰۰۰ تومان')).toMatchObject({
      value: 1_250_000,
      currency: 'toman',
    })
    expect(parseAmountText('2500000 ریال')).toMatchObject({
      value: 2_500_000,
      currency: 'rial',
    })
  })

  it('مبلغ مبهم مثل ۲/۵۰۰ را حدس نمی‌زند', () => {
    const parsed = parseAmountText('۲/۵۰۰')
    expect(parsed.value).toBeNull()
    expect(parsed.ambiguous).toBe(true)
  })

  it('واحد نامشخص را null نگه می‌دارد', () => {
    expect(parseAmountText('۲ م').currency).toBeNull()
  })
})

describe('استخراج ردیف دفتر', () => {
  it('ردیف ناخوانا را خالی و علامت‌گذاری می‌کند، نه حدس', () => {
    const row = normalizeLedgerRow({
      kind: 'sale',
      customerName: 'احمدی',
      amountText: '۲/۵۰۰',
      date: null,
      confidence: 0.4,
    })
    expect(row.amount).toBeNull()
    expect(row.dateText).toBe('')
    expect(row.unclear.some((item) => item.includes('مبهم'))).toBe(true)
    expect(row.unclear).toContain('تاریخ خوانده نشد')
    expect(row.unclear).toContain('اطمینان پایین')
  })

  it('واحد پول نوشته‌نشده را null نگه می‌دارد', () => {
    const row = normalizeLedgerRow({
      kind: 'sale',
      customerName: 'رضایی',
      productName: 'یخچال',
      amountText: '۴۵ میلیون',
      date: '1403/05/12',
    })
    expect(row.amount).toBe(45_000_000)
    expect(row.currency).toBeNull()
    expect(row.unclear).toContain('واحد پول نامشخص است')
  })

  it('پاسخ JSON ناقص را با خطای خوانا رد می‌کند', () => {
    expect(() => extractJsonValue('{"rows":[')).toThrowError(/JSON/)
    expect(() => parseLedgerResponse('هیچ داده‌ای نیست')).toThrowError()
  })

  it('JSON داخل بلوک Markdown را هم می‌خواند', () => {
    const rows = parseLedgerResponse('```json\n{"rows":[{"kind":"payment","amount":1000}]}\n```')
    expect(rows).toHaveLength(1)
    expect(rows[0].kind).toBe('payment')
  })
})

describe('رسید پوز', () => {
  it('شماره کارت ۱۶ رقمی را حذف می‌کند', () => {
    const text = 'شماره کارت 6037-9977-1234-5678 مبلغ ۲ میلیون'
    expect(stripCardNumbers(text)).not.toContain('6037')
    expect(stripCardNumbers(text)).toContain('مبلغ')
  })

  it('شماره کارت در رسید نرمال‌شده باقی نمی‌ماند', () => {
    const receipt = normalizeReceipt({
      amountText: '۲ میلیون تومان',
      bankName: 'بانک ملت 6104337712345678',
      referenceNo: '123456',
      date: '1403/05/12',
      time: '17:30',
    })
    expect(receipt.amount).toBe(2_000_000)
    expect(receipt.bankName).not.toContain('6104337712345678')
    expect(receipt.posName).not.toContain('6104337712345678')
    expect(receipt.referenceNo).toBe('123456')
  })
})

describe('ثبت سریع متنی', () => {
  it('جمله فروش را بدون ذخیره به پیش‌نویس تبدیل می‌کند', () => {
    const entry = normalizeQuickEntry({
      kind: 'sale',
      customerName: 'خانم رضایی',
      sellerSelf: true,
      items: [{ name: 'یخچال سامسونگ', quantity: 1, unitPrice: 45_000_000 }],
      amountText: '۴۵ میلیون',
      date: '1403/05/12',
      confidence: 0.9,
    })
    expect(entry.kind).toBe('sale')
    expect(entry.customerName).toBe('خانم رضایی')
    expect(entry.items[0].unitPrice).toBe(45_000_000)
    expect(entry.sellerSelf).toBe(true)
  })

  it('جمله پرداخت پوز را می‌فهمد', () => {
    const entry = parseQuickEntryResponse(
      JSON.stringify({
        kind: 'payment',
        customerName: 'احمدی',
        amountText: '۲ میلیون',
        method: 'pos',
        posName: 'رفاه',
        time: '17:00',
      }),
    )
    expect(entry.kind).toBe('payment')
    expect(entry.method).toBe('pos')
    expect(entry.amount).toBe(2_000_000)
  })
})
