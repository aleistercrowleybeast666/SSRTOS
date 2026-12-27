import { initialCamera } from './map-view'
import { tr } from './locale'
import { Model, Raw, Json, Snapshot, signal, cleanError, CliError } from './api'
export type Job = () => void | Promise<void>
export const pages = () =>
  [
    ['structure', 'layout', tr('工程结构'), 'Structure'],
    ['drivers', 'circuit', tr('驱动与授权'), 'Drivers & grants'],
    ['hardware', 'chip', tr('硬件'), 'Hardware'],
    ['clock', 'time', tr('时钟树'), 'Clock tree'],
    ['migration', 'circuit', tr('工程与驱动'), 'Port & drivers'],
    ['pcb', 'circuit', tr('引脚与外设'), 'PCB'],
    ['kernel', 'kernel', tr('内核'), 'Kernel'],
    ['apps', 'apps', tr('应用与线程'), 'Applications'],
    ['connections', 'wire', tr('应用连接'), 'Connections'],
    ['permissions', 'lock', tr('资源权限'), 'Permissions'],
    ['timing', 'time', tr('时间调度'), 'Timing'],
    ['services', 'service', tr('系统服务'), 'Services'],
    ['code', 'file', tr('代码'), 'Code'],
    ['build', 'build', tr('构建'), 'Build'],
    ['environment', 'build', tr('开发环境'), 'Environment'],
    ['verify', 'shield', tr('验证结果'), 'Verification'],
    ['analysis', 'bar', tr('资源分析'), 'Analysis'],
    ['debug', 'debug', tr('调试与串口'), 'Debug'],
    ['toml', 'file', tr('配置源码'), 'TOML'],
  ] as const
