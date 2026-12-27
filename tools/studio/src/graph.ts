import { attachCanvas, type Drag, type Point } from './map-view'
import { tr } from './locale'
import { Link, Port } from './api'
import { formatType, isRecord, sameType } from './ports'
import { icon } from './icons'
import {
  $,
  currentApp,
  enumValues,
  hues,
  info,
  model,
  protectedMode,
  state as s,
  unique,
  update,
} from './state'
import {
  action,
  add,
  blank,
  btn,
  del,
  esc,
  field,
  grid,
  note,
  panel,
  row,
  stack,
  tag,
  toggle,
  tools,
} from './widgets'

type Pin = { key: string; label: string; port?: Port; input: boolean }
type Block = {
  key: string
  title: string
  color: string
  pins: Pin[]
  topic: boolean
  index: number
  height: number
}
let camera: ReturnType<typeof attachCanvas> | undefined
export function unmountGraph() {
  camera?.dispose()
  camera = undefined
}
const WIDTH = 206,
  PORT = 30,
  TOP = 66
const pos = (b: Block) => s.positions.get(b.key)!
let nodes: Block[] = []
const sys = () => model().system
const reading = () => s.page === 'structure'
function selected(key: string) {
  return reading() && s.selectedLink < 0 && (s.focusTopic || currentApp()?.name) === key
}
export function focusNode(key: string, scroll = true) {
  const node = nodes.find(b => b.key === key)
  if (!node) return
  s.showInspector = true
  s.selectedLink = -1
  s.wireSource = ''
  s.focusTopic = node.topic ? key : ''
  if (!node.topic) s.selectedApp = node.index
  s.render()
  if (scroll) camera?.reveal({ ...pos(node), width: WIDTH, height: node.height })
}
function inspectPin(b: Block, pin: Pin) {
  const matches = sys().connections.flatMap((l, i) =>
    (pin.input ? l.to === pin.key : l.from === pin.key) ? [i] : [])
  if (matches.length === 1) {
    s.showInspector = true
    s.selectedLink = matches[0]
    s.focusTopic = ''
    s.render()
  } else focusNode(b.key, false)
}
const full = (app: string, p: Port) => app + '.' + p.name
function outputOptions() {
  return [
    ...sys().apps.flatMap((a) =>
      a.ports.filter((p) => p.direction === 'Output').map((p) => full(a.name, p)),
    ),
    ...sys().topics.map((t) => '@' + t.name),
  ]
}
function inputOptions() {
  return sys().apps.flatMap((a) =>
    a.ports.filter((p) => p.direction === 'Input').map((p) => full(a.name, p)),
  )
}
function resolve(key: string) {
  if (key.startsWith('@')) key = sys().topics.find((t) => '@' + t.name === key)?.source ?? ''
  const [app, name] = key.split('.')
  return sys()
    .apps.find((a) => a.name === app)
    ?.ports.find((p) => p.name === name)
}
function newLink(from: string, to: string) {
  if (!from || !to) {
    info(tr('请先添加输出端口和输入端口。'))
    return
  }
  const a = resolve(from),
    b = resolve(to)
  const channel = a?.accepts.find((c) => b?.accepts.includes(c))
  if (!a || !b || a.direction !== 'Output' || b.direction !== 'Input' || !sameType(a,b) || !channel) {
    s.wireSource = ''
    s.render()
    info(tr('请选择同一数据类型、版本和通道的输入端口。'))
    return
  }
  s.showInspector = true
  const existing = sys().connections.findIndex((c) => c.to === to)
  if (existing >= 0) {
    s.selectedLink = existing
    s.wireSource = ''
    s.render()
    info(tr('此输入已有连接，请编辑原有路由。'))
    return
  }
  update(() => {
    s.selectedLink = sys().connections.length
    sys().connections.push({
      from,
      to,
      channel,
      capacity: 1,
      overflow: 'reject',
      max_age_ticks: 0,
      shared: false,
    })
    s.wireSource = ''
  })
}
function linkNext() {
  const src = s.wireSource || outputOptions()[0]
  const free = inputOptions().filter((name) => !sys().connections.some((c) => c.to === name))
  const source = src && resolve(src)
  const dst =
    free.find((name) => {
      const target = resolve(name)
      return (
        source &&
        target &&
        sameType(source, target) &&
        source.accepts.some((c) => target.accepts.includes(c))
      )
    })
  if (!src || !dst) {
    info(src && free.length ? tr('请选择同一数据类型、版本和通道的输入端口。') :
      tr('还需一个输出端口和一个空闲输入端口。'))
    return
  }
  newLink(src, dst)
}
function topic() {
  const source =
    s.wireSource && !s.wireSource.startsWith('@')
      ? s.wireSource
      : outputOptions().find((o) => !o.startsWith('@'))
  if (!source) {
    info(tr('为应用声明输出端口后可创建命名主题。'))
    return
  }
  const name = unique(
    'bus',
    sys().topics.map((t) => t.name),
  )
  update(() => {
    sys().topics.push({ name, source })
    s.selectedLink = -1
    s.wireSource = '@' + name
    s.showInspector = true
    resetLayout()
  })
}
function resetLayout() {
  s.positions.clear()
  s.camera.autoFit = true
}
function reroute() {
  s.wireSource = ''
  resetLayout()
}
function layout() {
  nodes = sys().apps.map((a, index) => ({
    key: a.name,
    title: a.name,
    color: hues[index % hues.length],
    topic: false,
    index,
    height: 96 + Math.max(1, a.ports.length) * PORT,
    pins: a.ports.map((p) => ({
      key: full(a.name, p),
      label: p.name,
      port: p,
      input: p.direction === 'Input',
    })),
  }))
  for (const [index, t] of sys().topics.entries()) {
    const key = '@' + t.name
    const p = resolve(t.source)
    nodes.push({
      key,
      title: key,
      color: '#a96618',
      topic: true,
      index,
      height: 124,
      pins: [
        { key: key + '/in', input: true, label: tr('发布者'), port: p },
        { key, input: false, label: tr('订阅端'), port: p },
      ],
    })
  }
  const columns = new Map<string, number>(),
    used = new Map<number, number>()
  const deps = [
    ...sys().connections.map((c) => [c.from.split('.')[0], c.to.split('.')[0]]),
    ...sys().topics.map((t) => [t.source.split('.')[0], '@' + t.name]),
  ]
  // Place leaves in successive columns. Break cycles deterministically by
  // choosing the first remaining block, without changing any route.
  for (const n of nodes) {
    const unresolved = nodes.filter((b) => !columns.has(b.key))
    const b =
      unresolved.find((b) => deps.every(([k, d]) => d !== b.key || columns.has(k))) ?? unresolved[0] ?? n
    const col = !deps.length && nodes.length > 1 ? b.index % Math.min(3, Math.ceil(Math.sqrt(nodes.length))) : Math.min(
      6,
      Math.max(0, ...deps.filter(([, d]) => d === b.key).map(([k]) => (columns.get(k) ?? -1) + 1)),
    )
    columns.set(b.key, col)
    const y = used.get(col) ?? 54
    used.set(col, y + b.height + 40)
    if (!s.positions.has(b.key)) s.positions.set(b.key, { x: 42 + col * 312, y })
  }
}
function anchor(key: string): Point | undefined {
  for (const b of nodes) {
    const i = b.pins.findIndex((p) => p.key === key)
    if (i >= 0) {
      const p = pos(b)
      return { x: p.x + (b.pins[i].input ? 0 : WIDTH), y: p.y + TOP + i * PORT }
    }
  }
}
function curve(from: Point, to: Point) {
  const d = Math.max(45, Math.abs(to.x - from.x) * 0.48)
  if (to.x >= from.x + 12)
    return `M${from.x} ${from.y} C${from.x + d} ${from.y} ${to.x - d} ${to.y} ${to.x} ${to.y}`
  const y = Math.max(from.y, to.y) + 64
  return `M${from.x} ${from.y} C${from.x + 72} ${from.y} ${from.x + 72} ${y} ${from.x} ${y} H${to.x} C${to.x - 72} ${y} ${to.x - 72} ${to.y} ${to.x} ${to.y}`
}
function lines() {
  // Carry long routes below intervening nodes. In particular, a direct queue
  // must not obscure the publisher-to-topic path at the same y coordinate.
  let lane = Math.max(0, ...nodes.map((b) => pos(b).y + b.height))
  let back = false
  const path = (from: string, to: string, name: string, index: number) => {
    const start = anchor(from),
      end = anchor(to)
    if (!start || !end) return ''
    if (end.x < start.x + 12) back = true
    const x = (start.x + end.x) / 2
    const bypass =
      end.x - start.x > WIDTH + 48 &&
      nodes.some(
        (b) =>
          pos(b).x > start.x &&
          pos(b).x + WIDTH < end.x &&
          pos(b).y < Math.max(start.y, end.y) + 14 &&
          pos(b).y + b.height > Math.min(start.y, end.y) - 14,
      )
    const y = bypass
      ? (lane += 30)
      : end.x >= start.x + 12
        ? (start.y + end.y) / 2
        : Math.max(start.y, end.y) + 64
    const d = bypass
      ? `M${start.x} ${start.y} h8 q10 0 10 10 V${y - 10} q0 10 10 10 H${end.x - 28} q10 0 10 -10 V${end.y + 10} q0 -10 10 -10 h8`
      : curve(start, end)
    const selected = index >= 0 && index === s.selectedLink
    const active = reading() && !selected && s.selectedLink < 0 &&
      [from, to].some(k => k.split(/[./]/)[0] === (s.focusTopic || currentApp()?.name))
    const accessible = index >= 0
      ? `role="button" tabindex="0" aria-label="${esc(from)} → ${esc(to)} · ${esc(name)}"` : ''
    return `<g ${accessible} class="wire ${active ? 'related' : ''} ${index < 0 ? 'publisher' : selected ? 'chosen' : ''}" ${index >= 0 ? `data-link="${index}"` : ''}>
      <path d="${d}" class="hit"/><path d="${d}"/><polyline class="wire-arrow" points="${end.x-17},${end.y-4} ${end.x-10},${end.y} ${end.x-17},${end.y+4}"/><g transform="translate(${x} ${y})"><rect x="-32" y="-11" width="64" height="22" rx="6"/><text text-anchor="middle" y="4">${esc(name)}</text></g></g>`
  }
  const html =
    sys()
      .topics.map((t) => path(t.source, '@' + t.name + '/in', tr('发布'), -1))
      .join('') +
    sys()
      .connections.map((l, i) => path(l.from, l.to, l.channel, i))
      .join('') +
    `<path id="rubber" fill="none"/>`
  return { html, bottom: lane, back }
}
function block(b: Block) {
  const p = pos(b)
  const app = b.topic ? null : sys().apps[b.index]
  const packs = app?.drivers?.length ?? 0
  const label = b.topic ? tr('主题') : packs ? tr('驱动包') + ' × ' + packs : 'APP'
  const pins = b.pins.map(pin => {
    const route = sys().connections[s.selectedLink]
    const highlighted = pin.key === s.wireSource || (route && (route.from === pin.key || route.to === pin.key))
    const attrs = reading()
      ? `data-socket="${esc(pin.key)}" ${action(() => inspectPin(b, pin))}`
      : `data-end="${esc(pin.key)}" ${b.topic && pin.input ? 'disabled' : ''}`
    return `<button type="button" class="socket ${pin.input?'in':'out'} ${highlighted?'drawing':''}"
        ${attrs} title="${esc(pin.key)} · ${esc(pin.port && formatType(pin.port))} · ${esc(pin.port?.accepts.join(' / '))}"><i></i>
        <span>${esc(pin.label)}</span><small>${esc(pin.port?.data_type ?? '?')}</small></button>`
  }).join('')
  const title = `${icon(b.topic ? 'wire' : packs ? 'circuit' : 'apps', 16)}
      <b>${esc(b.title)}</b><small>${esc(label)}</small>`
  const idle = !pins && (reading()
    ? `<button class="map-idle" ${action(()=>focusNode(b.key,false))}>${tr('尚未声明端口')}</button>`
    : `<button class="no-pin" ${action(() => {
        s.selectedApp = b.index
        s.appTab = 'ports'
        return s.navigate('apps')
      })}>${tr('＋ 添加端口')}</button>`)
  return `<article class="node map-node ${b.topic?'topic-node':''} ${selected(b.key)?'inspected':''}"
      data-node="${esc(b.key)}" style="--accent:${b.color};left:${p.x}px;top:${p.y}px;width:${WIDTH}px">
      <header data-drag>${reading()
        ? `<button type="button" class="inspect-title" title="${esc(b.title)}" aria-pressed="${selected(b.key)}"
            ${action(()=>focusNode(b.key,false))}>${title}</button>`
        : `<div class="inspect-title" title="${esc(b.title)}">${title}</div>`}
      </header>
      <div class="node-body">${pins || idle}</div>
      ${app ? `<div class="node-meta">${icon('kernel',13)} ${app.threads.length} ${tr('线程')}
        <span>${icon('lock',12)} ${app.permissions.length} ${tr('授权')}</span></div>` : ''}
    </article>`
}

