/** هش ساده PIN به‌صورت محلی (SHA-256) — PIN خام ذخیره نمی‌شود */
export async function hashPin(pin: string): Promise<string> {
  const data = new TextEncoder().encode(`hesabdar-foroush::${pin}`)
  const digest = await crypto.subtle.digest('SHA-256', data)
  return Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, '0'))
    .join('')
}

export function normalizePin(input: string): string {
  return input
    .replace(/[۰-۹]/g, (c) => String('۰۱۲۳۴۵۶۷۸۹'.indexOf(c)))
    .replace(/[٠-٩]/g, (c) => String('٠١٢٣٤٥٦٧٨٩'.indexOf(c)))
    .replace(/\D/g, '')
}
