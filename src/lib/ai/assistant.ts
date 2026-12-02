import type { AiProfile } from '../../db/types'
import { formatJalali } from '../jalali'
import {
  AiError,
  aiErrorCode,
  chatCompletion,
  describeAiError,
  type AiUsage,
  type ChatMessage,
  type ChatResult,
} from './client'
import {
  ASSISTANT_TOOLS,
  TOOL_NAMES,
  executeTool,
  type ToolResult,
  type ToolSource,
} from './tools'

type ToolName = (typeof TOOL_NAMES)[number]

export interface AssistantHistoryMessage {
  role: 'user' | 'assistant'
  content: string
}

export interface AssistantAnswer {
  text: string
  sources: ToolSource[]
  usedTools: string[]
  fallback: boolean
  usage: AiUsage
  error?: string
}

export interface AssistantDeps {
  chat?: typeof chatCompletion
  execute?: typeof executeTool
}

const SYSTEM_PROMPT = `تو دستیار خواندنی دفتر حسابداری یک فروشگاه لوازم خانگی هستی و فقط فارسی پاسخ می‌دهی.
قواعد قطعی:
- هیچ عددی را خودت محاسبه، تخمین یا حدس نزن. هر عدد باید از نتیجه ابزارهای برنامه (function calling) بیاید.
- برای هر سؤال درباره فروش، کمیسیون، بدهی، پرداخت، پوز، اقساط، کالا یا گزارش، ابتدا ابزار مناسب را صدا بزن.
- فقط‌خواندنی هستی؛ امکان ثبت، ویرایش یا حذف داده را نداری و نباید ادعا کنی داری.
- بازه زمانی و نام گزارش هر عدد را در پاسخ مشخص کن.
- اگر ابزار داده‌ای نداشت یا پیدا نشد، صادقانه بگو و عدد نساز.
- پاسخ کوتاه، محترمانه و قابل فهم باشد. شماره کارت یا اطلاعات حساس را تکرار نکن.`

const PLANNER_PROMPT = `فقط یک JSON برگردان، بدون Markdown: {"tool":"نام ابزار","arguments":{...}}
ابزارهای مجاز: ${TOOL_NAMES.join(', ')}
اگر سؤال به داده نیاز ندارد، tool را خالی بگذار. هیچ SQL یا ابزار دیگری مجاز نیست.
امروز: {{TODAY}}`

const EXPLAIN_PROMPT = `فقط بر اساس داده‌ای که به تو داده شده یک توضیح کوتاه فارسی بنویس.
هیچ عددی را محاسبه یا تغییر نده و عدد جدیدی نساز؛ فقط همان اعداد داده‌شده را بازگو کن.
بازه و منبع را ذکر کن.`

function addUsage(total: AiUsage, usage: AiUsage): AiUsage {
  return {
    promptTokens: total.promptTokens + usage.promptTokens,
    completionTokens: total.completionTokens + usage.completionTokens,
    totalTokens: total.totalTokens + usage.totalTokens,
  }
}

const EMPTY_USAGE: AiUsage = { promptTokens: 0, completionTokens: 0, totalTokens: 0 }

function parseArguments(raw: string): Record<string, unknown> {
  if (!raw?.trim()) return {}
  try {
    const parsed = JSON.parse(raw)
    return parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : {}
  } catch {
    return {}
  }
}

export function looksLikeDataQuestion(question: string): boolean {
  return /چقدر|چند|بدهی|بدهکار|فروش|پورسانت|کمیسیون|پرداخت|پوز|کارتخوان|قسط|سررسید|گزارش|ماه|امروز|دیروز|کالا|درآمد|وصول/.test(
    question,
  )
}

export function detectPeriod(question: string): string {
  if (/دیروز/.test(question)) return 'yesterday'
  if (/امروز/.test(question)) return 'today'
  if (/این هفته|هفته اخیر|۷ روز|۷روز/.test(question)) return 'week'
  if (/ماه قبل|ماه گذشته/.test(question)) return 'lastMonth'
  if (/امسال|این سال/.test(question)) return 'thisYear'
  if (/این ماه|ماه جاری/.test(question)) return 'thisMonth'
  if (/همه|کل/.test(question)) return 'all'
  return 'thisMonth'
}

export function detectPos(question: string): string | null {
  const known = ['ملت', 'رفاه', 'سامان', 'پاسارگاد', 'ملی', 'صادرات', 'تجارت']
  for (const pos of known) {
    if (question.includes(pos)) return pos
  }
  const match = question.match(/پوز\s+([^\s،,.؟?]+)/)
  return match ? match[1] : null
}

