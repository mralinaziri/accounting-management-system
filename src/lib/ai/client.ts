import type { AiProfile } from '../../db/types'

export type AiErrorCode =
  | 'config'
  | 'timeout'
  | 'network'
  | 'auth'
  | 'address'
  | 'model'
  | 'vision'
  | 'rateLimit'
  | 'server'
  | 'badRequest'
  | 'badResponse'
  | 'tools'

export class AiError extends Error {
  code: AiErrorCode
  status?: number
  detail?: string

  constructor(code: AiErrorCode, message: string, status?: number, detail?: string) {
    super(message)
    this.name = 'AiError'
    this.code = code
    this.status = status
    this.detail = detail
  }
}

export interface AiUsage {
  promptTokens: number
  completionTokens: number
  totalTokens: number
}

export interface ToolCall {
  id: string
  type: 'function'
  function: { name: string; arguments: string }
}

export type ContentPart =
  | { type: 'text'; text: string }
  | { type: 'image_url'; image_url: { url: string } }

export interface ChatMessage {
  role: 'system' | 'user' | 'assistant' | 'tool'
  content: string | ContentPart[] | null
  tool_calls?: ToolCall[]
  tool_call_id?: string
  name?: string
}

export interface ChatOptions {
  profile: AiProfile
  messages: ChatMessage[]
  tools?: unknown[]
  toolChoice?: 'auto' | 'none'
  temperature?: number
  maxTokens?: number
  timeoutMs?: number
  signal?: AbortSignal
  fetchImpl?: typeof fetch
  modelOverride?: string
}

export interface ChatResult {
  content: string
  toolCalls: ToolCall[]
  usage: AiUsage
  model: string
  raw: unknown
}

/** آدرس کامل chat/completions از Base URL کاربر */
export function chatEndpoint(baseUrl: string): string {
  const clean = baseUrl.trim().replace(/\/+$/, '')
  if (!clean) throw new AiError('config', 'آدرس سرویس (Base URL) را وارد کنید')
  if (/\/chat\/completions$/i.test(clean)) return clean
  return `${clean}/chat/completions`
}

export function modelsEndpoint(baseUrl: string): string {
  const clean = baseUrl.trim().replace(/\/+$/, '')
  if (!clean) throw new AiError('config', 'آدرس سرویس (Base URL) را وارد کنید')
  if (/\/chat\/completions$/i.test(clean)) {
    return clean.replace(/\/chat\/completions$/i, '/models')
  }
  return `${clean}/models`
}

export function visionModelFor(profile: AiProfile): string {
  return (profile.visionModel || '').trim() || profile.model
}

function bodyText(value: unknown): string {
  try {
    return typeof value === 'string' ? value : JSON.stringify(value)
  } catch {
    return ''
  }
}

export function mapHttpError(status: number, body: string): AiError {
  const lower = body.toLowerCase()
  const detail = body.slice(0, 1200)

  if (status === 401 || status === 403) {
    return new AiError('auth', 'کلید API اشتباه است یا اجازه دسترسی ندارد.', status, detail)
  }
  if (status === 404) {
    if (lower.includes('model')) {
      return new AiError('model', 'مدل پیدا نشد؛ نام مدل را بررسی کنید.', status, detail)
    }
    return new AiError(
      'address',
      'آدرس سرویس اشتباه است (پاسخ ۴۰۴). آدرس را با مسیر سازگار OpenAI بررسی کنید.',
      status,
      detail,
    )
  }
  if (status === 400 || status === 422) {
    if (
      lower.includes('vision') ||
      lower.includes('image') ||
      lower.includes('multimodal') ||
      lower.includes('content type')
    ) {
      return new AiError('vision', 'این مدل از عکس پشتیبانی نمی‌کند.', status, detail)
    }
    if (lower.includes('tool') || lower.includes('function calling')) {
      return new AiError(
        'tools',
        'این مدل از فراخوانی تابع پشتیبانی نمی‌کند؛ روش جایگزین استفاده می‌شود.',
        status,
        detail,
      )
    }
    if (lower.includes('model') && (lower.includes('not') || lower.includes('exist') || lower.includes('invalid'))) {
      return new AiError('model', 'مدل پیدا نشد؛ نام مدل را بررسی کنید.', status, detail)
    }
    return new AiError('badRequest', 'درخواست توسط سرویس رد شد؛ تنظیمات مدل را بررسی کنید.', status, detail)
  }
  if (status === 429) {
    return new AiError('rateLimit', 'محدودیت درخواست سرویس پر شده است؛ کمی بعد دوباره تلاش کنید.', status, detail)
  }
  if (status >= 500) {
    return new AiError('server', 'سرویس هوش مصنوعی خطای داخلی داد؛ بعداً دوباره تلاش کنید.', status, detail)
  }
  return new AiError('badResponse', 'پاسخ سرویس قابل پردازش نبود.', status, detail)
}

