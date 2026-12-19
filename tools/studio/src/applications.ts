import { App, Ipc, Json, Thread } from './api'
import {
  bytes,
  currentApp,
  enumValues,
  hex,
  hues,
  info,
  model,
  names,
  protectedMode,
  profile,
  state as s,
  unique,
  update,
} from './state'
import {
  action,
  add,
  blank,
  btn,
  checks,
  del,
  esc,
  field,
  grid,
  heading,
  input,
  note,
  panel,
  row,
  stack,
  tabbar,
  table,
  tag,
  toggle,
  tools,
} from './widgets'

export function thread(entry: string): Thread {
  return {
    entry,
    priority: 12,
    threshold: null,
    stack_bytes: 2048,
    period_ticks: 0,
    budget_ticks: 0,
    replenish_ticks: 0,
    deadline_ticks: 0,
    wcet_ticks: null,
    notify: false,
  }
}
function newApp() {
  const system = model().system
  const name = unique('worker', names())
  const app: App = {
    name,
    sources: [name + '.c'],
    threads: [thread(name + '_Run')],
    ports: [],
    permissions: [],
    budget_ticks: 0,
    replenish_ticks: 0,
    flash_bytes: system.kernel.mpu ? 65536 : 0,
    ram_bytes: system.kernel.mpu ? 16384 : 0,
    max_block_ticks: null,
    recovery: 'resume',
    restart_safe: false,
    libraries: [],
    cpu: 0,
    inputs_require: '',
    outputs_ensure: '',
    supervises: [],
    shell_control: false,
    ipc: [],
    dynamic: null,
  }
  update(() => {
    s.selectedApp = system.apps.length
    system.apps.push(app)
    s.appTab = 'threads'
    s.notice = '已添加源文件声明。保存配置后可用“生成入口”创建缺失的单文件应用。'
  })
}
function rename(old: string, name: string) {
  const sys = model().system
  const ref = (v: string) => (v === old ? name : v)
  const endpoint = (v: string) => (v.startsWith(old + '.') ? name + v.slice(old.length) : v)
  for (const c of sys.connections) {
    c.from = endpoint(c.from)
    c.to = endpoint(c.to)
  }
  for (const t of sys.topics) t.source = endpoint(t.source)
  for (const w of sys.windows) w.app = ref(w.app)
  for (const item of sys.apps) item.supervises = item.supervises.map(ref)
  for (const command of sys.commands) command.app = ref(command.app)
  for (const param of sys.services.parameters) param.owner = ref(param.owner)
  sys.services.watchdog_apps = sys.services.watchdog_apps.map(ref)
  sys.services.shell = ref(sys.services.shell)
  const pos = s.positions.get(old)
  if (pos) {
    s.positions.set(name, pos)
    s.positions.delete(old)
  }
}
async function remove(app: App) {
  const sys = model().system
  if (sys.apps.length < 2) {
    info('系统至少需要一个应用。')
    return
  }
  if (
    !(await s.confirm(
      '从工程移除 ' + app.name + '？',
      '同时移除它的路由、主题、窗口、参数、命令和监督关系。磁盘上的应用源码会保留。',
      '移除',
    ))
  )
    return
  update(() => {
    const outside = (ref: string) => !ref.startsWith(app.name + '.')
    const removed = sys.topics.filter((t) => !outside(t.source)).map((t) => '@' + t.name)
    sys.connections = sys.connections.filter(
      (c) => outside(c.from) && outside(c.to) && !removed.includes(c.from),
    )
    sys.topics = sys.topics.filter((t) => outside(t.source))
    sys.windows = sys.windows.filter((w) => w.app !== app.name)
    sys.commands = sys.commands.filter((c) => c.app !== app.name)
    sys.apps.splice(sys.apps.indexOf(app), 1)
    for (const item of sys.apps) item.supervises = item.supervises.filter((v) => v !== app.name)
    sys.services.parameters = sys.services.parameters.filter((p: Json) => p.owner !== app.name)
    sys.services.watchdog_apps = sys.services.watchdog_apps.filter((v: string) => v !== app.name)
    if (sys.services.shell === app.name) {
      sys.services.shell = null
      sys.services.shell_admin = false
    }
    s.selectedApp = Math.max(0, s.selectedApp - 1)
    s.selectedLink = -1
  })
}
function threads(app: App) {
  return panel(
    '静态线程',
    stack(
      ...app.threads.map(
        (t, i) => `<div class="inner-card">
      ${heading(t.entry || '线程', `T${i} · 优先级 0 最高`, tools(toggle('直接通知', t, 'notify'), app.threads.length > 1 ? del(() => update(() => app.threads.splice(i, 1))) : ''))}
      ${grid(field('入口符号', t, 'entry', { render: true }), field('优先级', t, 'priority', { max: 31 }), field('抢占阈值', t, 'threshold', { type: 'nullable', max: 31 }), field('静态栈', t, 'stack_bytes', { unit: 'B' }))}
    </div>`,
      ),
      row(
        btn('预算与截止时间', () => s.navigate('timing'), { icon: 'time', kind: 'soft' }),
        tag(`${bytes(app.threads.reduce((n, t) => n + t.stack_bytes, 0))} 预留`),
      ),
    ),
    add('添加线程', () =>
      update(() =>
        app.threads.push(
          thread(
            unique(
              app.name + '_Worker',
              app.threads.map((t) => t.entry),
            ),
          ),
        ),
      ),
    ),
  )
}
function ports(app: App) {
  return panel(
    '输入输出端口',
    stack(
      !app.ports.length ? blank('添加输入或输出后，在应用连接页配置直连和主题。') : '',
      ...app.ports.map(
        (p, i) => `<div class="inner-card">
      ${row(
        field('端口名', p, 'name', {
          onChange: (v: string, old: string) => {
            const prefix = app.name + '.',
              source = prefix + old
            for (const c of model().system.connections) {
              if (c.from === source) c.from = prefix + v
              if (c.to === source) c.to = prefix + v
            }
            for (const t of model().system.topics) if (t.source === source) t.source = prefix + v
          },
        }),
        field('方向', p, 'direction', { choices: enumValues('Direction') }),
        field('数据类型', p, 'data_type', { choices: ['u32', 'u8', 'bytes4'] }),
        del(() => update(() => app.ports.splice(i, 1))),
      )}
      ${checks(p.accepts, enumValues('Channel'))}
    </div>`,
      ),
      btn('打开应用连接图', () => s.navigate('connections'), { icon: 'wire', kind: 'soft' }),
    ),
    add('添加端口', () =>
      update(() =>
        app.ports.push({
          name: unique(
            'port',
            app.ports.map((p) => p.name),
          ),
          direction: 'Output',
          data_type: 'u32',
          accepts: ['State'],
        }),
      ),
    ),
  )
}
function waitSources(app: App, object: Ipc) {
  const members = object.members ?? []
  const available = app.ipc
    .filter((o) => ['Semaphore', 'Queue', 'Event', 'Stream', 'Message', 'Pool'].includes(o.kind))
    .map((o) => o.name)
  const choices = [...new Set([...available, ...members])]
  return stack(
    note('选中 1 至 32 个可读对象。按选中顺序分配位号，取消后再次勾选会将对象移到末尾。'),
    choices.length
      ? checks(members, choices, false, () => {
          object.members = [...members]
        })
      : blank('先添加信号量、队列、事件、字节流、消息或块池。'),
    row(
      ...members.map((name, bit) => tag(`位 ${bit} · ${name}`, available.includes(name) ? '' : 'warn')),
    ),
  )
}
function eventLinks(app: App, source: Ipc) {
  const links = source.links ?? []
  const targets = app.ipc.filter((o) => o.kind === 'Event' && o !== source).map((o) => o.name)
  return stack(
    ...links.map((link, i) =>
      row(
        field('目标事件', link, 'target', { choices: targets }),
        field('来源掩码', link, 'mask', { type: 'hex' }),
        field('目标置位', link, 'bits', { type: 'hex' }),
        toggle('全部满足', link, 'all', '关闭时任一位即可触发'),
        del(() =>
          update(() => {
            links.splice(i, 1)
          }),
        ),
      ),
    ),
    targets.length
      ? add('添加事件链', () =>
          update(() => {
            source.links = [...links, { target: targets[0], mask: 1, bits: 1, all: false }]
          }),
        )
      : note('再添加一个事件组即可连到下游。'),
  )
}
function communication(app: App) {
  return panel(
    '应用内 IPC',
    stack(
      app.ipc.length ? '' : blank('尚未声明静态通信对象。'),
      app.ipc.some((o) => o.kind === 'Event')
        ? note(
            '事件链只连接本应用的事件组。来源掩码必须与本次发布有交集，全部满足允许合并先前保留的位。可汇合多路事件，不能形成环路。',
          )
        : '',
      ...app.ipc.map(
        (o, i) => `<div class="inner-card">
      ${row(
        field('名称', o, 'name', {
          render: true,
          onChange: (name: string, previous: string) => {
            for (const set of app.ipc) {
              for (const link of set.links ?? []) {
                if (link.target === previous) link.target = name
              }
              if (set.kind === 'WaitSet' && set.members) {
                set.members = set.members.map((n) => (n === previous ? name : n))
              }
            }
          },
        }),
        field('对象', o, 'kind', {
          choices: enumValues('IpcKind'),
          render: true,
          onChange: (kind: string) => {
            Object.assign(o, {
              capacity: ['Mutex', 'Event', 'WaitSet'].includes(kind)
                ? 0
                : ['Message', 'Stream'].includes(kind)
                  ? 64
                  : 1,
              members: kind === 'WaitSet' ? [] : undefined,
              links: kind === 'Event' ? [] : undefined,
              block_bytes: kind === 'Pool' ? 64 : undefined,
              initial: 0,
              recursive: false,
              ceiling: null,
              overflow: 'reject',
            })
          },
        }),
        del(() => update(() => app.ipc.splice(i, 1))),
      )}
      ${
        o.kind === 'Mutex'
          ? grid(
              field('优先级上限', o, 'ceiling', { type: 'nullable' }),
              toggle('可递归', o, 'recursive'),
            )
          : o.kind === 'Event'
            ? eventLinks(app, o)
            : o.kind === 'WaitSet'
              ? waitSources(app, o)
              : o.kind === 'Pool'
                ? stack(
                    grid(
                      field('数据块数量', o, 'capacity', { min: 1, max: 256, render: true }),
                      field('每块大小', o, 'block_bytes', {
                        type: 'number',
                        unit: 'B',
                        min: 4,
                        max: 1024,
                        render: true,
                      }),
                    ),
                    note(
                      `应用数据区 ${bytes(o.capacity * (o.block_bytes ?? 0))}。块大小按 4 B 对齐，系统最多 256 块。等待集只报告投递给当前线程的块。`,
                    ),
                  )
                : ['Stream', 'Message'].includes(o.kind)
                  ? grid(
                      field('字节容量', o, 'capacity', {
                        unit: 'B',
                        min: o.kind === 'Message' ? 3 : 1,
                        max: 65535,
                      }),
                      note(
                        o.kind === 'Message'
                          ? '每条消息额外占 2 B。空间不足时保留原队列。'
                          : '单次最多传输 256 B，调用方处理剩余字节。',
                      ),
                    )
                  : grid(
                      field('容量', o, 'capacity'),
                      o.kind === 'Semaphore'
                        ? field('初始令牌', o, 'initial')
                        : field('溢出策略', o, 'overflow', { choices: enumValues('Overflow') }),
                    )
      }
    </div>`,
      ),
    ),
    add('添加对象', () =>
      update(() =>
        app.ipc.push({
          name: unique(
            'object',
            app.ipc.map((o) => o.name),
          ),
          kind: 'Queue',
          initial: 0,
          capacity: 8,
          recursive: false,
          overflow: 'reject',
          ceiling: null,
        }),
      ),
    ),
  )
}
function resources(app: App) {
  const d = app.dynamic
  const denied = protectedMode() || model().system.kernel.mpu
  return stack(
    panel(
      '有限动态配额',
      stack(
        denied
          ? note('Protected 和当前 MPU 分区实现只允许静态对象。请先处理已有的动态声明。', 'warn')
          : '',
        d
          ? grid(
              field('私有堆', d, 'heap_bytes', { unit: 'B' }),
              field('分配槽', d, 'allocations'),
              field('线程槽', d, 'threads'),
              field('动态栈总额', d, 'stack_bytes', { unit: 'B' }),
              field('对象槽', d, 'objects'),
              field('总额度', d, 'total_bytes', { unit: 'B' }),
            )
          : '',
        d ? field('候选入口，逗号分隔', d, 'entries') : blank('当前应用使用静态资源。'),
      ),
      d
        ? btn(
            '移除配额',
            () =>
              update(() => {
                app.dynamic = null
              }),
            { kind: 'quiet danger' },
          )
        : btn(
            '启用动态资源',
            () =>
              update(() => {
                app.dynamic = {
                  heap_bytes: 1024,
                  allocations: 4,
                  threads: 0,
                  stack_bytes: 0,
                  objects: 4,
                  total_bytes: 2048,
                  entries: [],
                }
              }),
            { disabled: denied },
          ),
    ),
    panel(
      'Rust 应用库',
      checks(app.libraries, enumValues('Library'), protectedMode() && !app.libraries.length),
      '',
      '仅 Standard 中的 Rust 应用可选，具体范围见服务说明。',
    ),
  )
}
function recovery(app: App) {
  return stack(
    panel(
      '故障响应',
      stack(
        grid(
          field('超限策略', app, 'recovery', { choices: enumValues('Recovery') }),
          field('最大阻塞', app, 'max_block_ticks', { type: 'nullable', unit: 'tick' }),
        ),
        toggle('工作可安全重做', app, 'restart_safe', '仅在入口具有明确幂等边界时声明。'),
        toggle('允许 Shell 控制', app, 'shell_control', '还须给控制台显式监督权。'),
        heading('允许监督的应用'),
        checks(
          app.supervises,
          names().filter((n) => n !== app.name),
        ),
      ),
    ),
    panel(
      '契约',
      stack(field('对输入的假设', app, 'inputs_require'), field('对输出的保证', app, 'outputs_ensure')),
      tag('需人工论证', 'amber'),
    ),
  )
}
function driverDetails(d: Json) {
  return stack(
    row(tag(d.name, 'blue'), tag(d.version), tag(d.license), tag(d.init || '无初始化函数')),
    note('源码  ' + d.sources.join(' · ')),
    d.tick_hz ? note('需要 ' + d.tick_hz + ' Hz 系统节拍') : '',
    Object.keys(d.dependencies).length
      ? note(
          '同应用依赖  ' +
            Object.entries(d.dependencies)
              .map(([name, v]) => name + ' @ ' + v)
              .join(' · '),
        )
      : '',
    table(
      ['实例', '接口', '范围', '独占', '外设设置'],
      d.requires.map((r: Json) => [
        esc(r.device),
        esc('ss_driver_' + r.interface),
        esc(r.first + '..' + r.last),
        r.exclusive ? '是' : '否',
        esc(
          Object.entries(r.settings)
            .map(([name, v]) => name + ' = ' + v)
            .join(' · ') || '—',
        ),
      ]),
      '没有新增的外设要求',
    ),
    ...d.conditions.map((c: string) => note(c, 'warn')),
  )
}
function drivers(a: App) {
  const invalidate = () => {
    s.driverPlan = null
  }
  const preview =
    s.driverPlan?.app === a.name && s.driverPlan?.manifest === s.driverManifest ? s.driverPlan : null
  const installed = a.drivers ?? []
  const plan = preview
    ? stack(
        driverDetails(preview.package),
        note('将新增源码  ' + (preview.added_sources.join(' · ') || '无')),
        note(
          '安装后的初始化顺序  ' +
            (preview.inventory.applications
              .find((it: Json) => it.app === a.name)
              .initialization.join(' → ') || '无'),
        ),
        table(
          ['新增权限', '范围', '操作', '独占'],
          preview.added_permissions.map((r: Json) => [
            esc(r.device),
            esc(r.first + '..' + r.last),
            esc(r.rights.join(' · ')),
            r.exclusive ? '是' : '否',
          ]),
          '沿用现有权限',
        ),
        note('预览只读取文件。构建和烧录前请核对源码、许可、接线和执行时间。'),
        btn('加入草稿', () => s.command('driver-stage'), { id: 'driver-stage', kind: 'primary' }),
      )
    : ''
  return stack(
    panel(
      '本地驱动包',
      stack(
        field('清单相对路径', s, 'driverManifest', {
          local: true,
          render: true,
          onChange: invalidate,
          placeholder: 'drivers/sensor/driver.toml',
        }),
        toggle('提议补充缺少的权限', s, 'driverGrant', '权限范围将在预览中单独列出。', {
          local: true,
          render: true,
          onChange: invalidate,
        }),
        row(
          btn('预览驱动', () => s.command('driver-preview'), {
            id: 'driver-preview',
            kind: 'soft',
            disabled: s.dirty,
          }),
          s.dirty ? tag('请先保存当前草稿', 'amber') : tag('所属应用 · ' + a.name),
        ),
        plan,
      ),
      '',
      '把源文件和 driver.toml 放在工程内，路径使用 /。注册信息写入 system.toml。',
    ),
    panel(
      '已声明的驱动',
      stack(
        ...(installed.length
          ? installed.map((d) => driverDetails(d))
          : [blank('尚未声明可复用驱动包。普通驱动也可直接列在应用源码中。')]),
        installed.length
          ? note('在应用线程中显式调用 ss_driver_package_init() 或 drivers_initialize()，并检查返回值。')
          : '',
      ),
      tag(installed.length),
      '按配置顺序列出。生成代码会先初始化依赖项。',
    ),
  )
}

