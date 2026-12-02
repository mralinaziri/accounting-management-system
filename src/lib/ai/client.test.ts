import { describe, expect, it, vi } from 'vitest'
import type { AiProfile } from '../../db/types'
import {
  AiError,
  chatCompletion,
  mapHttpError,
  testAiConnection,
} from './client'

const profile: AiProfile = {
  name: 'تست',
  baseUrl: 'https://example.com/v1',
  model: 'gpt-4o-mini',
  visionModel: '',
  apiKey: 'sk-test-secret',
  active: true,
  createdAt: 0,
  updatedAt: 0,
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('اتصال سازگار OpenAI', () => {
  it('تست اتصال موفق، مدل و قابلیت عکس را تأیید می‌کند', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/models')) {
        return jsonResponse({ data: [{ id: 'gpt-4o-mini' }, { id: 'gpt-4o' }] })
      }
      return jsonResponse({
        choices: [{ message: { content: 'OK' } }],
        usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 },
      })
    }) as unknown as typeof fetch

    const result = await testAiConnection(profile, { fetchImpl: fetchMock })
    expect(result.ok).toBe(true)
    expect(result.code).toBe('ok')
    expect(result.message).toContain('عکس')
  })

  it('کلید اشتباه را به فارسی گزارش می‌کند', async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse({ error: { message: 'invalid api key' } }, 401),
    ) as unknown as typeof fetch

    const result = await testAiConnection(profile, { fetchImpl: fetchMock })
    expect(result.ok).toBe(false)
    expect(result.code).toBe('auth')
    expect(result.message).toContain('کلید')
  })

  it('مدل بدون پشتیبانی عکس را تشخیص می‌دهد', async () => {
    let chatCalls = 0
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/models')) return jsonResponse({ data: [{ id: 'gpt-4o-mini' }] })
      chatCalls += 1
      if (chatCalls === 1) {
        return jsonResponse({ choices: [{ message: { content: 'OK' } }] })
      }
      return jsonResponse(
        { error: { message: 'this model does not support image input' } },
        400,
      )
    }) as unknown as typeof fetch

    const result = await testAiConnection(profile, { fetchImpl: fetchMock })
    expect(result.ok).toBe(false)
    expect(result.code).toBe('vision')
    expect(result.message).toContain('عکس')
  })
})

describe('خطاهای سرویس', () => {
  it('پاسخ JSON خراب را بدون شکستن برنامه به خطای خوانا تبدیل می‌کند', async () => {
    const fetchMock = vi.fn(async () => new Response('not-a-json')) as unknown as typeof fetch
    await expect(
      chatCompletion({
        profile,
        messages: [{ role: 'user', content: 'سلام' }],
        fetchImpl: fetchMock,
      }),
    ).rejects.toMatchObject({ code: 'badResponse' })
  })

  it('تایم‌اوت را تشخیص می‌دهد و پیام فارسی می‌دهد', async () => {
    const hanging = vi.fn(
      (_input: RequestInfo | URL, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(new Error('aborted')))
        }),
    ) as unknown as typeof fetch

    await expect(
      chatCompletion({
        profile,
        messages: [{ role: 'user', content: 'سلام' }],
        timeoutMs: 40,
        fetchImpl: hanging,
      }),
    ).rejects.toMatchObject({ code: 'timeout' })
  })

  it('۴۰۴ مدل و ۴۰۴ آدرس را جدا تفسیر می‌کند', () => {
    expect(mapHttpError(404, '{"error":{"message":"model not found"}}').code).toBe('model')
    expect(mapHttpError(404, 'not found').code).toBe('address')
    expect(mapHttpError(401, '').code).toBe('auth')
    expect(mapHttpError(429, '').code).toBe('rateLimit')
    expect(mapHttpError(500, '').code).toBe('server')
  })

  it('خطای ابزار (tool calling) کد جدا دارد', () => {
    const error = mapHttpError(400, 'tools are not supported for this model')
    expect(error).toBeInstanceOf(AiError)
    expect(error.code).toBe('tools')
  })
})