function normalizeUsage(raw: unknown): AiUsage {
  const usage = (raw ?? {}) as Record<string, unknown>
  const prompt = Number(usage.prompt_tokens ?? 0) || 0
  const completion = Number(usage.completion_tokens ?? 0) || 0
  const total = Number(usage.total_tokens ?? prompt + completion) || prompt + completion
  return { promptTokens: prompt, completionTokens: completion, totalTokens: total }
}

/** فراخوانی سازگار با OpenAI؛ خطاها به AiError فارسی تبدیل می‌شوند */
export async function chatCompletion(options: ChatOptions): Promise<ChatResult> {
  const { profile } = options
  if (!profile.baseUrl?.trim()) throw new AiError('config', 'آدرس سرویس را وارد کنید')
  if (!profile.model?.trim()) throw new AiError('config', 'نام مدل را وارد کنید')

  const endpoint = chatEndpoint(profile.baseUrl)
  const controller = new AbortController()
  const timeoutMs = options.timeoutMs ?? 30000
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  const externalAbort = () => controller.abort()
  options.signal?.addEventListener('abort', externalAbort)

  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (profile.apiKey?.trim()) headers.Authorization = `Bearer ${profile.apiKey.trim()}`

  const payload: Record<string, unknown> = {
    model: options.modelOverride || profile.model,
    messages: options.messages,
    temperature: options.temperature ?? 0.2,
  }
  if (options.maxTokens) payload.max_tokens = options.maxTokens
  if (options.tools?.length) {
    payload.tools = options.tools
    payload.tool_choice = options.toolChoice ?? 'auto'
  }

  const fetchImpl = options.fetchImpl ?? fetch
  try {
    let response: Response
    try {
      response = await fetchImpl(endpoint, {
        method: 'POST',
        headers,
        body: JSON.stringify(payload),
        signal: controller.signal,
      })
    } catch (error) {
      if (controller.signal.aborted) {
        throw new AiError('timeout', 'زمان پاسخ سرویس به پایان رسید؛ اتصال اینترنت یا سرویس را بررسی کنید.')
      }
      throw new AiError('network', 'اتصال به سرویس هوش مصنوعی برقرار نشد؛ آدرس و اینترنت را بررسی کنید.')
    }

    const text = await response.text()
    if (!response.ok) {
      throw mapHttpError(response.status, text)
    }

    let data: Record<string, unknown>
    try {
      data = JSON.parse(text)
    } catch {
      throw new AiError('badResponse', 'پاسخ سرویس JSON معتبر نبود.')
    }

    const choices = data.choices as Array<Record<string, unknown>> | undefined
    const message = choices?.[0]?.message as Record<string, unknown> | undefined
    if (!message) throw new AiError('badResponse', 'پاسخ سرویس ساختار مورد انتظار را نداشت.')

    let content = ''
    if (typeof message.content === 'string') content = message.content
    else if (Array.isArray(message.content)) {
      content = message.content
        .map((part) => (part && typeof part === 'object' ? String((part as Record<string, unknown>).text ?? '') : ''))
        .join('')
    }

    const rawToolCalls = Array.isArray(message.tool_calls) ? message.tool_calls : []
    const toolCalls: ToolCall[] = rawToolCalls.map((call, index) => {
      const record = call as Record<string, unknown>
      const fn = (record.function ?? {}) as Record<string, unknown>
      return {
        id: String(record.id ?? `call_${index}`),
        type: 'function',
        function: {
          name: String(fn.name ?? ''),
          arguments: typeof fn.arguments === 'string' ? fn.arguments : JSON.stringify(fn.arguments ?? {}),
        },
      }
    })

    return {
      content,
      toolCalls,
      usage: normalizeUsage(data.usage),
      model: String(data.model ?? options.modelOverride ?? profile.model),
      raw: data,
    }
  } finally {
    clearTimeout(timer)
    options.signal?.removeEventListener('abort', externalAbort)
  }
}

/** تصویر ۱×۱ برای تست قابلیت عکس */
export const TINY_IMAGE_DATA_URL =
  'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAFgwJ/lYQ5WQAAAABJRU5ErkJggg=='

export interface ConnectionTestResult {
  ok: boolean
  code: AiErrorCode | 'ok'
  message: string
  model?: string
  visionModel?: string
}

async function listModels(profile: AiProfile, fetchImpl: typeof fetch, signal: AbortSignal) {
  const headers: Record<string, string> = {}
  if (profile.apiKey?.trim()) headers.Authorization = `Bearer ${profile.apiKey.trim()}`
  const response = await fetchImpl(modelsEndpoint(profile.baseUrl), { headers, signal })
  const text = await response.text()
  if (!response.ok) throw mapHttpError(response.status, text)
  const data = JSON.parse(text) as { data?: Array<{ id?: string }> }
  return (data.data ?? []).map((item) => String(item.id ?? '')).filter(Boolean)
}

