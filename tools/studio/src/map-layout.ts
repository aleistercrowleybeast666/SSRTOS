import type { Point } from './map-view'

export const CARD = 206
export const RAIL = 44
type App = { key: string; height: number }
type Topic = { name: string; source: string }
type Route = { from: string; to: string }
export type Tap = Point & {
  bus: string
  port: string
  publishing: boolean
  space: number
}
const owner = (port: string) => port.split('.')[0]

// Topics rank their endpoints but never occupy an application column.
// Keep one unobstructed drop per participating application in the default layout.
export function arrangeApps(apps: App[], topics: Topic[], links: Route[]) {
  const publishers = new Map(topics.map(t => ['@' + t.name, owner(t.source)]))
  const members = new Set(publishers.values())
  const deps = links.map(link => {
    const target = owner(link.to)
    if (publishers.has(link.from)) members.add(target)
    return [publishers.get(link.from) ?? owner(link.from), target]
  })
  const ranks = new Map<string, number>()
  const groups = new Map<number, App[]>()
  for (const app of apps) {
    const rest = apps.filter(a => !ranks.has(a.key))
    // Break cycles deterministically, without editing the route table.
    const next = rest.find(a => deps.every(([from,to]) => to !== a.key || ranks.has(from))) ?? rest[0] ?? app
    const inputs = deps.filter(([,to]) => to === next.key)
    const rank = !deps.length && !topics.length
      ? ranks.size % Math.min(3, Math.ceil(Math.sqrt(apps.length)))
      : Math.min(6, Math.max(0, ...inputs.map(([from]) => (ranks.get(from) ?? -1) + 1)))
    ranks.set(next.key, rank)
    const group = groups.get(rank) ?? []
    group.push(next)
    groups.set(rank, group)
  }
  const columns: App[][] = []
  for (const [, group] of [...groups.entries()].sort(([a],[b]) => a - b)) {
    const connected = group.filter(a => members.has(a.key))
    const stacks = Array.from({length: Math.max(1, connected.length)}, (): App[] => [])
    group.filter(a => !members.has(a.key)).forEach((a,i) => stacks[i % stacks.length].push(a))
    connected.forEach((a,i) => stacks[i].push(a))
    columns.push(...stacks)
  }
  const depths = columns.map(stack => stack.reduce((n, a) => n + a.height + 40, 0))
  const depth = Math.max(0, ...depths)
  const result = new Map<string, Point>()
  columns.forEach((stack, i) => {
    const bottom = members.has(stack[stack.length - 1].key)
    let y = 54 + (topics.length ? (depth - depths[i]) * (bottom ? 1 : 0.5) : 0)
    for (const app of stack) {
      result.set(app.key, { x: 42 + i * (CARD + (topics.length ? 110 : 106)), y })
      y += app.height + 40
    }
  })
  return result
}

// Preserve original connection indices, even for multiple inputs on the same
// card. Publishers have their own keys because they are not extra subscriptions.
export function busTaps(apps: App[], topics: Topic[], links: Route[], positions: Map<string, Point>) {
  const taps = new Map<number | string, Tap>()
  const endpoints = new Map<string, Tap[]>()
  function add(id: number | string, bus: string, port: string) {
    const key = owner(port)
    const group = endpoints.get(key) ?? []
    const tap = { bus, port, publishing: typeof id === 'string', x: 0, y: 0, space: 0 }
    group.push(tap)
    endpoints.set(key, group)
    taps.set(id, tap)
  }
  for (const t of topics) add('@' + t.name, '@' + t.name, t.source)
  links.forEach((c, index) => { if (c.from.startsWith('@')) add(index, c.from, c.to) })
  for (const app of apps) {
    const p = positions.get(app.key)
    const group = endpoints.get(app.key)
    if (!p || !group) continue
    group.forEach((tap,i) => {
      tap.space = CARD / group.length
      tap.x = p.x + (i + 0.5) * tap.space
      tap.y = p.y + app.height
    })
  }
  return taps
}
