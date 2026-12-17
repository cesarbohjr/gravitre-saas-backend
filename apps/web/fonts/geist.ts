import localFont from 'next/font/local'

// Identical open-source Geist families, pinned to local upstream font bytes.
// Production and offline qualification use the same fonts without build-time egress.
export const geist = localFont({
  src: './geist/Geist-Variable.ttf',
  weight: '100 900',
  variable: '--font-geist',
  display: 'swap',
})

export const geistMono = localFont({
  src: './geist/GeistMono-Variable.ttf',
  weight: '100 900',
  variable: '--font-geist-mono',
  display: 'swap',
})
