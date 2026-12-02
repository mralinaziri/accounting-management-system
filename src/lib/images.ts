export interface ProcessedImage {
  fileName: string
  mimeType: string
  originalDataUrl: string
  compressedDataUrl: string
  width: number
  height: number
  size: number
}

export function fileToDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result ?? ''))
    reader.onerror = () => reject(new Error('خواندن فایل عکس ممکن نشد'))
    reader.readAsDataURL(file)
  })
}

export function loadImageElement(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image()
    image.onload = () => resolve(image)
    image.onerror = () => reject(new Error('این فرمت عکس در مرورگر باز نشد؛ JPG یا PNG استفاده کنید.'))
    image.src = src
  })
}

/**
 * فشرده‌سازی برای ارسال به سرویس هوش مصنوعی.
 * عکس اصلی جداگانه ذخیره می‌شود تا خوانایی سند حفظ شود.
 */
export async function compressDataUrl(
  dataUrl: string,
  maxDimension = 1600,
  quality = 0.82,
): Promise<{ dataUrl: string; width: number; height: number; size: number }> {
  const image = await loadImageElement(dataUrl)
  const ratio = Math.min(1, maxDimension / Math.max(image.naturalWidth, image.naturalHeight))
  const width = Math.max(1, Math.round(image.naturalWidth * ratio))
  const height = Math.max(1, Math.round(image.naturalHeight * ratio))
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const context = canvas.getContext('2d')
  if (!context) throw new Error('پردازش عکس در این مرورگر ممکن نشد')
  context.fillStyle = '#ffffff'
  context.fillRect(0, 0, width, height)
  context.drawImage(image, 0, 0, width, height)
  const compressed = canvas.toDataURL('image/jpeg', quality)
  return {
    dataUrl: compressed,
    width,
    height,
    size: Math.round((compressed.length * 3) / 4),
  }
}

const MAX_FILE_BYTES = 20 * 1024 * 1024

export async function processImageFile(file: File): Promise<ProcessedImage> {
  if (!file.type.startsWith('image/')) {
    throw new Error('فقط فایل عکس (JPG، PNG یا اسکرین‌شات) پذیرفته می‌شود')
  }
  if (file.size > MAX_FILE_BYTES) {
    throw new Error('حجم عکس بیش از ۲۰ مگابایت است')
  }
  const originalDataUrl = await fileToDataUrl(file)
  const compressed = await compressDataUrl(originalDataUrl)
  return {
    fileName: file.name || 'image.jpg',
    mimeType: file.type || 'image/jpeg',
    originalDataUrl,
    compressedDataUrl: compressed.dataUrl,
    width: compressed.width,
    height: compressed.height,
    size: compressed.size,
  }
}
