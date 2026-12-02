import { db } from '../../db/db'
import type { AiProfile } from '../../db/types'
import { logAudit } from '../../db/queries'

const timestamp = () => Date.now()

export function maskApiKey(apiKey: string): string {
  const clean = (apiKey ?? '').trim()
  if (!clean) return ''
  if (clean.length <= 4) return '••••'
  return `••••••••${clean.slice(-4)}`
}

export function profileIsConfigured(profile: AiProfile | null | undefined): boolean {
  return !!profile?.baseUrl?.trim() && !!profile?.model?.trim()
}

export function sanitizeProfile(profile: AiProfile) {
  return {
    id: profile.id,
    name: profile.name,
    baseUrl: profile.baseUrl,
    model: profile.model,
    visionModel: profile.visionModel,
    active: profile.active,
  }
}

export async function listAiProfiles(): Promise<AiProfile[]> {
  return db.aiProfiles.orderBy('createdAt').toArray()
}

export async function getActiveAiProfile(): Promise<AiProfile | null> {
  const active = await db.aiProfiles.filter((profile) => profile.active).first()
  if (active) return active
  const first = await db.aiProfiles.orderBy('createdAt').first()
  return first ?? null
}

export interface AiProfileInput {
  id?: number
  name: string
  baseUrl: string
  model: string
  visionModel: string
  apiKey?: string
  active: boolean
}

/** ذخیره پروفایل؛ کلید خالی یعنی کلید قبلی حفظ شود. کلید خام هیچ‌جا لاگ نمی‌شود. */
export async function saveAiProfile(input: AiProfileInput): Promise<number> {
  const existing = input.id ? await db.aiProfiles.get(input.id) : undefined
  const all = await listAiProfiles()
  const baseUrl = input.baseUrl.trim().replace(/\/+$/, '')
  const apiKey = input.apiKey?.trim() ? input.apiKey.trim() : existing?.apiKey ?? ''
  const shouldBeActive = input.active || all.length === 0

  const profile: AiProfile = {
    name: input.name.trim() || input.model.trim() || 'پروفایل هوش مصنوعی',
    baseUrl,
    model: input.model.trim(),
    visionModel: input.visionModel.trim(),
    apiKey,
    active: shouldBeActive,
    createdAt: existing?.createdAt ?? timestamp(),
    updatedAt: timestamp(),
  }

  let id: number
  if (input.id) {
    await db.aiProfiles.update(input.id, profile)
    id = input.id
  } else {
    id = await db.aiProfiles.add(profile)
    profile.id = id
  }

  if (shouldBeActive) {
    await db.aiProfiles
      .filter((item) => item.id !== id && item.active)
      .modify({ active: false, updatedAt: timestamp() })
  } else {
    const activeExists = await db.aiProfiles.filter((item) => !!item.active).count()
    if (activeExists === 0) {
      await db.aiProfiles.update(id, { active: true })
    }
  }

  await logAudit('aiProfile', id, input.id ? 'update' : 'create', null, sanitizeProfile(profile))
  return id
}

export async function makeProfileActive(id: number): Promise<void> {
  const profile = await db.aiProfiles.get(id)
  if (!profile) throw new Error('پروفایل پیدا نشد')
  await db.aiProfiles
    .filter((item) => item.id !== id && item.active)
    .modify({ active: false, updatedAt: timestamp() })
  await db.aiProfiles.update(id, { active: true, updatedAt: timestamp() })
  await logAudit('aiProfile', id, 'activate', null, sanitizeProfile({ ...profile, active: true }))
}

export async function deleteAiProfile(id: number): Promise<void> {
  const profile = await db.aiProfiles.get(id)
  if (!profile) return
  await db.aiProfiles.delete(id)
  await logAudit('aiProfile', id, 'delete', sanitizeProfile(profile), null)
  if (profile.active) {
    const next = await db.aiProfiles.orderBy('createdAt').first()
    if (next?.id) await db.aiProfiles.update(next.id, { active: true, updatedAt: timestamp() })
  }
}