export type Page = ReturnType<typeof pages>[number][0]
export function pageName(id: string) {
  return pages().find((p) => p[0] === id)?.[2] ?? ''
}
export const state = {
  path: '',
  host: '',
  page: 'structure' as Page,
  camera: initialCamera(),
  showInspector: true,
  focusTopic: '',
  driverFocus: '',
  sidebar: true,
  revision: '',
  raw: { hardware: '', system: '' } as Raw,
  rawFile: 'system' as keyof Raw,
  isText: false,
  model: undefined as unknown as Model,
  catalog: {} as Json,
  preview: undefined as Snapshot | undefined,
  dirty: false,
  sourceDirty: false,
  version: 0,
  checking: false,
  error: '',
  diagnostic: null as Json | null,
  busy: '',
  toast: '',
  diskStale: false,
  notice: '' as '' | Parameters<typeof tr>[0],
  selectedApp: 0,
  appTab: 'threads',
  driverManifest: 'driver.toml',
  driverGrant: false,
  driverPlan: null as Json | null,
  sim: false,
  showNew: false,
  report: null as Json | null,
  observation: null as Json | null,
  impact: null as Json | null,
  realtime: null as Json | null,
  realtimeFailed: false,
  traceDigest: '',
  traceStep: 0,
  doctor: null as Json | null,
  verified: null as Json | null,
  checkError: null as Json | null,
  portCheck: null as Json | null,
  logs: [] as string[],
  last: null as Json | null,
  ioc: null as Json | null,
  iocBoard: {} as Json,
  iocPrefer: '',
  iocChoice: '',
  bindingName: '',
  bindingDevice: '',
  positions: new Map<string, { x: number; y: number }>(),
  selectedLink: -1,
  wireSource: '',
  connectorTarget: '',
  topicName: '',
  bench: {
    target: '',
    port: '',
    baud: 115200,
    seconds: 4,
    probe: '',
    send: '',
    confirm: '',
    adapter: 'stlink',
    halt: false,
  },
  terminal: '',
  newName: 'my_control',
  template: 'minimal',
  sharedSdk: false,
  appFolders: true,
  loadProject: async () => {},
  starterMcu: '',
  newDevice: '',
  newPin: '',
  newExternal: '',
  newFile: '',
  render: () => {},
  status: () => {},
  schedule: () => {},
  navigate: async (_page: Page) => {},
  command: async (_name: string, _options?: Json) => {},
  confirm: async (_title: string, _detail: string, _button: string) => false,
}
export const $ = <T extends Element = HTMLElement>(selector: string) => document.querySelector<T>(selector)!
export const all = <T extends Element = HTMLElement>(selector: string) => [
  ...document.querySelectorAll<T>(selector),
]
export const model = () => state.model
export const protectedMode = () => model()?.system.mode === 'Protected'
export const currentApp = () => model().system.apps[state.selectedApp]
export const names = () => model().system.apps.map((a) => a.name)
export const profile = (): Json => {
  const hw = model()?.hardware
  const known = state.catalog.profiles.find((p: Json) => p.mcu === hw?.mcu)
  if (known) return known
  const t = hw?.target
  if (!t) return {}
  const port = state.preview?.reset_adapter
  const match = port?.mcu === hw.mcu && port?.profile_sha256 === t.profile_sha256 && !!t.profile_sha256
  return {
    mcu: hw.mcu,
    package: hw.package,
    cpu: t.cpu,
    clock_hz: t.reset_clock_hz,
    flash: t.flash_base,
    flash_bytes: t.flash_max_bytes,
    ram: t.ram_base,
    ram_bytes: /^STM32H7[23]/.test(hw.mcu)
      ? Math.min(t.ram_max_bytes, (320 - 64 * (t.tcm_axi_shared ?? 3)) * 1024)
      : t.ram_max_bytes,
    irq_count: t.irq_count,
    fpu: t.fpu ?? null,
    mpu: match && port?.mpu === true,
    protected: match && port?.protected === true,
    budget_timer: match ? port?.timer : null,
    protected_template: match ? state.preview?.classification?.protected_template : null,
    cores: 1,
    driver: 'cubemx',
    cubemx_standard: true,
    gpio: [0, 0, 0, 0, 0, 0, 0],
  }
}
export function enumValues(type: string): string[] {
  const v = state.catalog.schema?.system?.definitions?.[type]
  return v?.enum || v?.oneOf?.map((it: Json) => it.const) || []
}
export function dirty(text = false) {
  state.version++
  state.driverPlan = null
  state.portCheck = null
  state.isText = text
  if (!state.dirty) signal('dirty', { dirty: true })
  state.dirty = true
  state.checking = !state.sourceDirty
  state.notice = ''
  state.toast = ''
  state.error = ''
  state.diagnostic = null
  state.realtimeFailed = false
  state.last =
    state.checkError =
    state.observation =
    state.report =
    state.impact =
    state.realtime =
    state.verified =
      null
  state.status()
  if (!state.sourceDirty) state.schedule()
}
export function update(mutate: () => void) {
  mutate()
  dirty()
  state.render()
}
export function showError(error: unknown) {
  state.error = cleanError(error)
  state.diagnostic = error instanceof CliError ? (error.reply.diagnostic ?? null) : null
  state.checking = false
  state.status()
}
export function info(message: string) {
  state.toast = message
  state.status()
  setTimeout(() => {
    if (state.toast === message) {
      state.toast = ''
      state.status()
    }
  }, 3800)
}
export function log(text: string) {
  state.logs.push(`[${new Date().toLocaleTimeString('zh-CN', { hour12: false })}] ${text}`)
  if (state.logs.length > 120) state.logs.shift()
}
export function unique(prefix: string, existing: string[]) {
  let i = 1
  while (existing.some((v) => v.toLowerCase() === (prefix + i).toLowerCase())) i++
  return prefix + i
}
export function hex(n: number) {
  return '0x' + n.toString(16).toUpperCase().padStart(8, '0')
}
export function bytes(n: number | null | undefined) {
  if (n == null) return tr('未测')
  return n >= 1024 ? (n / 1024).toFixed(n % 1024 ? 2 : 0) + ' KiB' : n + ' B'
}
export function ratio(n: number, max: number) {
  return max > 0 ? Math.min(100, Math.max(0, (n / max) * 100)) : 0
}
export const hues = ['#225fc8', '#147771', '#ab6542', '#8461af', '#598550', '#bc5273', '#18758f', '#806538']
