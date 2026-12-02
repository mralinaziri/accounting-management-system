import { db } from '../db/db'
import { createBackupJson } from './backup'
import { formatJalali } from './jalali'

const BACKUP_PREFIX = 'hesabdar-backup-'
const KEEP_VERSIONS = 7
const LAST_RUN_KEY = 'hesabdar:lastAutoBackup'
const DIR_NAME_KEY = 'hesabdar:backupDirName'

type DirectoryHandle = {
  name?: string
  queryPermission?: (options: { mode: string }) => Promise<PermissionState>
  requestPermission?: (options: { mode: string }) => Promise<PermissionState>
  getFileHandle: (name: string, options?: { create?: boolean }) => Promise<FileHandleLike>
  removeEntry: (name: string) => Promise<void>
  entries: () => AsyncIterableIterator<[string, { kind: string; name: string }]>
}

type FileHandleLike = {
  createWritable: () => Promise<{
    write: (data: string) => Promise<void>
    close: () => Promise<void>
  }>
}

export function isAutoBackupSupported(): boolean {
  return typeof window !== 'undefined' && 'showDirectoryPicker' in window
}

export async function pickBackupDirectory(): Promise<string | null> {
  if (!isAutoBackupSupported()) {
    throw new Error('مرورگر شما از انتخاب پوشه پشتیبانی نمی‌کند؛ از پشتیبان JSON استفاده کنید.')
  }
  const picker = (window as unknown as {
    showDirectoryPicker: () => Promise<DirectoryHandle>
  }).showDirectoryPicker
  const handle = await picker()
  const permission = await handle.requestPermission?.({ mode: 'readwrite' })
  if (permission && permission !== 'granted') {
    throw new Error('اجازه نوشتن در پوشه داده نشد')
  }
  await db.appState.put({ key: 'backupDirectory', value: handle })
  const name = handle.name ?? 'پوشه انتخاب‌شده'
  try {
    localStorage.setItem(DIR_NAME_KEY, name)
  } catch {
    // دسترسی به localStorage اختیاری است
  }
  return name
}

export async function getSavedDirectoryName(): Promise<string> {
  const record = await db.appState.get('backupDirectory')
  const handle = record?.value as DirectoryHandle | undefined
  if (handle?.name) return handle.name
  try {
    return localStorage.getItem(DIR_NAME_KEY) ?? ''
  } catch {
    return ''
  }
}

async function getDirectory(): Promise<DirectoryHandle | null> {
  const record = await db.appState.get('backupDirectory')
  return (record?.value as DirectoryHandle | undefined) ?? null
}

async function cleanupOldBackups(directory: DirectoryHandle) {
  const names: string[] = []
  for await (const [name, entry] of directory.entries()) {
    if (entry.kind === 'file' && name.startsWith(BACKUP_PREFIX) && name.endsWith('.json')) {
      names.push(name)
    }
  }
  names.sort()
  const stale = names.slice(0, Math.max(0, names.length - KEEP_VERSIONS))
  for (const name of stale) {
    try {
      await directory.removeEntry(name)
    } catch {
      // پاک‌سازی نسخه‌های قدیمی نباید پشتیبان جدید را خراب کند
    }
  }
}

export interface AutoBackupResult {
  ran: boolean
  message: string
}

/** پشتیبان خودکار روزانه در پوشه انتخاب‌شده؛ نگهداری ۷ نسخه آخر */
export async function runAutoBackup(force = false): Promise<AutoBackupResult> {
  const directory = await getDirectory()
  if (!directory) {
    return { ran: false, message: 'پوشه پشتیبان انتخاب نشده است.' }
  }
  if (!force) {
    let last = ''
    try {
      last = localStorage.getItem(LAST_RUN_KEY) ?? ''
    } catch {
      last = ''
    }
    if (last === formatJalali(Date.now())) {
      return { ran: false, message: 'پشتیبان امروز قبلاً گرفته شده است.' }
    }
  }
  const permission = await directory.queryPermission?.({ mode: 'readwrite' })
  if (permission && permission !== 'granted') {
    return {
      ran: false,
      message: 'برای پشتیبان‌گیری خودکار، یک‌بار پوشه را از تنظیمات انتخاب کنید تا دسترسی تأیید شود.',
    }
  }

  const json = await createBackupJson()
  const stamp = formatJalali(Date.now()).replace(/\//g, '-')
  const fileName = `${BACKUP_PREFIX}${stamp}.json`
  const fileHandle = await directory.getFileHandle(fileName, { create: true })
  const writable = await fileHandle.createWritable()
  await writable.write(json)
  await writable.close()
  await cleanupOldBackups(directory)
  try {
    localStorage.setItem(LAST_RUN_KEY, formatJalali(Date.now()))
  } catch {
    // اختیاری
  }
  return { ran: true, message: `پشتیبان در «${directory.name ?? 'پوشه'}» ذخیره شد.` }
}