export function applications() {
  const apps = model().system.apps
  s.selectedApp = Math.min(s.selectedApp, apps.length - 1)
  const a = currentApp()
  return `<div class="app-grid">
    <aside class="app-list panel">${heading('应用', '', tag(apps.length))}
    ${apps
      .map(
        (item, i) =>
          `<button type="button" class="app-item ${item === a ? 'active' : ''}" ${action(() => {
            s.selectedApp = i
            s.driverPlan = null
            s.driverGrant = false
            s.render()
          })}><i style="background:${hues[i % hues.length]}"></i><span><b>${esc(item.name)}</b><small>${item.threads.length} 线程 · ${item.ports.length} 端口</small></span></button>`,
      )
      .join('')}
    ${add('添加应用', newApp)}</aside>
    <div class="stack">
      ${panel(
        a.name,
        stack(
          grid(
            field('应用名', a, 'name', {
              render: true,
              onChange: (v: string, old: string) => rename(old, v),
            }),
            field('CPU', a, 'cpu', {
              type: 'number',
              disabled: profile().cores < 2 && a.cpu === 0,
              min: 0,
              max: profile().cores - 1,
            }),
          ),
          field('应用源码，逗号分隔', a, 'sources', { placeholder: 'entry.c, worker.rs' }),
          row(
            btn('生成入口', () => s.command('scaffold'), { icon: 'file', kind: 'soft small' }),
            `<small>只创建缺失的单文件应用</small>`,
          ),
        ),
        del(() => remove(a), '移除应用'),
      )}
      ${tabbar(
        [
          ['threads', '线程'],
          ['ports', '端口'],
          ['ipc', 'IPC'],
          ['drivers', '驱动包'],
          ['dynamic', '动态与库'],
          ['recovery', '恢复与契约'],
        ],
        s.appTab,
        (id) => {
          s.appTab = id
          s.render()
        },
      )}
      ${({ threads, ports, ipc: communication, drivers, dynamic: resources, recovery }[s.appTab] || threads)(a)}
    </div></div>`
}