function dimensions(wires: ReturnType<typeof lines>) {
  const side = wires.back ? 78 : 32
  const points = nodes.map(pos)
  const x = (points.length ? Math.min(...points.map(p => p.x)) : 0) - side
  const y = (points.length ? Math.min(...points.map(p => p.y)) : 0) - 28
  return {
    x, y,
    width: Math.max(0, ...points.map(p => p.x + WIDTH)) + side - x,
    height: wires.bottom + (wires.back ? 80 : 32) - y,
  }
}
function canvas(controls: string, summary: string) {
  const wires = lines()
  const hint = tr('滚轮缩放，左键拖空白处或右键拖动画布。按 0 显示全图。')
  const square = 'quiet square'
  const panelTitle = s.showInspector ? tr('收起详情') : tr('展开详情')
  const zoomTools = tools(
    btn('', () => camera?.zoom(1 / 1.2), { icon: 'zoomOut', kind: square, title: tr('缩小'), id: 'map-out' }),
    `<button type="button" id="map-zoom" data-id="map-fit" title="${tr('显示全图 (0)')} · ${hint}"
        aria-label="${tr('显示全图 (0)')}" ${action(() => camera?.fit())}>${Math.round(s.camera.zoom * 100)}%</button>`,
    btn('', () => camera?.zoom(1.2), { icon: 'zoomIn', kind: square, title: tr('放大'), id: 'map-in' }),
    btn('', () => { resetLayout(); s.render() }, { icon: 'arrange', kind: square, title: tr('自动布局'), id: 'map-layout' }),
    btn('', () => { s.showInspector = !s.showInspector; s.render() },
      { icon: 'details', kind: square, title: panelTitle, id: 'map-toggle' }),
  )
  const editing = controls || tools(add(tr('新增主题'), topic), add(tr('新增连线'), linkNext),
    btn(tr('返回查看'), () => s.navigate('structure'), { id: 'map-done', icon: 'check', kind: 'primary small' }))
  const locator = reading() && field(tr('定位'), {key: s.focusTopic || currentApp()?.name || ''}, 'key', {
    local:true, choices:nodes.map(b=>b.key), onChange: v=>focusNode(v),
  })
  return `<section class="canvas-card">
    <div class="canvas-tools">${zoomTools}${editing}</div>
    <div class="viewport" id="viewport" tabindex="0" role="region" aria-label="${tr('工程结构')} · ${hint}">
      <div class="surface" id="surface">
        <svg id="wires" width="100%" height="100%">${wires.html}</svg>${nodes.map(block).join('')}
      </div>
    </div>
    <div class="canvas-foot">${reading()
      ? `<span title="${hint}">${esc(summary)}</span>` + locator
      : s.wireSource
        ? `<span>${tr('已选')} <b>${esc(s.wireSource)}</b>${tr('，点击目标输入')}</span>${btn(
            tr('取消'),
            () => { s.wireSource = ''; s.render() },
            { kind: 'small quiet' },
          )}`
        : `<span title="${hint}">${tr('从输出拖到输入，或依次点击两个端口。')}</span>`
    }</div>
    </section>`
}
function removeLink(c: Link) {
  update(() => {
    sys().connections.splice(sys().connections.indexOf(c), 1)
    s.selectedLink = -1
  })
}
function linkContract(c: Link) {
  const source = resolve(c.from)
  const target = resolve(c.to)
  if (!source || !target) return ''
  if (!sameType(source, target)) {
    return stack(
      `<div class="port-contract">${row(tag(formatType(source)), icon('arrow', 13), tag(formatType(target)))}</div>`,
      note(tr('两端的类型名、长度和格式版本必须一致。'), 'warn'),
    )
  }
  if (!source.accepts.includes(c.channel) || !target.accepts.includes(c.channel))
    return note(tr('请在两个端口启用当前通道。'), 'warn')
  if (!isRecord(source)) return ''
  // Direct connections and all topic aliases share the same publishing port.
  const width = source.message_bytes
  const receivers = sys().connections.filter((link) => resolve(link.from) === source).length
  const total = width ? width * receivers : undefined
  return `<div class="port-contract" data-id="port-contract">${row(
    tag(formatType(source)),
    tag(tr('单次发布合计') + ' ' + (total ?? '?') + ' / 1024 B', total && total > 1024 ? 'failed' : ''),
  )}</div>`
}
function inspector() {
  const c = sys().connections[s.selectedLink]
  const links = sys()
    .connections.map(
      (link, i) => `<button type="button" class="link-item ${c === link ? 'selected' : ''}" ${action(
        () => selectLink(i),
      )}>
    <b>${esc(link.from)}</b><span>${icon('arrow', 13)}${esc(link.to)}</span><small>${esc(link.channel)}</small></button>`,
    )
    .join('')
  const topicEditor = sys().topics.map(
    (t, i) => `<div class="inner-card">${row(
      field(tr('主题名'), t, 'name', {
        render: true,
        onChange: (v, old) => {
          for (const l of sys().connections) if (l.from === '@' + old) l.from = '@' + v
          if (s.wireSource === '@' + old) s.wireSource = '@' + v
        },
      }),
      del(() =>
        update(() => {
          sys().topics.splice(i, 1)
          s.wireSource = ''
        }),
      ),
    )}
    ${field(tr('发布端口'), t, 'source', { choices: outputOptions().filter((v) => !v.startsWith('@')), render: true })}</div>`,
  )
  return stack(
    c
      ? panel(
          tr('连接属性'),
          stack(
            field(tr('源端口或主题'), c, 'from', {
              choices: outputOptions(),
              render: true,
              onChange: reroute,
            }),
            field(tr('接收端口'), c, 'to', { choices: inputOptions(), render: true, onChange: reroute }),
            grid(
              field(tr('通道'), c, 'channel', {
                choices: enumValues('Channel'),
                render: true,
                onChange: (v) => {
                  if (v !== 'State') c.shared = false
                  if (['State', 'Event', 'Rpc'].includes(v)) c.capacity = 1
                },
              }),
              field(tr('容量'), c, 'capacity', {
                disabled: ['State', 'Event', 'Rpc'].includes(c.channel),
              }),
            ),
            linkContract(c),
            field(tr('溢出处理'), c, 'overflow', {
              choices: enumValues('Overflow').filter((v) => !protectedMode() || v !== 'block'),
            }),
            field(tr('有效期'), c, 'max_age_ticks', { unit: 'tick' }),
            toggle(tr('静态共享 State'), c, 'shared', '', { disabled: c.channel !== 'State' }),
          ),
          del(() => removeLink(c), tr('删除连接')),
        )
      : '',
    panel(tr('路由'), links || blank(tr('暂无路由')), tag(sys().connections.length)),
    ...topicEditor,
    btn(
      tr('编辑端口'),
      () => {
        s.appTab = 'ports'
        return s.navigate('apps')
      },
      { icon: 'apps' },
    ),
  )
}
export function graph(detail = '', controls = '', summary = '') {
  layout()
  const panel = s.showInspector ? `<aside class="inspector">${detail || inspector()}</aside>` : ''
  return `<div class="graph-grid ${panel ? '' : 'map-wide'}">${canvas(controls, summary)}${panel}</div>`
}

