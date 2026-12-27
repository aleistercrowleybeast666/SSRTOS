import { tr } from './locale'
// The configuration types describe the normalized JSON protocol. Schema values
// and semantic rules come from ss catalog and ss draft in both hosts.
export type Json = Record<string, any>
export type Raw = { hardware: string; system: string }
export type Thread = {
  rt_class?: string | null
  entry: string
  priority: number
  stack_bytes: number
  threshold: number | null
  period_ticks: number
  budget_ticks: number
  replenish_ticks: number
  deadline_ticks: number
  wcet_ticks: number | null
  notify: boolean
}
export type Port = {
  name: string
  direction: 'Input' | 'Output'
  data_type: string
  message_bytes?: number
  schema_version?: number
  accepts: string[]
}
export type Grant = {
  device: string
  rights: string[]
  first: number
  last: number
  exclusive: boolean
}
export type Ipc = {
  name: string
  kind: string
  members?: string[]
  block_bytes?: number
  links?: { target: string; mask: number; bits: number; all: boolean }[]
  capacity: number
  initial: number
  recursive: boolean
  ceiling: number | null
  overflow: string
}
export type App = {
  rt_class?: string | null
  name: string
  sources: string[]
  threads: Thread[]
  ports: Port[]
  permissions: Grant[]
  budget_ticks: number
  replenish_ticks: number
  flash_bytes: number
  ram_bytes: number
  max_block_ticks: number | null
  recovery: string
  restart_safe: boolean
  libraries: string[]
  drivers?: Json[]
  cpu: number
  inputs_require: string
  outputs_ensure: string
  supervises: string[]
  shell_control: boolean
  ipc: Ipc[]
  dynamic: Json | null
}
export type Link = {
  from: string
  to: string
  channel: string
  capacity: number
  shared: boolean
  max_age_ticks: number
  overflow: string
}
export type Slot = { app: string; start_ticks: number; length_ticks: number }
export type Device = {
  name: string
  irq: number | null
  dma: string | null
  pins: string[]
  settings: Record<string, number>
}
export type Hardware = {
  version: number
  mcu: string
  package: string
  target?: Json
  board: string
  cpu_hz: number
  clock?: Json
  sleep_clocks?: { gate_unused: boolean; keep: string[]; gate: string[] }
  platform?: string
  bindings?: Record<string, string>
  remap?: string[]
  vendor?: Json
  flash_offset_bytes?: number
  flash_bytes: number
  ram_bytes: number
  ram_bank: 'Main' | 'DTCM'
  icache: boolean
  dcache: boolean
  sdram?: Record<string, number>
  devices: Device[]
  pins: Record<string, string>
  external: Record<string, string>
}
export type Model = {
  hardware: Hardware
  system: {
    version: number
    name: string
    mode: 'Standard' | 'Protected'
    kernel: Json
    build: Json
    self_test?: { expected_faults: number }
    apps: App[]
    windows: Slot[]
    connections: Link[]
    topics: { name: string; source: string }[]
    services: Json
    commands: Json[]
  }
}
export type Snapshot = {
  reset_adapter?: Json
  classification?: Json
  driver_requirements?: { app: string; package: string; interface: string; permission: Grant; covering_grants: number[] }[]
  path: string
  revision: string
  raw: Raw
  model?: Model
  diagnostic?: Json
  timing?: Json
  partitions?: Json[]
  memory_limits?: Json | null
  sdram?: Json | null
  internal_data?: Json | null
  rates?: Json | null
  timers?: Json | null
  dma?: Json[] | null
}
export type Packet = {
  id: number
  op: string
  action?: string
  sim?: boolean
  compactDevices?: boolean
  apply?: boolean
  choose?: boolean
  execute?: boolean
  data?: Json
}
export type Reply = {
  id: number
  ok: boolean
  data?: any
  diagnostic?: Json
  verification?: Json
  error?: Json
  message?: string
  code?: string
  event?: string
}
interface Channel {
  postMessage(packet: Packet): void
  addEventListener?(type: string, cb: (event: MessageEvent<Reply>) => void): void
}
declare const acquireVsCodeApi: (() => Channel) | undefined
declare global {
  interface Window {
    chrome?: { webview?: Channel }
  }
}
const native = window.chrome?.webview
const host = native ?? (typeof acquireVsCodeApi === 'function' ? acquireVsCodeApi() : undefined)
let index = 0
const pending = new Map<number, { resolve: (value: any) => void; reject: (err: unknown) => void }>()
export class CliError extends Error {
  constructor(readonly reply: Reply) {
    super(reply.message || tr('操作未完成'))
  }
}
function accept(event: MessageEvent<Reply>) {
  const reply = event.data
  if (reply?.event) {
    window.dispatchEvent(new CustomEvent('studio-' + reply.event, { detail: reply.data }))
    return
  }
  const next = pending.get(reply?.id)
  if (!next) return
  pending.delete(reply.id)
  if (reply.ok) next.resolve(reply.data)
  else next.reject(new CliError(reply))
}
if (native) native.addEventListener!('message', accept)
else window.addEventListener('message', accept)
export function request<T = any>(op: string, options: Omit<Packet, 'op' | 'id'> = {}): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    if (!host) {
      reject(new Error(tr('请通过 SSStudio 或 VS Code 打开编辑器。')))
      return
    }
    const id = ++index
    pending.set(id, { resolve, reject })
    host.postMessage({ id, op, ...options })
  })
}
export function signal(op: string, data: Json) {
  host?.postMessage({ id: 0, op, data })
}
export function cli<T = any>(action: string, options: Omit<Packet, 'op' | 'id' | 'action'> = {}) {
  return request<T>('cli', { action, ...options })
}
export function cleanError(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}
