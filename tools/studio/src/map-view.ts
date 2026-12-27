// View coordinates are CSS pixels. Node positions stay in project-map coordinates.
export type Point = { x: number; y: number }
export type Box = Point & { width: number; height: number }
export type Camera = Point & { zoom: number; autoFit: boolean }
export const initialCamera = (): Camera => ({ x: 0, y: 0, zoom: 1, autoFit: true })

export function mapPoint(view: Camera, p: Point): Point {
  return { x: (p.x - view.x) / view.zoom, y: (p.y - view.y) / view.zoom }
}

export function fitView(view: Camera, box: Box, width: number, height: number) {
  if (width <= 0 || height <= 0) return
  const zoom = Math.min(1.1, width / box.width, height / box.height)
  view.x = (width - box.width * zoom) / 2 - box.x * zoom
  view.y = (height - box.height * zoom) / 2 - box.y * zoom
  view.zoom = zoom
  view.autoFit = true
}

export function zoomView(view: Camera, at: Point, factor: number, floor: number) {
  if (!Number.isFinite(factor) || factor <= 0) return
  const zoom = Math.max(Math.min(floor, 0.12), Math.min(3.5, view.zoom * factor))
  if (zoom === view.zoom) return
  const p = mapPoint(view, at)
  view.x = at.x - p.x * zoom
  view.y = at.y - p.y * zoom
  view.zoom = zoom
  view.autoFit = false
}

export function wheelFactor(delta: number, mode: number, height: number) {
  const pixels = delta * (mode === 1 ? 16 : mode === 2 ? height : 1)
  return Math.exp(-Math.max(-240, Math.min(240, pixels)) * 0.0018)
}

export type Drag = {
  move: (point: Point) => void
  end: (event: PointerEvent, moved: boolean) => void
  cancel: () => void
}

export function attachCanvas(
  viewport: HTMLElement,
  surface: HTMLElement,
  view: Camera,
  bounds: () => Box,
  label: HTMLElement,
  start: (target: Element, at: Point) => Drag | undefined,
  busy: () => boolean,
) {
  const listeners = new AbortController()
  const options = { signal: listeners.signal }
  const local = (e: MouseEvent) => {
    const rect = viewport.getBoundingClientRect()
    return { x: e.clientX - rect.left, y: e.clientY - rect.top }
  }
  const center = () => ({ x: viewport.clientWidth / 2, y: viewport.clientHeight / 2 })
  const paint = () => {
    const { x, y, zoom } = view
    surface.style.transform = `translate(${x}px, ${y}px) scale(${zoom})`
    const spacing = 20 * zoom * 2 ** Math.round(-Math.log2(zoom))
    viewport.style.backgroundSize = `${spacing}px ${spacing}px`
    viewport.style.backgroundPosition = `${x % spacing}px ${y % spacing}px`
    const percent = Math.round(zoom * 100) + '%'
    if (label.textContent !== percent) label.textContent = percent
  }
  const fit = () => {
    fitView(view, bounds(), viewport.clientWidth, viewport.clientHeight)
    paint()
  }
  const zoom = (factor: number, anchor = center()) => {
    const box = bounds()
    zoomView(view, anchor, factor, Math.min(viewport.clientWidth / box.width, viewport.clientHeight / box.height))
    paint()
  }
  const reveal = (box: Box) => {
    const { x, y } = center()
    const k = view.zoom
    const dx = view.x + box.x * k, dy = view.y + box.y * k
    if (dx >= 0 && dy >= 0 && dx + box.width * k <= 2*x && dy + box.height * k <= 2*y) return
    view.x = x - (box.x + box.width / 2) * k
    view.y = y - (box.y + box.height / 2) * k
    view.autoFit = false
    paint()
  }

  let gesture: { id: number; origin: Point; drag: Drag; panning: boolean; moved: boolean } | undefined
  function finish(event?: PointerEvent) {
    const current = gesture
    if (!current || (event && event.pointerId !== current.id)) return
    gesture = undefined
    viewport.classList.remove('panning')
    if (viewport.hasPointerCapture(current.id)) viewport.releasePointerCapture(current.id)
    if (event?.type === 'pointerup' && !busy()) current.drag.end(event, current.moved)
    else current.drag.cancel()
  }
  function pan(origin: Point): Drag {
    const initial = { ...view }
    viewport.classList.add('panning')
    return {
      move(p) {
        view.x = initial.x + p.x - origin.x
        view.y = initial.y + p.y - origin.y
        view.autoFit = false
        paint()
      },
      end() {},
      cancel() { Object.assign(view, initial); paint() },
    }
  }
  viewport.addEventListener('pointerdown', (e) => {
    if (gesture || busy() || !e.isPrimary || ![0, 1, 2].includes(e.button)) return
    const target = e.target as Element
    const point = local(e)
    const background = !target.closest('[data-node],[data-link],[data-publisher],button')
    const panning = e.button !== 0 || background
    const drag = panning ? pan(point) : start(target, mapPoint(view, point))
    if (!drag) return
    e.preventDefault()
    viewport.focus({ preventScroll: true })
    gesture = { id: e.pointerId, origin: point, drag, panning, moved: false }
    viewport.setPointerCapture(e.pointerId)
  }, options)
  viewport.addEventListener('pointermove', (e) => {
    if (!gesture || gesture.id !== e.pointerId) return
    const p = local(e)
    if (!gesture.moved && Math.hypot(p.x - gesture.origin.x, p.y - gesture.origin.y) < 3) return
    gesture.moved = true
    gesture.drag.move(gesture.panning ? p : mapPoint(view, p))
  }, options)
  for (const name of ['pointerup', 'pointercancel', 'lostpointercapture'] as const)
    viewport.addEventListener(name, finish, options)
  window.addEventListener('blur', () => finish(), options)
  viewport.addEventListener('contextmenu', (e) => e.preventDefault(), options)
  viewport.addEventListener('wheel', (e) => {
    e.preventDefault()
    if (!gesture && !busy() && e.deltaY)
      zoom(wheelFactor(e.deltaY, e.deltaMode, viewport.clientHeight), local(e))
  }, { ...options, passive: false })
  viewport.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && gesture) {
      e.preventDefault()
      e.stopPropagation()
      finish()
      return
    }
    if (busy() || gesture || e.ctrlKey || e.metaKey || e.altKey) return
    if (e.key === '0') fit()
    else if (e.key === '+' || e.key === '=') zoom(1.2)
    else if (e.key === '-') zoom(1 / 1.2)
    else if (e.target === viewport && ['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key)) {
      view.x += e.key === 'ArrowLeft' ? 40 : e.key === 'ArrowRight' ? -40 : 0
      view.y += e.key === 'ArrowUp' ? 40 : e.key === 'ArrowDown' ? -40 : 0
      view.autoFit = false
      paint()
    } else return
    e.preventDefault()
  }, options)
  const resize = new ResizeObserver(() => { if (view.autoFit && !gesture) fit() })
  resize.observe(viewport)
  if (view.autoFit) fit()
  else paint()
  return {
    zoom, fit, reveal,
    dispose() {
      resize.disconnect()
      listeners.abort()
      finish()
    },
  }
}
