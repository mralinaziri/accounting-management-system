import { describe, expect, it, vi } from 'vitest'
import type { AiProfile } from '../../db/types'
import { AiError, type ChatResult } from './client'
import { askAssistant, detectPeriod, detectPos, localPlan, looksLikeDataQuestion } from './assistant'
import type { ToolResult } from './tools'

const profile: AiProfile = {
  name: 'تست',
  baseUrl: 'https://example.com/v1',
  model: 'gpt-4o-mini',
  visionModel: '',
  apiKey: 'sk-test',
  active: true,
  createdAt: 0,
  updatedAt: 0,
}

const emptyUsage = { promptTokens: 1, completionTokens: 1, totalTokens: 2 }

function chatResult(overrides: Partial<ChatResult>): ChatResult {
  return {
    content: '',
    toolCalls: [],
    usage: emptyUsage,
    model: 'gpt-4o-mini',
    raw: {},
    ...overrides,
  }
}

const toolResult: ToolResult = {
  name: 'getCustomerBalance',
  args: { customerName: 'احمدی' },
  summary: 'مانده بدهی احمدی ۲٬۵۰۰٬۰۰۰ تومان است.',
  source: { label: 'بدهی مشتری', range: 'تا امروز' },
  data: { balance: 2_500_000 },
}

describe('دستیار فقط‌خواندنی', () => {
  it('اعداد را از نتیجه ابزار می‌گیرد و منبع را برمی‌گرداند', async () => {
    const chat = vi
      .fn()
      .mockResolvedValueOnce(
        chatResult({
          toolCalls: [
            {
              id: 'call_1',
              type: 'function',
              function: {
                name: 'getCustomerBalance',
                arguments: JSON.stringify({ customerName: 'احمدی' }),
              },
            },
          ],
        }),
      )
      .mockResolvedValueOnce(
        chatResult({ content: 'مانده بدهی احمدی ۲٬۵۰۰٬۰۰۰ تومان است.' }),
      )
    const execute = vi.fn().mockResolvedValue(toolResult)

    const answer = await askAssistant(profile, 'آقای احمدی چقدر بدهکار است؟', [], {
      chat: chat as never,
      execute: execute as never,
    })

    expect(execute).toHaveBeenCalledWith('getCustomerBalance', { customerName: 'احمدی' })
    expect(answer.usedTools).toContain('getCustomerBalance')
    expect(answer.sources).toEqual([toolResult.source])
    expect(answer.text).toContain('۲٬۵۰۰٬۰۰۰')
    expect(answer.fallback).toBe(false)
  })

  it('اگر مدل tool calling نداشته باشد، روش جایگزین امن اجرا می‌شود', async () => {
    const chat = vi
      .fn()
      .mockRejectedValueOnce(new AiError('tools', 'ابزار پشتیبانی نمی‌شود'))
      .mockResolvedValueOnce(
        chatResult({
          content: JSON.stringify({
            tool: 'getCustomerBalance',
            arguments: { customerName: 'احمدی' },
          }),
        }),
      )
      .mockResolvedValueOnce(chatResult({ content: 'بدهی احمدی طبق گزارش ۲٬۵۰۰٬۰۰۰ تومان است.' }))
    const execute = vi.fn().mockResolvedValue(toolResult)

    const answer = await askAssistant(profile, 'بدهی احمدی چقدر است؟', [], {
      chat: chat as never,
      execute: execute as never,
    })

    expect(answer.fallback).toBe(true)
    expect(answer.usedTools).toContain('getCustomerBalance')
    expect(answer.sources[0].label).toBe('بدهی مشتری')
  })

  it('پاسخ مدل بدون داده برای سؤال عددی به روش امن محلی هدایت می‌شود', async () => {
    const chat = vi
      .fn()
      .mockResolvedValueOnce(chatResult({ content: 'حدس می‌زنم ۹۹۹ تومان باشد.' }))
      .mockResolvedValueOnce(
        chatResult({ content: JSON.stringify({ tool: 'getDebtors', arguments: {} }) }),
      )
      .mockResolvedValueOnce(chatResult({ content: 'جمع بدهی‌ها طبق گزارش است.' }))
    const execute = vi.fn().mockResolvedValue({
      ...toolResult,
      name: 'getDebtors',
      summary: 'جمع بدهی‌ها ۱٬۰۰۰٬۰۰۰ تومان است.',
      source: { label: 'بدهکاران', range: 'تا امروز' },
    })

    const answer = await askAssistant(profile, 'جمع بدهی‌ها چقدر است؟', [], {
      chat: chat as never,
      execute: execute as never,
    })

    expect(execute).toHaveBeenCalled()
    expect(answer.fallback).toBe(true)
    expect(answer.text).not.toContain('۹۹۹')
  })

  it('خطای شبکه به پیام فارسی تبدیل می‌شود و برنامه را متوقف نمی‌کند', async () => {
    const chat = vi.fn().mockRejectedValue(new AiError('network', 'اتصال برقرار نشد'))
    const answer = await askAssistant(profile, 'فروش امروز چقدر است؟', [], {
      chat: chat as never,
      execute: vi.fn() as never,
    })
    expect(answer.error).toBe('network')
    expect(answer.text).toContain('اتصال')
  })
})

describe('تشخیص محلی سؤال', () => {
  it('سؤال داده‌ای را تشخیص می‌دهد', () => {
    expect(looksLikeDataQuestion('این ماه چقدر پورسانت گرفتم؟')).toBe(true)
    expect(looksLikeDataQuestion('سلام، خوبی؟')).toBe(false)
  })

  it('بازه و پوز را از متن می‌خواند', () => {
    expect(detectPeriod('دیروز چقدر فروش داشتم؟')).toBe('yesterday')
    expect(detectPeriod('این ماه چقدر پورسانت گرفتم؟')).toBe('thisMonth')
    expect(detectPos('دیروز چقدر به پوز ملت کارت کشیده شد؟')).toBe('ملت')
  })

  it('برنامه جایگزین فقط ابزارهای مجاز انتخاب می‌کند', () => {
    const plan = localPlan('بدهی احمدی چقدر است؟')
    expect(plan.tool).toBe('getCustomerBalance')
  })
})