/** انتخاب ابزار به‌صورت محلی و امن وقتی مدل از function calling پشتیبانی نمی‌کند */
/** استخراج نام مشتری از سؤال بدهی؛ برای انتخاب امن ابزار در روش جایگزین */
export function detectCustomerName(question: string): string | null {
  const patterns = [
    /(?:بدهی|بدهکار|مانده)\s+(?:آقای|خانم|جناب|سرکار|حاجی|حاج)?\s*([^\s،,.؟?]+)/,
    /([^\s،,.؟?]+)\s+(?:چقدر|چه\s*مقدار)\s+(?:بده|بدهکار|بدهی)/,
  ]
  for (const pattern of patterns) {
    const match = question.match(pattern)
    if (match?.[1] && !/^(همه|کل|جمع|ها|های|مشتری|مشتری‌ها)$/.test(match[1])) {
      return match[1]
    }
  }
  return null
}

export function localPlan(question: string): { tool: string; arguments: Record<string, unknown> } {
  const period = detectPeriod(question)
  if (/پورسانت|کمیسیون/.test(question)) {
    return { tool: 'getCommissionSummary', arguments: { period } }
  }
  if (/سررسید|قسط/.test(question)) {
    return { tool: 'getDuesSummary', arguments: { days: 7 } }
  }
  if (/پوز|کارتخوان|کارت کش|کشید/.test(question)) {
    const pos = detectPos(question)
    return { tool: 'getPosPayments', arguments: { period, ...(pos ? { pos } : {}) } }
  }
  if (/بدهکار|بدهی|مانده/.test(question)) {
    const customerName = detectCustomerName(question)
    if (customerName && !/همه|کل|جمع/.test(question)) {
      return { tool: 'getCustomerBalance', arguments: { customerName } }
    }
    return { tool: 'getDebtors', arguments: { limit: 10 } }
  }
  if (/کالا|محصول|پرفروش/.test(question)) {
    return { tool: 'getTopProducts', arguments: { period, limit: 5 } }
  }
  if (/ماه قبل|مقایسه|خلاصه ماه/.test(question)) {
    return { tool: 'getMonthlySummary', arguments: { monthOffset: 0 } }
  }
  return { tool: 'getSalesSummary', arguments: { period } }
}

interface FallbackState {
  usage: AiUsage
  results: ToolResult[]
  fallback: boolean
}

