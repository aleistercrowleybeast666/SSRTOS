import { tr } from './locale'
import { Json } from './api'
import { icon } from './icons'
import { Job, state, dirty, showError } from './state'

export const esc = (value: unknown) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!,
  )
type Control = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement
const actions = new Map<number, Job>()
const fields = new Map<number, { input: (el: Control) => void; render: boolean }>()
let seq = 0
export function resetWidgets() {
  actions.clear()
  fields.clear()
  seq = 0
}
export function action(cb: Job) {
  const id = ++seq
  actions.set(id, cb)
  return `data-act="${id}"`
}
export function bind(cb: (el: Control) => void, render = false) {
  const id = ++seq
  fields.set(id, { input: cb, render })
  return `data-field="${id}"`
}
export function installWidgets() {
  document.addEventListener('click', async (e) => {
    const button = (e.target as Element).closest<HTMLElement>('[data-act]')
    if (
      !button ||
      button.matches(':disabled') ||
      (state.busy && !button.hasAttribute('data-allow-busy'))
    )
      return
    try {
      await actions.get(Number(button.dataset.act))?.()
    } catch (err) {
      showError(err)
    }
  })
  document.addEventListener('input', (e) => {
    const el = e.target as Control
    const key = Number(el.dataset.field)
    if (!key || state.busy) return
    try {
      fields.get(key)?.input(el)
    } catch (err) {
      showError(err)
    }
  })
  document.addEventListener('change', (e) => {
    const el = e.target as Control
    if (fields.get(Number(el.dataset.field))?.render) {
      // Keep the target of a simultaneous mouse click alive.
      if (el instanceof HTMLSelectElement || (el instanceof HTMLInputElement && el.type === 'checkbox'))
        state.render()
      else
        setTimeout(() => {
          if (el.isConnected && !state.busy) state.render()
        }, 150)
    }
  })
}
export type ButtonOptions = {
  icon?: string
  kind?: string
  title?: string
  disabled?: boolean
  id?: string
  busy?: boolean
}
export function btn(label: string, cb: Job, options: ButtonOptions = {}) {
  return `<button type="button" class="btn ${esc(options.kind)}" ${action(cb)} ${options.id ? `data-id="${esc(options.id)}"` : ''} ${options.disabled ? 'disabled' : ''} ${options.busy ? 'data-allow-busy' : ''}
    title="${esc(options.title ?? label)}" aria-label="${esc(options.title ?? label)}">${options.icon ? icon(options.icon, 16) : ''}${esc(label)}</button>`
}
export const del = (cb: Job, title = tr('删除')) =>
  btn('', cb, { icon: 'trash', kind: 'quiet square danger', title })
export const add = (label: string, cb: Job) => btn(label, cb, { icon: 'new', kind: 'soft small' })
export const stack = (...html: string[]) => `<div class="stack">${html.join('')}</div>`
export const grid = (...html: string[]) => `<div class="grid">${html.join('')}</div>`
export const row = (...html: string[]) => `<div class="row">${html.join('')}</div>`
export const tools = (...html: string[]) => `<div class="tools">${html.join('')}</div>`
export const note = (s: string, kind = '') =>
  `<div class="note ${kind}">${icon(kind === 'warn' ? 'warn' : 'info', 16)}<span>${esc(s)}</span></div>`
export const tag = (s: unknown, kind = '') => `<span class="tag ${kind}">${esc(s)}</span>`
export const blank = (s: string) => `<div class="blank">${esc(s)}</div>`
export const heading = (title: string, explain = '', more = '') =>
  `<div class="section-head"><div><h2>${esc(title)}</h2>${explain ? `<p>${esc(explain)}</p>` : ''}</div>${more}</div>`