export function permissions() {
  const { hardware: hw, system: sys } = model()
  const rights = enumValues('Right')
  const partitions = s.preview?.partitions ?? []
  return stack(
    panel(
      '设备授权矩阵',
      stack(
        hw.devices.length
          ? table(
              ['应用', ...hw.devices.map((d) => d.name)],
              sys.apps.map((a) => [
                esc(a.name),
                ...hw.devices.map((d) => {
                  const ranges = a.permissions.filter((g) => g.device === d.name)
                  const grant = ranges[0]
                  if (ranges.length > 1) return tag(ranges.length + ' 段授权')
                  return btn(
                    grant ? grant.rights.join(' · ') || '待选择' : '+ 授权',
                    () =>
                      update(() => {
                        if (grant) a.permissions.splice(a.permissions.indexOf(grant), 1)
                        else
                          a.permissions.push({
                            device: d.name,
                            first: d.name === 'FLASH' ? 0x08000000 : 0,
                            last: d.name === 'FLASH' ? 0x08000003 : 0,
                            exclusive: false,
                            rights: ['read'],
                          })
                      }),
                    {
                      kind: grant ? 'soft small' : 'quiet small',
                      title: grant ? '移除此项授权' : '新增只读授权',
                    },
                  )
                }),
              ]),
            )
          : blank('硬件清单中暂无设备。'),
        ...sys.apps.map((a) =>
          a.permissions.length
            ? stack(
                heading(a.name),
                ...a.permissions.map(
                  (g, i) =>
                    `<div class="inner-card">${row(
                      tag(g.device),
                      checks(g.rights, rights),
                      !g.exclusive
                        ? btn(
                            '添加范围',
                            () => update(() => a.permissions.push({ ...g, rights: [...g.rights] })),
                            { kind: 'soft small' },
                          )
                        : '',
                      del(() => update(() => a.permissions.splice(i, 1))),
                    )}
        ${grid(field('范围起点', g, 'first', { type: 'hex' }), field('范围终点，包含', g, 'last', { type: 'hex' }), toggle('独占设备', g, 'exclusive'))}</div>`,
                ),
              )
            : '',
        ),
      ),
      btn('编辑外设', () => s.navigate('pcb'), { kind: 'soft', icon: 'circuit' }),
      '单段授权可点击矩阵撤销。多段授权请在下方逐段编辑。',
    ),
    panel(
      '应用内存边界',
      table(
        ['应用', 'Flash / B', 'RAM / B', 'Flash 起点', 'RAM 起点'],
        sys.apps.map((a) => {
          const p = partitions.find((p) => p.app === a.name)
          return [
            esc(a.name),
            input(a, 'flash_bytes'),
            input(a, 'ram_bytes'),
            esc(p ? hex(p.flash) : '—'),
            esc(p ? hex(p.ram) : '—'),
          ]
        }),
      ),
      tag(sys.kernel.mpu ? 'MPU' : '平坦地址空间', sys.kernel.mpu ? 'green' : 'amber'),
      '启用 MPU 时容量须为二次幂。合法的分区地址由 CLI 解析。',
    ),
    note('MPU 约束 CPU 对私有区域的访问。DMA、共享资源干扰与输出正确性需独立评估。'),
  )
}