function dedupeSources(sources: ToolSource[]): ToolSource[] {
  const seen = new Set<string>()
  return sources.filter((source) => {
    const key = `${source.label}|${source.range}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
}

function answerFromResults(results: ToolResult[], state: FallbackState, text?: string): AssistantAnswer {
  return {
    text: text?.trim() || results.map((result) => result.summary).join('\n'),
    sources: dedupeSources(results.map((result) => result.source)),
    usedTools: Array.from(new Set(results.map((result) => result.name))),
    fallback: state.fallback,
    usage: state.usage,
  }
}

/**
 * دستیار فقط‌خواندنی: مدل با ابزارهای محدود به داده‌ها دسترسی دارد.
 * در صورت نبود پشتیبانی tool calling، برنامه خودش ابزار امن را انتخاب و اجرا می‌کند.
 */
export async function askAssistant(
  profile: AiProfile,
  question: string,
  history: AssistantHistoryMessage[] = [],
  deps: AssistantDeps = {},
): Promise<AssistantAnswer> {
  const cleanQuestion = question.trim()
  if (!cleanQuestion) throw new AiError('badRequest', 'سؤال خود را بنویسید.')
  const chat = deps.chat ?? chatCompletion
  const execute = deps.execute ?? executeTool

  const state: FallbackState = { usage: { ...EMPTY_USAGE }, results: [], fallback: false }
  const messages: ChatMessage[] = [
    {
      role: 'system',
      content: `${SYSTEM_PROMPT}\nامروز: ${formatJalali(Date.now(), 'long')}`,
    },
    ...history.slice(-6).map((message) => ({ role: message.role, content: message.content })),
    { role: 'user', content: cleanQuestion },
  ]

  try {
    for (let step = 0; step < 4; step += 1) {
      const response: ChatResult = await chat({
        profile,
        messages,
        tools: ASSISTANT_TOOLS as unknown as unknown[],
        toolChoice: 'auto',
        temperature: 0.2,
        maxTokens: 900,
        timeoutMs: 45000,
      })
      state.usage = addUsage(state.usage, response.usage)

      if (!response.toolCalls.length) {
        const text = response.content.trim()
        if (!text) throw new AiError('badResponse', 'پاسخ مدل متنی نداشت.')
        if (!state.results.length && looksLikeDataQuestion(cleanQuestion)) {
          // مدل بدون داده پاسخ داده؛ به روش امن محلی برمی‌گردیم تا عدد ساختگی نمایش داده نشود
          lockDownText()
          return await safeFallback(profile, cleanQuestion, chat, execute, state, history)
        }
        return {
          text,
          sources: dedupeSources(state.results.map((result) => result.source)),
          usedTools: Array.from(new Set(state.results.map((result) => result.name))),
          fallback: state.fallback,
          usage: state.usage,
        }
      }

      messages.push({
        role: 'assistant',
        content: response.content || null,
        tool_calls: response.toolCalls,
      })

      for (const call of response.toolCalls.slice(0, 3)) {
        const toolName = call.function.name
        if (!TOOL_NAMES.includes(toolName as ToolName)) {
          messages.push({
            role: 'tool',
            tool_call_id: call.id,
            name: toolName,
            content: JSON.stringify({ error: 'ابزار مجاز نیست' }),
          })
          continue
        }
        const args = parseArguments(call.function.arguments)
        const result = await execute(toolName, args)
        state.results.push(result)
        messages.push({
          role: 'tool',
          tool_call_id: call.id,
          name: toolName,
          content: JSON.stringify({
            summary: result.summary,
            source: result.source,
            data: result.data,
          }),
        })
      }
    }
  } catch (error) {
    if (isToolsUnsupported(error)) {
      return await safeFallback(profile, cleanQuestion, chat, execute, state, history)
    }
    return {
      text: describeAiError(error),
      sources: dedupeSources(state.results.map((result) => result.source)),
      usedTools: Array.from(new Set(state.results.map((result) => result.name))),
      fallback: false,
      usage: state.usage,
      error: aiErrorCode(error),
    }
  }

  if (state.results.length) {
    return answerFromResults(state.results, { ...state, fallback: true })
  }
  return await safeFallback(profile, cleanQuestion, chat, execute, state, history)
}

function lockDownText() {
  // صرفاً برای خوانایی جریان؛ کاری انجام نمی‌دهد
}

function isToolsUnsupported(error: unknown): boolean {
  if (!(error instanceof AiError)) return false
  if (error.code === 'tools') return true
  if (error.code === 'badRequest') {
    return /tool|function/i.test(error.detail ?? '')
  }
  return false
}

async function safeFallback(
  profile: AiProfile,
  question: string,
  chat: typeof chatCompletion,
  execute: typeof executeTool,
  state: FallbackState,
  history: AssistantHistoryMessage[],
): Promise<AssistantAnswer> {
  let plan: { tool: string; arguments: Record<string, unknown> } | null = null

  try {
    const planner = await chat({
      profile,
      messages: [
        {
          role: 'system',
          content: PLANNER_PROMPT.replace('{{TODAY}}', formatJalali(Date.now(), 'long')),
        },
        ...history.slice(-4).map((message) => ({ role: message.role, content: message.content })),
        { role: 'user', content: question },
      ],
      temperature: 0,
      maxTokens: 250,
      timeoutMs: 30000,
    })
    state.usage = addUsage(state.usage, planner.usage)
    const parsed = parseArguments(planner.content.replace(/^```(?:json)?/i, '').replace(/```$/i, '').trim())
    const tool = typeof parsed.tool === 'string' ? parsed.tool : ''
    if (TOOL_NAMES.includes(tool as ToolName)) {
      plan = {
        tool,
        arguments:
          parsed.arguments && typeof parsed.arguments === 'object'
            ? (parsed.arguments as Record<string, unknown>)
            : {},
      }
    }
  } catch {
    plan = null
  }

  if (!plan) plan = localPlan(question)

  const result = await execute(plan.tool, plan.arguments)
  state.results.push(result)
  state.fallback = true

  let explanation = ''
  try {
    const response = await chat({
      profile,
      messages: [
        { role: 'system', content: EXPLAIN_PROMPT },
        {
          role: 'user',
          content: `سؤال کاربر: ${question}\nمنبع: ${result.source.label} (${result.source.range})\nداده تأییدشده: ${JSON.stringify(
            result.data,
          )}\nخلاصه: ${result.summary}`,
        },
      ],
      temperature: 0.2,
      maxTokens: 450,
      timeoutMs: 30000,
    })
    state.usage = addUsage(state.usage, response.usage)
    explanation = response.content.trim()
  } catch {
    explanation = ''
  }

  return answerFromResults(state.results, state, explanation || result.summary)
}
