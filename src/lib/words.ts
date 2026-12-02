const ONES = [
  '',
  'یک',
  'دو',
  'سه',
  'چهار',
  'پنج',
  'شش',
  'هفت',
  'هشت',
  'نه',
  'ده',
  'یازده',
  'دوازده',
  'سیزده',
  'چهارده',
  'پانزده',
  'شانزده',
  'هفده',
  'هجده',
  'نوزده',
]

const TENS = ['', '', 'بیست', 'سی', 'چهل', 'پنجاه', 'شصت', 'هفتاد', 'هشتاد', 'نود']

const HUNDREDS = [
  '',
  'صد',
  'دویست',
  'سیصد',
  'چهارصد',
  'پانصد',
  'ششصد',
  'هفتصد',
  'هشتصد',
  'نهصد',
]

const SCALES = ['', ' هزار', ' میلیون', ' میلیارد', ' هزار میلیارد']

function threeDigitWords(value: number): string {
  const parts: string[] = []
  const hundreds = Math.floor(value / 100)
  const rest = value % 100
  if (hundreds > 0) parts.push(HUNDREDS[hundreds])
  if (rest > 0) {
    if (rest < 20) parts.push(ONES[rest])
    else {
      const tens = Math.floor(rest / 10)
      const ones = rest % 10
      parts.push(ones > 0 ? `${TENS[tens]} و ${ONES[ones]}` : TENS[tens])
    }
  }
  return parts.join(' و ')
}

/** مبلغ را به حروف فارسی تبدیل می‌کند (بخش صحیح؛ اعشار به‌صورت «و x صدم») */
export function numberToPersianWords(value: number): string {
  if (!Number.isFinite(value)) return ''
  const negative = value < 0
  const absolute = Math.abs(value)
  let integer = Math.floor(absolute)
  const fraction = Math.round((absolute - integer) * 100)

  if (integer === 0 && fraction === 0) return 'صفر'

  const groups: string[] = []
  let scaleIndex = 0
  while (integer > 0 && scaleIndex < SCALES.length) {
    const chunk = integer % 1000
    if (chunk > 0) {
      groups.unshift(`${threeDigitWords(chunk)}${SCALES[scaleIndex]}`)
    }
    integer = Math.floor(integer / 1000)
    scaleIndex += 1
  }

  let result = groups.join(' و ')
  if (!result) result = 'صفر'
  if (fraction > 0) result += ` و ${numberToPersianWords(fraction)} صدم`
  return negative ? `منفی ${result}` : result
}

export function amountInWords(value: number): string {
  if (!Number.isFinite(value) || value === 0) return ''
  return numberToPersianWords(Math.round(value))
}
