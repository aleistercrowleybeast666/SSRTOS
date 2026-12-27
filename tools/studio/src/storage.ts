import { App, Device, Json, Link, Port } from './api'
import { tr } from './locale'
import { model, unique, update, state as s } from './state'
import { add, blank, del, field, grid, heading, note, panel, row, stack, tag, toggle } from './widgets'

type Client = { app: string; request: string; response: string; write: boolean }
type Route = { source: string; kind: string; file: number; slots: number; priority: number }
type Instance = {
  name: string
  owner: string
  backend: string
  device?: string
  filesystem: string
  buffer_bytes: number
  timeout_ticks: number
  clients: Client[]
  routes: Route[]
}
function instances(): Instance[] {
  return model().system.services.storage_instances ?? []
}
function ownerOf(app: string) {
  return model().system.apps.find((a) => a.name === app)
}
function endpoints(i: Instance) {
  return [...i.clients.flatMap((c) => [c.request, c.response]), ...i.routes.map((r) => r.source)]
}

export function renameStorage(endpoint: (v: string) => string, rename = (v: string) => v) {
  const svc = model().system.services
  const rewrite = (r: Json) => {
    r.source = endpoint(r.source)
  }
  for (const d of svc.diagnostic_streams ?? []) rewrite(d)
  for (const i of [...instances(), ...(svc.storage ? [svc.storage] : [])]) {
    i.owner = rename(i.owner)
    for (const c of i.clients) {
      c.app = rename(c.app)
      c.request = endpoint(c.request)
      c.response = endpoint(c.response)
    }
    for (const r of i.routes ?? []) rewrite(r)
  }
}
export function usesStorage(name: string) {
  const svc = model().system.services
  return (
    [...instances(), ...(svc.storage ? [svc.storage] : [])].some(
      (i) =>
        i.owner === name ||
        i.clients.some((c: Client) => c.app === name) ||
        i.routes?.some((r: Route) => r.source.startsWith(name + '.')),
    ) || svc.diagnostic_streams?.some((d: Json) => d.source.startsWith(name + '.'))
  )
}

function appendInstance(app: App) {
  const svc = model().system.services
  const n = unique(
    'store',
    instances().map((i) => i.name),
  )
  const list: Instance[] = (svc.storage_instances ??= [])
  list.push({
    name: n,
    owner: app.name,
    backend: 'Ram',
    filesystem: 'Raw',
    buffer_bytes: 1024,
    timeout_ticks: Math.max(1, app.replenish_ticks) * 3,
    clients: [],
    routes: [],
  })
}
function queue(from: App, to: App, ty: string, timeout: number) {
  function wire(a: App, direction: Port['direction']) {
    const name = unique(
      'store',
      a.ports.map((p) => p.name),
    )
    a.ports.push({
      name,
      direction,
      data_type: ty,
      message_bytes: 64,
      schema_version: 1,
      accepts: ['Queue'],
    })
    return a.name + '.' + name
  }
  const start = wire(from, 'Output')
  model().system.connections.push({
    from: start,
    to: wire(to, 'Input'),
    channel: 'Queue',
    capacity: 2,
    shared: false,
    max_age_ticks: timeout,
    overflow: 'reject',
  })
  return start
}
function lane(source: string) {
  const sys = model().system
  const links = sys.connections.filter((l) => l.from === source)
  if (links.length !== 1 || sys.topics.some((t) => t.source === source)) return
  const [link] = links
  if (
    link.channel === 'Queue' &&
    !link.shared &&
    sys.connections.filter((l) => l.to === link.to).length === 1
  )
    return link
}
function endpoint(path: string) {
  const [a, p] = path.split('.')
  return ownerOf(a)?.ports.find((v) => v.name === p)
}
function removePorts(sources: string[]) {
  const sys = model().system
  for (const src of sources) {
    const link = lane(src)
    if (!link) continue
    sys.connections.splice(sys.connections.indexOf(link), 1)
    for (const path of [src, link.to]) {
      const app = ownerOf(path.split('.')[0]),
        p = endpoint(path)
      if (
        app &&
        p &&
        !sys.connections.some((l) => l.from === path || l.to === path) &&
        !sys.topics.some((t) => t.source === path)
      )
        app.ports.splice(app.ports.indexOf(p), 1)
    }
  }
  s.selectedLink = -1
}
function discard(name: string, sources: string[], remove: () => void) {
  return del(async () => {
    if (
      await s.confirm(
        tr('从工程移除') + ' ' + name + '？',
        tr('将移除对应的独占队列和端口。设备权限及应用源码需单独调整。'),
        tr('移除'),
      )
    )
      update(() => {
        removePorts(sources)
        remove()
      })
  })
}
function queueFields(link: Link | undefined, label: string, record = false) {
  if (!link) return note(tr('请在工程结构中点“编辑连接”修复独占队列。'), 'warn')
  return grid(
    field(label, link, 'capacity', { min: 1 }),
    record ? field(tr('溢出策略'), link, 'overflow', { choices: ['reject', 'drop_oldest'] }) : '',
  )
}
function choose(list: App[], label: string, act: (a: App) => void) {
  if (!list.length) return ''
  const pick = { participant: list[0].name }
  return row(
    field(label, pick, 'participant', { choices: list.map((a) => a.name), local: true }),
    add(label, () => update(() => act(ownerOf(pick.participant)!))),
  )
}