function selectLink(index: number) {
  s.selectedLink = index
  s.wireSource = ''
  s.focusTopic = ''
  s.showInspector = true
  s.render()
}

function dragNode(element: HTMLElement, down: Point, redraw: () => void): Drag {
  const b = nodes.find(n => n.key === element.dataset.node)!
  const initial = pos(b)
  const autoFit = s.camera.autoFit
  const place = (point: Point) => {
    s.positions.set(b.key, point)
    element.style.left = point.x + 'px'
    element.style.top = point.y + 'px'
    redraw()
  }
  return {
    move(at) {
      s.camera.autoFit = false
      element.classList.add('drag')
      place({ x: initial.x + at.x - down.x, y: initial.y + at.y - down.y })
    },
    end(_, moved) {
      element.classList.remove('drag')
      if (!moved && reading()) focusNode(b.key, false)
    },
    cancel() {
      element.classList.remove('drag')
      s.camera.autoFit = autoFit
      place(initial)
    },
  }
}

function chooseInput(key: string) {
  if (s.wireSource) return newLink(s.wireSource, key)
  const index = sys().connections.findIndex(c => c.to === key)
  if (index >= 0) selectLink(index)
  else info(tr('先选择一个输出端口。'))
}

function dragWire(pin: HTMLButtonElement): Drag {
  const key = pin.dataset.end!
  const input = pin.classList.contains('in')
  const origin = anchor(key)!
  const rubber = $<SVGElement>('#rubber')
  const previous = pin.classList.contains('drawing')
  if (!input) pin.classList.add('drawing')
  const clear = () => {
    rubber.removeAttribute('d')
    pin.classList.toggle('drawing', previous)
  }
  return {
    move(at) {
      if (!input) rubber.setAttribute('d', curve(origin, at))
    },
    end(e, moved) {
      clear()
      const dst = document.elementFromPoint(e.clientX, e.clientY)
        ?.closest<HTMLButtonElement>('.socket.in[data-end]')
      if (input) {
        if (dst === pin && !moved) chooseInput(key)
      } else if (dst && !dst.disabled) newLink(key, dst.dataset.end!)
      else if (!moved) {
        s.wireSource = key
        s.render()
      }
    },
    cancel: clear,
  }
}

