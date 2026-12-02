import { deflateSync } from 'node:zlib'
import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const outDir = resolve(dirname(fileURLToPath(import.meta.url)), '..', 'public', 'icons')
mkdirSync(outDir, { recursive: true })

const crcTable = (() => {
  const t = new Uint32Array(256)
  for (let n = 0; n < 256; n++) {
    let c = n
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    t[n] = c >>> 0
  }
  return t
})()

function crc32(buf) {
  let c = 0xffffffff
  for (let i = 0; i < buf.length; i++) c = crcTable[(c ^ buf[i]) & 0xff] ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}

function chunk(type, data) {
  const len = Buffer.alloc(4)
  len.writeUInt32BE(data.length)
  const t = Buffer.from(type, 'ascii')
  const crc = Buffer.alloc(4)
  crc.writeUInt32BE(crc32(Buffer.concat([t, data])))
  return Buffer.concat([len, t, data, crc])
}

function png(width, height, rgba) {
  const sig = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10])
  const ihdr = Buffer.alloc(13)
  ihdr.writeUInt32BE(width, 0)
  ihdr.writeUInt32BE(height, 4)
  ihdr[8] = 8
  ihdr[9] = 6
  const raw = Buffer.alloc((width * 4 + 1) * height)
  for (let y = 0; y < height; y++) {
    raw[y * (width * 4 + 1)] = 0
    rgba.copy(raw, y * (width * 4 + 1) + 1, y * width * 4, (y + 1) * width * 4)
  }
  return Buffer.concat([
    sig,
    chunk('IHDR', ihdr),
    chunk('IDAT', deflateSync(raw, { level: 9 })),
    chunk('IEND', Buffer.alloc(0)),
  ])
}

const TEAL = [15, 118, 110]
const WHITE = [255, 255, 255]
const AMBER = [245, 158, 11]

function renderIcon(size, paddingScale) {
  const ss = 3
  const S = size * ss
  const px = new Uint8Array(S * S * 4)
  for (let i = 0; i < S * S; i++) {
    px[i * 4] = TEAL[0]
    px[i * 4 + 1] = TEAL[1]
    px[i * 4 + 2] = TEAL[2]
    px[i * 4 + 3] = 255
  }

  // map unit coordinates into the safe zone
  const map = (v) => (0.5 + (v - 0.5) * paddingScale) * S

  const roundRect = (x0, y0, x1, y1, radius, color) => {
    const L = map(x0)
    const T = map(y0)
    const R = map(x1)
    const B = map(y1)
    const r = (radius * paddingScale) * S
    const xa = Math.max(0, Math.floor(L))
    const xb = Math.min(S - 1, Math.ceil(R))
    const ya = Math.max(0, Math.floor(T))
    const yb = Math.min(S - 1, Math.ceil(B))
    for (let y = ya; y <= yb; y++) {
      for (let x = xa; x <= xb; x++) {
        const cx = Math.min(Math.max(x, L + r), R - r)
        const cy = Math.min(Math.max(y, T + r), B - r)
        const dx = x - cx
        const dy = y - cy
        if (dx * dx + dy * dy <= r * r) {
          const i = (y * S + x) * 4
          px[i] = color[0]
          px[i + 1] = color[1]
          px[i + 2] = color[2]
          px[i + 3] = 255
        }
      }
    }
  }

  const circle = (cx, cy, radius, color) => {
    const Cx = map(cx)
    const Cy = map(cy)
    const r = radius * paddingScale * S
    for (let y = Math.max(0, Math.floor(Cy - r)); y <= Math.min(S - 1, Math.ceil(Cy + r)); y++) {
      for (let x = Math.max(0, Math.floor(Cx - r)); x <= Math.min(S - 1, Math.ceil(Cx + r)); x++) {
        const dx = x - Cx
        const dy = y - Cy
        if (dx * dx + dy * dy <= r * r) {
          const i = (y * S + x) * 4
          px[i] = color[0]
          px[i + 1] = color[1]
          px[i + 2] = color[2]
          px[i + 3] = 255
        }
      }
    }
  }

  // receipt / ledger sheet
  roundRect(0.27, 0.19, 0.73, 0.81, 0.07, WHITE)
  // ledger lines
  roundRect(0.36, 0.32, 0.64, 0.355, 0.017, TEAL)
  roundRect(0.36, 0.41, 0.64, 0.445, 0.017, TEAL)
  roundRect(0.36, 0.50, 0.55, 0.535, 0.017, TEAL)
  // coin
  circle(0.69, 0.70, 0.15, AMBER)
  circle(0.69, 0.70, 0.095, WHITE)
  circle(0.69, 0.70, 0.062, AMBER)

  // downsample with box filter
  const out = Buffer.alloc(size * size * 4)
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      let r = 0
      let g = 0
      let b = 0
      for (let sy = 0; sy < ss; sy++) {
        for (let sx = 0; sx < ss; sx++) {
          const i = (((y * ss + sy) * S) + (x * ss + sx)) * 4
          r += px[i]
          g += px[i + 1]
          b += px[i + 2]
        }
      }
      const n = ss * ss
      const o = (y * size + x) * 4
      out[o] = Math.round(r / n)
      out[o + 1] = Math.round(g / n)
      out[o + 2] = Math.round(b / n)
      out[o + 3] = 255
    }
  }
  return png(size, size, out)
}

const targets = [
  ['icon-192.png', 192, 0.92],
  ['icon-512.png', 512, 0.92],
  ['maskable-512.png', 512, 0.74],
  ['apple-touch-icon.png', 180, 0.92],
]

for (const [name, size, scale] of targets) {
  const file = resolve(outDir, name)
  writeFileSync(file, renderIcon(size, scale))
  console.log('wrote', file)
}