function collectionHint(i: Instance, client: Client) {
  if (i.backend !== 'Device') return ''
  const app = ownerOf(client.app)
  if (!app || app.threads.length !== 1) return ''
  const period = app.threads[0].period_ticks
  if (
    !Number.isSafeInteger(period) ||
    period <= 0 ||
    !Number.isSafeInteger(i.timeout_ticks) ||
    i.timeout_ticks < 1
  )
    return ''
  // Equality already expires. A polling opportunity says nothing about I/O completion.
  const n = Math.floor((i.timeout_ticks - 1) / period)
  return note(
    tr('若客户从下个周期起在同一相位收取回复，截止前最多可尝试 {n} 次。实际完成时间需实测。').replace(
      '{n}',
      String(n),
    ),
    n === 0 ? 'warn' : '',
  )
}

function channels(i: Instance, owner: App) {
  const others = model().system.apps.filter((a) => !instances().some((s) => s.owner === a.name))
  return stack(
    heading(tr('异步客户'), tr('请求和应答使用独立队列。队满时拒绝新消息。')),
    ...i.clients.map((c, j) =>
      stack(
        row(
          tag(c.app),
          tag(c.request + ' → ' + c.response),
          toggle(tr('允许写请求'), c, 'write', '', { disabled: i.backend === 'Rom' && !c.write }),
          discard(c.app, [c.request, c.response], () => i.clients.splice(j, 1)),
        ),
        grid(queueFields(lane(c.request), tr('请求容量')), queueFields(lane(c.response), tr('应答容量'))),
        collectionHint(i, c),
      ),
    ),
    choose(
      others.filter((a) => !i.clients.some((c) => c.app === a.name)),
      tr('添加客户'),
      (a) =>
        i.clients.push({
          app: a.name,
          request: queue(a, owner, 'StorageRequest', i.timeout_ticks),
          response: queue(owner, a, 'StorageResponse', i.timeout_ticks),
          write: false,
        }),
    ),
    heading(tr('记录路由'), tr('数值越小优先级越高。每条记录 64 B。')),
    ...i.routes.map((r, j) => {
      const link = lane(r.source)
      return stack(
        row(
          tag(r.source),
          tag('→ ' + (link?.to ?? '?')),
          discard(r.source, [r.source], () => i.routes.splice(j, 1)),
        ),
        grid(
          field(tr('记录类型'), r, 'kind', {
            choices: ['Log', 'Fault', 'Binary'],
            onChange: (v) => {
              if (link)
                for (const ref of [link.from, link.to]) {
                  const p = endpoint(ref)
                  if (p) p.data_type = v + 'Record'
                }
            },
          }),
          field(tr('文件编号'), r, 'file'),
          field(tr('记录槽数'), r, 'slots', { min: 1 }),
          field(tr('优先级'), r, 'priority', { max: 255 }),
        ),
        queueFields(link, tr('队列容量'), true),
      )
    }),
    i.backend === 'Rom' || i.routes.length >= 16
      ? ''
      : choose(others, tr('添加路由'), (a) => {
          let file = 0
          while (i.routes.some((r) => r.file === file)) file++
          i.routes.push({
            source: queue(a, owner, 'LogRecord', i.timeout_ticks),
            kind: 'Log',
            file,
            priority: 5,
            slots: 8,
          })
        }),
  )
}