export function timing() {
  const sys = model().system,
    k = sys.kernel,
    f = k.frame_ticks
  const chart = `<div class="timeline">${sys.apps
    .map(
      (a, i) =>
        `<div class="lane"><b>${esc(a.name)}</b><div>${sys.windows
          .filter((w) => w.app === a.name)
          .map((w) => {
            const start = Math.min(100, (w.start_ticks / Math.max(1, f)) * 100),
              len = Math.min(100, (w.length_ticks / Math.max(1, f)) * 100)
            return `<span style="left:${start}%;width:${len}%;background:${hues[i % hues.length]}" title="${w.start_ticks} → ${w.start_ticks + w.length_ticks}">${w.length_ticks}</span>`
          })
          .join('')}</div></div>`,
    )
    .join('')}<div class="ticks"><span>0</span><span>${f} tick</span></div></div>`
  function slot() {
    const end = Math.max(0, ...sys.windows.map((w) => w.start_ticks + w.length_ticks))
    const len = f > end ? Math.min(10, f - end) : 10
    update(() => {
      sys.windows.push({
        app: sys.apps.find((a) => !sys.windows.some((w) => w.app === a.name))?.name ?? sys.apps[0].name,
        start_ticks: end,
        length_ticks: len,
      })
      k.frame_ticks = Math.max(f, end + len)
    })
  }
  return stack(
    panel(
      '固定时间窗口',
      stack(
        grid(
          field('主帧周期', k, 'frame_ticks', { unit: 'tick', render: true }),
          field('节拍频率', k, 'tick_hz', { unit: 'Hz' }),
        ),
        f ? chart : note('主帧为 0，未启用固定应用窗口。'),
        table(
          ['应用', '开始 tick', '长度 tick', ''],
          sys.windows.map((w, i) => [
            input(w, 'app', { choices: names(), render: true }),
            input(w, 'start_ticks', { render: true }),
            input(w, 'length_ticks', { render: true }),
            del(() =>
              update(() => {
                sys.windows.splice(i, 1)
                if (!sys.windows.length && !protectedMode()) k.frame_ticks = 0
              }),
            ),
          ]),
          '暂无窗口',
        ),
      ),
      tools(
        btn(
          '按开始时间排序',
          () => update(() => sys.windows.sort((a, b) => a.start_ticks - b.start_ticks)),
          { kind: 'small' },
        ),
        add('添加窗口', slot),
      ),
    ),
    panel(
      '应用总预算',
      table(
        ['应用', '预算 tick', '补充周期', '阻塞上限'],
        sys.apps.map((a) => [
          esc(a.name),
          input(a, 'budget_ticks'),
          input(a, 'replenish_ticks'),
          input(a, 'max_block_ticks', { type: 'nullable' }),
        ]),
      ),
      '',
      'Standard 可用 0 / 0 关闭预算。',
    ),
    panel(
      '线程的周期与时限',
      table(
        ['线程', '周期', '预算', '补充', '截止期', 'WCET 假设'],
        sys.apps.flatMap((a) =>
          a.threads.map((t) => [
            esc(t.entry),
            input(t, 'period_ticks'),
            input(t, 'budget_ticks'),
            input(t, 'replenish_ticks'),
            input(t, 'deadline_ticks'),
            input(t, 'wcet_ticks', { type: 'nullable' }),
          ]),
        ),
      ),
      tag('单位 · tick'),
    ),
    btn('查看调度分析', () => s.navigate('analysis'), { icon: 'bar', kind: 'soft' }),
  )
}

