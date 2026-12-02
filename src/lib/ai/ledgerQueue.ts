import { db } from '../../db/db'
import { processImageFile } from '../images'
import { getActiveAiProfile } from './profiles'
import { extractLedgerFromImage, type ExtractedLedgerRow } from './extract'
import { AiError, describeAiError } from './client'
import { recordAiRequest } from './usage'
import {
  createImportPage,
  getAttachment,
  replaceImportRows,
  saveAttachment,
  updateImportPage,
} from '../../db/aiData'

let running = false

export interface QueueResult {
  processed: number
  failed: number
  skipped: boolean
}

/** افزودن عکس به صف ورود؛ فقط ردیف پیش‌نویس ساخته می‌شود، نه فاکتور */
export async function enqueueLedgerImages(files: File[]): Promise<number[]> {
  const ids: number[] = []
  for (const file of files) {
    const image = await processImageFile(file)
    const attachmentId = await saveAttachment(image, 'ledger')
    const pageId = await createImportPage(attachmentId, image.fileName)
    ids.push(pageId)
  }
  return ids
}

/** پردازش ترتیبی صفحات در انتظار با مدل بینایی */
export async function processPendingImportPages(): Promise<QueueResult> {
  if (running) return { processed: 0, failed: 0, skipped: true }
  running = true
  const result: QueueResult = { processed: 0, failed: 0, skipped: false }
  try {
    const profile = await getActiveAiProfile()
    const pages = await db.importPages.where('status').equals('pending').sortBy('createdAt')
    if (!pages.length) return result
    if (!profile) {
      for (const page of pages) {
        await updateImportPage(page.id!, {
          status: 'error',
          error: 'پروفایل هوش مصنوعی فعالی تنظیم نشده است. از تنظیمات هوش مصنوعی یک پروفایل بسازید.',
        })
      }
      result.failed = pages.length
      return result
    }

    for (const page of pages) {
      await updateImportPage(page.id!, { status: 'processing', error: '' })
      const started = Date.now()
      try {
        const attachment = await getAttachment(page.attachmentId)
        if (!attachment) throw new Error('عکس این صفحه پیدا نشد')
        const extraction = await extractLedgerFromImage(profile, attachment.compressedDataUrl)
        await replaceImportRows(page.id!, extraction.rows)
        await updateImportPage(page.id!, {
          status: 'done',
          rawResponse: extraction.raw.slice(0, 20000),
        })
        await recordAiRequest({
          kind: 'ledger',
          profile,
          model: profile.model,
          status: 'success',
          usage: extraction.usage,
          durationMs: Date.now() - started,
        })
        result.processed += 1
      } catch (error) {
        const message =
          error instanceof AiError
            ? error.message
            : error instanceof Error
              ? error.message
              : 'پردازش عکس انجام نشد'
        await updateImportPage(page.id!, { status: 'error', error: message })
        await recordAiRequest({
          kind: 'ledger',
          profile,
          model: profile.model,
          status: 'error',
          errorCode: error instanceof AiError ? error.code : 'badResponse',
          durationMs: Date.now() - started,
        })
        void describeAiError(error)
        result.failed += 1
      }
    }
    return result
  } finally {
    running = false
  }
}

export async function retryImportPage(pageId: number): Promise<void> {
  await updateImportPage(pageId, { status: 'pending', error: '' })
  await processPendingImportPages()
}

export function parseLedgerRaw(raw: string): ExtractedLedgerRow[] {
  // خروجی خام برای عیب‌یابی در صفحه بازبینی نگه داشته می‌شود
  try {
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}