function worker(app: App) {
  const t = app.threads[0]
  if (app.threads.length !== 1) return note(tr('每个实例需要一个独立应用和一个工作线程。'), 'warn')
  return stack(
    heading(app.name + ' · ' + t.entry),
    grid(
      field(tr('工作线程类别'), { rt_class: t.rt_class ?? app.rt_class ?? '' }, 'rt_class', {
        choices: ['SoftRt'],
        onChange: (v) => {
          t.rt_class = v || null
        },
      }),
      field(tr('恢复策略'), app, 'recovery', { choices: ['stop_app', 'restart_app'] }),
      field(tr('应用预算'), app, 'budget_ticks', { min: 1, unit: 'tick' }),
      field(tr('补充周期'), app, 'replenish_ticks', { unit: 'tick', min: 1 }),
      field(tr('线程预算'), t, 'budget_ticks', { unit: 'tick', min: 1 }),
      field(tr('线程补充周期'), t, 'replenish_ticks', { unit: 'tick', min: 1 }),
    ),
  )
}
function media(i: Instance) {
  if (i.backend !== 'Device') return ''
  const hw = model().hardware
  const controller = (name: string) => hw.bindings?.[name] ?? name
  const options = [...hw.devices.map((d) => d.name), ...Object.keys(hw.bindings ?? {})].filter(
    (k) =>
      ['SDIO', 'SDMMC1', 'SDMMC2', 'QUADSPI', 'I2C1', 'I2C2', 'SPI1'].includes(controller(k)) &&
      !instances().some((o) => o !== i && o.device && controller(o.device) === controller(k)),
  )
  return stack(
    field(tr('存储控制器'), i, 'device', {
      choices: ['', ...new Set(options)],
      type: 'optional',
      render: true,
    }),
    note(tr('在硬件页启用控制器和块模式，在权限页分配独占扇区范围。绑定不会授予写权限。')),
    note(tr('时限须包含排队、介质操作、写后校验和收取回复。写入超时后先核对介质，避免重复写入。')),
  )
}
function instanceCard(i: Instance, j: number) {
  const app = ownerOf(i.owner)
  return panel(
    i.name + ' · ' + i.owner,
    stack(
      grid(
        field(tr('实例名'), i, 'name', { render: true }),
        field(tr('存储介质'), i, 'backend', {
          choices: ['Ram', 'Rom', 'Device'],
          onChange: (v) => {
            if (v !== 'Device') delete i.device
          },
          render: true,
        }),
        field(tr('文件系统'), i, 'filesystem', {
          choices: ['Raw', 'FatFs', 'LittleFs'],
          render: true,
        }),
        field(tr('静态缓冲区'), i, 'buffer_bytes', { min: 64, unit: 'B' }),
        field(tr('请求时限'), i, 'timeout_ticks', {
          render: true,
          min: 1,
          unit: 'tick',
          onChange: (v) => {
            for (const p of endpoints(i)) {
              const l = lane(p)
              if (l) l.max_age_ticks = v
            }
          },
        }),
      ),
      i.filesystem === 'Raw' ? '' : note(tr('请在所有者应用中添加文件系统适配器及对应的上游源码。')),
      media(i),
      app ? worker(app) : note(tr('每个实例需要一个独立应用和一个工作线程。'), 'warn'),
      app ? channels(i, app) : '',
    ),
    discard(i.name, endpoints(i), () => instances().splice(j, 1)),
  )
}

export function storage() {
  const sys = model().system
  const eligible = sys.apps
    .filter((a) => a.threads.length === 1 && !a.dynamic && !usesStorage(a.name))
    .sort(
      (a, b) =>
        Number((b.threads[0].rt_class ?? b.rt_class) === 'SoftRt') -
        Number((a.threads[0].rt_class ?? a.rt_class) === 'SoftRt'),
    )
  return panel(
    tr('异步存储'),
    stack(
      sys.services.storage
        ? note(tr('工程已使用单实例配置。迁移前请保留原有队列与权限。'))
        : eligible.length
          ? choose(eligible, tr('添加存储实例'), appendInstance)
          : blank(tr('添加一个独立的单线程应用后，可在这里绑定新的存储实例。')),
      ...instances().map(instanceCard),
    ),
    tag(instances().length + ' · SoftRt'),
    tr('使用静态内存、周期预算和独占设备。新增端口后请同步调整工作线程代码。'),
  )
}

