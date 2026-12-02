import { useMemo } from 'react'
import { useLiveQuery } from 'dexie-react-hooks'
import { db } from '../db/db'
import { mergeSettings } from '../db/defaults'
import type { AppSettings } from '../db/types'

/** تنظیمات زنده از دیتابیس؛ تا زمان بارگذاری null برمی‌گرداند */
export function useSettings(): AppSettings | null {
  const rows = useLiveQuery(() => db.settings.toArray(), [])
  return useMemo(() => (rows ? mergeSettings(rows) : null), [rows])
}
