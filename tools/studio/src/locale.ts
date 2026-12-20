import { en } from './messages'

export type Language = 'zh-CN' | 'en'
export type Theme = 'light' | 'dark'
export type Appearance = { language: Language; theme: Theme; compact: boolean }
const key = 'ssstudio.appearance.v1'

// Only presentation preferences are retained. Project data, paths and device
// details never enter the appearance store. Storage can be disabled by the host.
export const appearance: Appearance = { language: 'zh-CN', theme: 'light', compact: false }

export function applyAppearance(value: unknown, persist = false) {
  if (value && typeof value === 'object') {
    const v = value as Partial<Appearance>
    if (v.language === 'zh-CN' || v.language === 'en') appearance.language = v.language
    if (v.theme === 'light' || v.theme === 'dark') appearance.theme = v.theme
    if (typeof v.compact === 'boolean') appearance.compact = v.compact
  }
  document.documentElement.lang = appearance.language
  document.documentElement.dataset.theme = appearance.theme
  if (persist) {
    try {
      localStorage.setItem(key, JSON.stringify(appearance))
    } catch {
      // A restricted WebView can still use both themes in memory.
    }
  }
}
try {
  applyAppearance(JSON.parse(localStorage.getItem(key) || 'null'))
} catch {
  applyAppearance(null)
}

// Only pass source literals here. Values supplied by the project and CLI
// transcripts are displayed verbatim, escaped independently by the caller.
export function tr(message: keyof typeof en): string {
  return appearance.language === 'en' ? en[message] : message
}

const nouns = { 应用: 'app', 主题: 'topic', 连线: 'link', 线程: 'thread', 端口: 'port' } as const
export function count(n: number, name: keyof typeof nouns) {
  const word = appearance.language === 'en' ? nouns[name] + (n === 1 ? '' : 's') : name
  return String(n) + ' ' + word
}