/**
 * تست اتصال، کلید، وجود مدل و قابلیت عکس.
 * هر خطا به شکل نتیجه فارسی برگردانده می‌شود و برنامه را متوقف نمی‌کند.
 */
export async function testAiConnection(
  profile: AiProfile,
  deps: { fetchImpl?: typeof fetch; timeoutMs?: number } = {},
): Promise<ConnectionTestResult> {
  const fetchImpl = deps.fetchImpl ?? fetch
  const timeoutMs = deps.timeoutMs ?? 25000
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  const visionModel = visionModelFor(profile)

  try {
    if (!profile.baseUrl?.trim()) {
      return { ok: false, code: 'config', message: 'آدرس سرویس (Base URL) را وارد کنید.' }
    }
    if (!profile.model?.trim()) {
      return { ok: false, code: 'config', message: 'نام مدل را وارد کنید.' }
    }

    // بررسی لیست مدل‌ها (اگر سرویس پشتیبانی کند)
    try {
      const models = await listModels(profile, fetchImpl, controller.signal)
      if (models.length > 0 && !models.some((id) => id === profile.model || id.endsWith(`/${profile.model}`))) {
        return {
          ok: false,
          code: 'model',
          message: `مدل «${profile.model}» در فهرست مدل‌های سرویس پیدا نشد.`,
        }
      }
    } catch (error) {
      if (error instanceof AiError) {
        if (error.code === 'auth') {
          return { ok: false, code: 'auth', message: 'کلید API اشتباه است یا دسترسی ندارد.' }
        }
        if (error.code === 'network' || error.code === 'timeout') {
          return { ok: false, code: error.code, message: error.message }
        }
        // 404 برخی سرویس‌ها لیست مدل ندارند؛ ادامه با chat/completions
        if (error.code !== 'address') {
          return { ok: false, code: error.code, message: error.message }
        }
      }
    }

    try {
      await chatCompletion({
        profile,
        messages: [{ role: 'user', content: 'فقط بنویس: OK' }],
        maxTokens: 8,
        timeoutMs,
        fetchImpl,
      })
    } catch (error) {
      const ai = error instanceof AiError ? error : new AiError('badResponse', 'پاسخ سرویس قابل پردازش نبود.')
      return { ok: false, code: ai.code, message: ai.message }
    }

    // تست عکس با تصویر کوچک
    try {
      const result = await chatCompletion({
        profile,
        modelOverride: visionModel,
        messages: [
          {
            role: 'user',
            content: [
              { type: 'text', text: 'این تصویر آزمایشی است. فقط بنویس: OK' },
              { type: 'image_url', image_url: { url: TINY_IMAGE_DATA_URL } },
            ],
          },
        ],
        maxTokens: 8,
        timeoutMs,
        fetchImpl,
      })
      void result
    } catch (error) {
      const ai = error instanceof AiError ? error : new AiError('badResponse', 'پاسخ سرویس قابل پردازش نبود.')
      if (ai.code === 'vision') {
        return {
          ok: false,
          code: 'vision',
          message: `مدل «${visionModel}» از عکس پشتیبانی نمی‌کند. یک مدل بینایی جداگانه در تنظیمات تعریف کنید.`,
        }
      }
      if (ai.code === 'model') {
        return {
          ok: false,
          code: 'model',
          message: `مدل عکس «${visionModel}» پیدا نشد.`,
        }
      }
      return { ok: false, code: ai.code, message: ai.message }
    }

    return {
      ok: true,
      code: 'ok',
      message: 'اتصال برقرار است، کلید معتبر است و مدل به درخواست متنی و عکس پاسخ داد.',
      model: profile.model,
      visionModel,
    }
  } catch (error) {
    if (error instanceof AiError) {
      return { ok: false, code: error.code, message: error.message }
    }
    return { ok: false, code: 'badResponse', message: 'تست اتصال ناموفق بود؛ تنظیمات را بررسی کنید.' }
  } finally {
    clearTimeout(timer)
  }
}

/** پیام کوتاه و امن برای نمایش در UI بدون افشای کلید */
export function describeAiError(error: unknown): string {
  if (error instanceof AiError) return error.message
  if (error instanceof Error && error.message) return error.message
  return 'خطای نامشخص در ارتباط با هوش مصنوعی'
}

export function aiErrorCode(error: unknown): AiErrorCode {
  return error instanceof AiError ? error.code : 'badResponse'
}

export function safeDetail(value: unknown): string {
  return bodyText(value).replace(/sk-[A-Za-z0-9_-]{8,}/g, '***').slice(0, 1000)
}
