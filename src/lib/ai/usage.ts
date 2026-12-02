import { db } from '../../db/db'
import type { AiProfile, AiRequestKind, AiRequestLog } from '../../db/types'
import type { AiUsage } from './client'

const MAX_HISTORY = 500

export interface RecordAiRequestInput {
  kind: AiRequestKind
  profile?: AiProfile | null
  model: string
  status: 'success' | 'error'
  errorCode?: string
  usage?: AiUsage
  durationMs: number
}

/** ثبت مصرف بدون هیچ‌گونه کلید یا هدر احراز هویت */
export async function recordAiRequest(input: RecordAiRequestInput): Promise<void> {
  try {
    const entry: AiRequestLog = {
      kind: input.kind,
      profileId: input.profile?.id,
      profileName: input.profile?.name ?? '',
      model: input.model,
      status: input.status,
      errorCode: input.errorCode,
      tokens: input.usage?.totalTokens ?? 0,
      promptTokens: input.usage?.promptTokens ?? 0,
      completionTokens: input.usage?.completionTokens ?? 0,
      durationMs: Math.max(0, Math.round(input.durationMs)),
      createdAt: Date.now(),
    }
    await db.aiRequests.add(entry)
    const count = await db.aiRequests.count()
    if (count > MAX_HISTORY) {
      const stale = await db.aiRequests
        .orderBy('createdAt')
        .limit(count - MAX_HISTORY)
        .primaryKeys()
      await db.aiRequests.bulkDelete(stale)
    }
  } catch {
    // ثبت مصرف نباید مانع کار اصلی شود
  }
}

export interface UsageStats {
  requests: number
  successes: number
  errors: number
  promptTokens: number
  completionTokens: number
  totalTokens: number
  byKind: Array<{ kind: AiRequestKind; label: string; requests: number; tokens: number }>
}

export const AI_KIND_LABELS: Record<AiRequestKind, string> = {
  test: 'تست اتصال',
  ledger: 'خواندن دفتر',
  receipt: 'خواندن رسید',
  assistant: 'دستیار',
  quickEntry: 'ثبت سریع',
  reminder: 'پیام یادآوری',
  summary: 'خلاصه ماهانه',
}

export async function getUsageStats(): Promise<UsageStats> {
  const rows = await db.aiRequests.toArray()
  const byKindMap = new Map<AiRequestKind, { requests: number; tokens: number }>()
  let promptTokens = 0
  let completionTokens = 0
  let totalTokens = 0
  let successes = 0
  for (const row of rows) {
    promptTokens += row.promptTokens
    completionTokens += row.completionTokens
    totalTokens += row.tokens
    if (row.status === 'success') successes += 1
    const entry = byKindMap.get(row.kind) ?? { requests: 0, tokens: 0 }
    entry.requests += 1
    entry.tokens += row.tokens
    byKindMap.set(row.kind, entry)
  }
  return {
    requests: rows.length,
    successes,
    errors: rows.length - successes,
    promptTokens,
    completionTokens,
    totalTokens,
    byKind: Array.from(byKindMap.entries())
      .map(([kind, value]) => ({ kind, label: AI_KIND_LABELS[kind], ...value }))
      .sort((a, b) => b.requests - a.requests),
  }
}

export async function getAiHistory(limit = 100): Promise<AiRequestLog[]> {
  return db.aiRequests.orderBy('createdAt').reverse().limit(limit).toArray()
}

export async function clearAiHistory(): Promise<void> {
  await db.aiRequests.clear()
}