export function blockOptions(d: Device) {
  const nor = d.name === 'QUADSPI',
    key = nor ? 'nor_blocks' : 'read_blocks'
  const active = d.settings[key] === 1
  const hw = model().hardware
  const owner = instances().find(
    (i) => i.backend === 'Device' && i.device && (hw.bindings?.[i.device] ?? i.device) === d.name,
  )
  const configured =
    d.settings.card_hz !== undefined ||
    d.settings.max_blocks !== undefined ||
    d.settings.idma !== undefined ||
    d.settings.bus_width !== undefined
  const count = d.settings.max_blocks ?? 1
  return stack(
    toggle(
      tr('分步读取'),
      { readBlocks: active },
      'readBlocks',
      nor ? tr('独占范围按 4 KiB NOR 扇区填写。') : tr('每个扇区 512 字节。请为所有者分配独占扇区范围。'),
      {
        disabled: !active && d.settings.init !== 1,
        onChange: (v) => {
          d.settings[key] = v ? 1 : 0
          if (!v) {
            delete d.settings.write_blocks
            delete d.settings.max_blocks
            delete d.settings.idma
            delete d.settings.bus_width
            delete d.settings.card_hz
          }
        },
        render: true,
      },
    ),
    toggle(
      tr('允许介质写入'),
      { writeBlocks: d.settings.write_blocks === 1 },
      'writeBlocks',
      tr('还需显式分配可写范围和对应的存储实例。写操作会更改介质内容。'),
      {
        disabled: !active && d.settings.write_blocks !== 1,
        onChange: (v) => {
          d.settings.write_blocks = v ? 1 : 0
        },
        render: true,
      },
    ),
    !nor && ((active && owner) || configured)
      ? stack(
          field(tr('每次最多传输的块数'), { max_blocks: count }, 'max_blocks', {
            choices: ['1', '2', '3', '4'],
            render: true,
            onChange: (v) => {
              if (v === 1) delete d.settings.max_blocks
              else d.settings.max_blocks = v
            },
          }),
          toggle(
            tr('四线 SD 卡'),
            { wide: d.settings.bus_width === 4 },
            'wide',
            d.name === 'SDMMC2'
              ? tr('请在设备引脚中同步选择或取消 D1、D2 和 D3。PB3 与 PB4 可能占用 JTAG 或 SWO。')
              : tr('请在设备引脚中同步选择或取消 PC9、PC10 和 PC11。硬件行为待验证。'),
            {
              render: true,
              onChange: (v) => {
                if (v) d.settings.bus_width = 4
                else delete d.settings.bus_width
              },
            },
          ),
          ['SDMMC1', 'SDMMC2'].includes(d.name)
            ? toggle(
                tr('内部 DMA'),
                { idma: d.settings.idma === 1 },
                'idma',
                tr('使用独立的 AXI SRAM 缓冲区。硬件行为待验证。'),
                {
                  render: true,
                  onChange: (v) => {
                    if (v) d.settings.idma = 1
                    else {
                      delete d.settings.idma
                      delete d.settings.card_hz
                    }
                  },
                },
              )
            : '',
          ['SDMMC1', 'SDMMC2'].includes(d.name) && (d.settings.idma === 1 || d.settings.card_hz !== undefined)
            ? stack(
                toggle(
                  tr('自定义传输频率'),
                  { customClock: d.settings.card_hz !== undefined },
                  'customClock',
                  tr('识别和总线协商保持低速。只在卡片就绪后提速，实际频率见时钟树。'),
                  {
                    render: true,
                    onChange: (v) => {
                      if (v) d.settings.card_hz = 24000000
                      else delete d.settings.card_hz
                    },
                  },
                ),
                d.settings.card_hz !== undefined
                  ? field(tr('传输时钟上限'), d.settings, 'card_hz', {
                      min: 400000,
                      max: 25000000,
                      unit: 'Hz',
                    })
                  : '',
              )
            : '',
          note(
            tr('单次栈缓冲区') +
              ' · ' +
              count * 512 +
              ' B' +
              (d.settings.idma ? '  +  IDMA · ' + count * 512 + ' B' : ''),
          ),
          !owner ? note(tr('请在存储服务中绑定一个独占所有者。'), 'warn') : '',
        )
      : '',
  )
}