function servicesFile(files: Json) {
  return panel(
    '静态只读文件',
    stack(
      ...Object.keys(files).map(
        (key) =>
          `<div class="inner-card">${heading(
            key,
            '',
            del(() =>
              update(() => {
                delete files[key]
              }),
            ),
          )}${field('内容', files, key)}</div>`,
      ),
      row(
        input(s, 'newFile', { local: true, placeholder: 'welcome.txt' }),
        add('添加文件', () => {
          const key = s.newFile.trim()
          if (!key || key in files) {
            info('请选择新的文件名。')
            return
          }
          update(() => {
            files[key] = ''
            s.newFile = ''
          })
        }),
      ),
    ),
  )
}
export function services() {
  const sys = model().system,
    c = sys.services
  return stack(
    `<div class="split equal">${panel(
      '基础服务',
      stack(
        toggle('结构化日志', c, 'log', '每应用有界记录'),
        toggle('事件追踪', c, 'trace', '保留调度和服务事件'),
        field('每应用工作队列', c, 'work_queue', { max: 16, unit: '槽' }),
        field('软件看门狗', c, 'watchdog_ticks', { unit: 'tick' }),
        heading('看门狗监测对象'),
        checks(c.watchdog_apps, names()),
      ),
    )}${panel(
      'Shell 控制台',
      stack(
        field('控制台应用', c, 'shell', {
          type: 'optional',
          choices: ['', ...names()],
          placeholder: '关闭',
        }),
        toggle(
          '调试快照',
          c,
          'debug_snapshot',
          '控制台调用 ss_service_debug_publish 发布线程和故障记录。限 Standard、MPU、主 SRAM 和关闭 D-cache 的静态工程。',
          { disabled: protectedMode() && !c.debug_snapshot },
        ),
        toggle('管理命令', c, 'shell_admin', '需明确应用权限和监督关系。'),
        toggle('只读文件集', c, 'filesystem', '命令行访问随固件编入的静态文件。'),
        note('串口访问者可使用所有已启用的命令。接入外部设备前请检查调试接口。', 'warn'),
      ),
    )}</div>`,
    panel(
      '应用命令',
      stack(
        !sys.commands.length ? blank('未注册扩展命令。') : '',
        ...sys.commands.map(
          (cmd, i) => `<div class="inner-card">
      ${row(
        field('接收应用', cmd, 'app', { choices: names() }),
        field('命令', cmd, 'command'),
        field('C 处理函数', cmd, 'handler'),
        del(() => update(() => sys.commands.splice(i, 1))),
      )}
      ${grid(field('帮助', cmd, 'help'), field('参数', cmd, 'argument', { choices: ['', 'u32'], type: 'optional', placeholder: '无参数' }), toggle('管理权限', cmd, 'admin'))}
    </div>`,
        ),
      ),
      add('注册命令', () =>
        update(() =>
          sys.commands.push({
            app: names().find((n) => n !== c.shell) ?? names()[0],
            command: 'device read',
            handler: 'Device_Read',
            argument: null,
            help: 'Read value',
            admin: false,
          }),
        ),
      ),
    ),
    panel(
      '共享参数',
      table(
        ['所有者', '参数名', '最小', '最大', '初始', ''],
        c.parameters.map((p: Json, i: number) => [
          input(p, 'owner', { choices: names() }),
          input(p, 'name'),
          input(p, 'minimum'),
          input(p, 'maximum'),
          input(p, 'initial'),
          del(() => update(() => c.parameters.splice(i, 1))),
        ]),
      ),
      add('添加参数', () =>
        update(() =>
          c.parameters.push({
            owner: names()[0],
            name: unique(
              'value',
              c.parameters.map((p: Json) => p.name),
            ),
            minimum: 0,
            maximum: 100,
            initial: 0,
          }),
        ),
      ),
    ),
    servicesFile(c.files),
    note(
      'UDP 帧编解码、FAT16 内存盘和更新签名校验由应用按需选择。物理网口、量产文件系统和升级写入需另行适配。',
    ),
  )
}