export function mountGraph() {
  const viewport = $('#viewport'), surface = $('#surface'), wires = $<SVGElement>('#wires')
  if (!viewport) return
  // Keep expensive routing out of wheel and pan events. Recompute only when
  // a node moves or a full model render produces a new set of routes.
  let box = dimensions(lines())
  const redraw = () => {
    const routes = lines()
    wires.innerHTML = routes.html
    box = dimensions(routes)
  }
  camera = attachCanvas(viewport, surface, s.camera, () => box, $('#map-zoom'), (target, down) => {
    const handle = target.closest<HTMLElement>('[data-drag]')
    if (handle) return dragNode(handle.closest<HTMLElement>('[data-node]')!, down, redraw)
    const pin = target.closest<HTMLButtonElement>('[data-end]')
    if (!reading() && pin && !pin.disabled) return dragWire(pin)
  }, () => Boolean(s.busy))
  surface.addEventListener('focusin', e => {
    const item = e.target as Element
    if (!item.matches(':focus-visible')) return
    const card = item.closest<HTMLElement>('[data-node]')
    const b = card && nodes.find(n => n.key === card.dataset.node)
    if (b) camera?.reveal({ ...pos(b), width: WIDTH, height: b.height })
    else if (item.hasAttribute('data-link')) {
      const label = item.querySelector('rect')
      if (label) {
        const r = label.getBoundingClientRect()
        const v = viewport.getBoundingClientRect()
        const k = s.camera.zoom
        camera?.reveal({ x: (r.left - v.left - s.camera.x) / k, y: (r.top - v.top - s.camera.y) / k,
          width: r.width / k, height: r.height / k })
      }
    }
  })
  wires.onclick = e => {
    const link = (e.target as Element).closest<SVGElement>('[data-link]')
    if (link && !s.busy) selectLink(Number(link.dataset.link))
  }
  surface.onkeydown = e => {
    if (s.busy || !['Enter', ' '].includes(e.key)) return
    const wire = (e.target as Element).closest<SVGElement>('[data-link]')
    if (wire) {
      e.preventDefault()
      selectLink(Number(wire.dataset.link))
      return
    }
    const pin = (e.target as Element).closest<HTMLButtonElement>('[data-end]')
    if (!pin || pin.disabled) return
    e.preventDefault()
    const key = pin.dataset.end!
    if (pin.classList.contains('out')) {
      s.wireSource = key
      s.render()
      $<HTMLButtonElement>('.socket.in:not(:disabled)')?.focus({ preventScroll: true })
    } else chooseInput(key)
  }
}