export function panel(name: string, body: string, extra = '', sub = '', kind = '') {
  return `<section class="panel ${kind}">${name ? heading(name, sub, extra) : ''}${body}</section>`
}
export function table(titles: string[], rows: string[][], empty = tr('暂无记录')) {
  return !rows.length
    ? blank(empty)
    : `<div class="table-wrap"><table><thead><tr>${titles.map((s) => `<th>${esc(s)}</th>`).join('')}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
}
export function stat(name: string, value: string, sub = '', kind = '') {
  return `<div class="stat ${kind}"><span>${esc(name)}</span><strong>${esc(value)}</strong>${sub ? `<small>${esc(sub)}</small>` : ''}</div>`
}

type FieldOptions = {
  type?: 'text' | 'number' | 'nullable' | 'strings' | 'optional' | 'hex'
  unit?: string
  choices?: string[]
  choiceLabels?: Record<string, string>
  disabled?: boolean
  render?: boolean
  local?: boolean
  title?: string
  placeholder?: string
  min?: number
  max?: number
  onChange?: (value: any, previous: any) => void
}
export function input(obj: Json, key: string, opt: FieldOptions = {}) {
  const value = obj[key]
  const type =
    opt.type ?? (typeof value === 'number' ? 'number' : Array.isArray(value) ? 'strings' : 'text')
  const numeric = type === 'number' || type === 'nullable'
  const desc = opt.title ?? key
  const attr = bind((el) => {
    const old = obj[key]
    let v: any = el.value
    if (type === 'strings')
      v = v
        .split(',')
        .map((s: string) => s.trim())
        .filter(Boolean)
    else if (type === 'optional') v = v || null
    else if (numeric || type === 'hex') {
      if (!v && type === 'nullable') v = null
      else {
        const n = Number(v)
        v = Number.isSafeInteger(n) && v.trim().length ? n : null
      }
    }
    obj[key] = v
    opt.onChange?.(v, old)
    if (!opt.local) dirty()
  }, opt.render)
  const common = `${attr} data-key="${esc(key)}" title="${esc(desc)}" aria-label="${esc(desc)}" ${opt.disabled ? 'disabled' : ''}`
  let html = ''
  if (opt.choices) {
    const options = opt.choices.includes(String(value ?? ''))
      ? opt.choices
      : [String(value ?? ''), ...opt.choices]
    html = `<select ${common}>${options.map((s) => `<option value="${esc(s)}" ${s === (value ?? '') ? 'selected' : ''}>${esc(opt.choiceLabels?.[s] ?? (s || opt.placeholder || tr('未指定')))}</option>`).join('')}</select>`
  } else {
    const display =
      type === 'strings'
        ? value.join(', ')
        : type === 'hex' && value != null
          ? '0x' + value.toString(16)
          : value
    html = `<input ${common} type="${numeric ? 'number' : 'text'}" ${numeric ? `min="${opt.min ?? 0}" max="${opt.max ?? 4294967295}" step="1"` : ''} value="${esc(display)}" placeholder="${esc(opt.placeholder ?? (type === 'nullable' ? tr('未声明') : ''))}" autocomplete="off" spellcheck="false">`
  }
  return opt.unit ? `<span class="unit">${html}<small>${esc(opt.unit)}</small></span>` : html
}
export function field(label: string, obj: Json, key: string, opt: FieldOptions = {}) {
  return `<label class="field"><span>${esc(label)}</span>${input(obj, key, { title: label, ...opt })}</label>`
}
export function toggle(label: string, obj: Json, key: string, detail = '', opt: FieldOptions = {}) {
  return `<label class="toggle ${opt.disabled ? 'disabled' : ''}"><span>${esc(label)}${detail ? `<small>${esc(detail)}</small>` : ''}</span><input data-key="${esc(key)}" type="checkbox" ${obj[key] ? 'checked' : ''} ${opt.disabled ? 'disabled' : ''} ${bind(
    (el) => {
      const before = obj[key]
      obj[key] = (el as HTMLInputElement).checked
      opt.onChange?.(obj[key], before)
      if (!opt.local) dirty()
    },
    opt.render,
  )}><i></i></label>`
}
export function checks(values: string[], choices: string[], disabled = false, onChange?: () => void) {
  return `<div class="checks">${choices
    .map(
      (name) =>
        `<label><input type="checkbox" ${disabled ? 'disabled' : ''} ${values.includes(name) ? 'checked' : ''} ${bind(
          (el) => {
            if ((el as HTMLInputElement).checked) {
              if (!values.includes(name)) values.push(name)
            } else if (values.includes(name)) values.splice(values.indexOf(name), 1)
            onChange?.()
            dirty()
          },
          !!onChange,
        )}>${esc(name)}</label>`,
    )
    .join('')}</div>`
}
export function tabbar(tabs: [string, string][], active: string, cb: (id: string) => void) {
  return `<div class="tabs">${tabs.map(([id, label]) => `<button type="button" class="${id === active ? 'active' : ''}" ${action(() => cb(id))}>${esc(label)}</button>`).join('')}</div>`
}
