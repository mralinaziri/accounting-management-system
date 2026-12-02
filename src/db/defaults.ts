import type { AppSettings, Setting } from './types'

export const DEFAULT_SETTINGS: AppSettings = {
  storeName: 'فروشگاه لوازم خانگی',
  storePhone: '',
  storeAddress: '',
  currency: 'toman',
  commissionNormal: 1,
  commissionSelf: 3,
  commissionMode: 'replace',
  posList: ['ملت', 'رفاه'],
  pinHash: '',
  paymentMethods: ['cash', 'pos', 'cardToCard', 'bankTransfer', 'cheque', 'other'],
  autoBackup: false,
}

export function mergeSettings(rows: Setting[]): AppSettings {
  const merged: AppSettings = { ...DEFAULT_SETTINGS }
  for (const row of rows) {
    if (!(row.key in merged)) continue
    try {
      const value = JSON.parse(row.value)
      if (value === null || value === undefined) continue
      ;(merged as unknown as Record<string, unknown>)[row.key] = value
    } catch {
      // مقدار معیوب را نادیده بگیر و پیش‌فرض را نگه دار
    }
  }
  if (!Array.isArray(merged.paymentMethods) || merged.paymentMethods.length === 0) {
    merged.paymentMethods = [...DEFAULT_SETTINGS.paymentMethods]
  }
  return merged
}
