import * as XLSX from 'xlsx'
import { jalaliInputValue } from './jalali'

export type SheetRow = Record<string, string | number>

export interface SheetData {
  name: string
  rows: SheetRow[]
}

function todaySuffix(): string {
  return jalaliInputValue(Date.now()).replace(/\//g, '-')
}

export function downloadBlob(filename: string, blob: Blob): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 4000)
}

/** خروجی اکسل چند شیتی */
export function exportExcel(baseName: string, sheets: SheetData[]): void {
  const workbook = XLSX.utils.book_new()
  const used = new Set<string>()

  for (const sheet of sheets) {
    let name = (sheet.name || 'Sheet').slice(0, 31)
    let counter = 2
    while (used.has(name)) {
      const suffix = ` ${counter}`
      name = `${(sheet.name || 'Sheet').slice(0, 31 - suffix.length)}${suffix}`
      counter += 1
    }
    used.add(name)

    const rows: SheetRow[] = sheet.rows.length ? sheet.rows : [{ توضیح: 'داده‌ای وجود ندارد' }]
    const worksheet = XLSX.utils.json_to_sheet(rows)
    const keys = Object.keys(rows[0])
    worksheet['!cols'] = keys.map((key) => ({
      wch: Math.min(40, Math.max(12, key.length + 4, ...rows.map((r) => String(r[key] ?? '').length + 2))),
    }))
    XLSX.utils.book_append_sheet(workbook, worksheet, name)
  }

  XLSX.writeFile(workbook, `${baseName}-${todaySuffix()}.xlsx`)
}

/** خروجی CSV (با BOM برای نمایش صحیح فارسی در اکسل) */
export function exportCsv(baseName: string, rows: SheetRow[]): void {
  const worksheet = XLSX.utils.json_to_sheet(rows.length ? rows : [{ توضیح: 'داده‌ای وجود ندارد' }])
  const csv = XLSX.utils.sheet_to_csv(worksheet)
  downloadBlob(
    `${baseName}-${todaySuffix()}.csv`,
    new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' }),
  )
}

export function printArea(): void {
  window.print()
}

export function downloadJson(filename: string, json: string): void {
  downloadBlob(filename, new Blob([json], { type: 'application/json;charset=utf-8' }))
}
