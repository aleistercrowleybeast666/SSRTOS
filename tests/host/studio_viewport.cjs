// Exercise the production viewport handlers with synthetic events. No GUI or probe required.
const assert = require('node:assert/strict')
const path = require('node:path')
const { buildSync } = require('esbuild')

const source = path.resolve(__dirname, '../../tools/studio/src/map-view.ts')
const bundle = buildSync({ entryPoints: [source], write: false, platform: 'node', format: 'cjs' })
const mod = { exports: {} }
const win = new EventTarget()
class Resize {
  constructor(fn) { this.resize = fn }
  observe(target) { target.observer = this }
  disconnect() { this.disconnected = true }
}
new Function('module','exports','window','ResizeObserver', bundle.outputFiles[0].text)(mod, mod.exports, win, Resize)
const { initialCamera, fitView, mapPoint, zoomView, wheelFactor, attachCanvas } = mod.exports

function near(x, y) { assert.ok(Math.abs(x - y) < 1e-8, x + ' != ' + y) }
function samePoint(a, b) { near(a.x, b.x); near(a.y, b.y) }
const box = { x: -230, y: -120, width: 1540, height: 880 }
for (const [w,h] of [[320,240],[1050,550],[1920,850],[80,100]]) {
  const view = initialCamera()
  fitView(view, box, w, h)
  samePoint(mapPoint(view, { x: w/2, y: h/2 }), { x: 540, y: 320 })
  assert.ok(view.zoom * box.width <= w + 1e-9 && view.zoom * box.height <= h + 1e-9)
  const p = { x: w*0.83, y: h*0.21 }
  const anchor = mapPoint(view, p)
  const floor = view.zoom
  for (const mode of [0, 1, 2]) {
    for (const amount of [-1, -1000, 2, 2500, -100]) {
      zoomView(view, p, wheelFactor(amount, mode, h), floor)
      samePoint(mapPoint(view, p), anchor)
      assert.ok(view.zoom >= Math.min(0.12, floor) && view.zoom <= 3.5)
    }
  }
}

class Viewport extends EventTarget {
  clientWidth = 800
  clientHeight = 550
  style = {}
  captured = new Set()
  classList = { add() {}, remove() {} }
  getBoundingClientRect() { return { left: 87, top: 33 } }
  focus() {}
  closest() { return this.hit }
  setPointerCapture(id) { this.captured.add(id) }
  hasPointerCapture(id) { return this.captured.has(id) }
  releasePointerCapture(id) { this.captured.delete(id) }
  send(name, opts = {}) {
    const event = Object.assign(new Event(name, { cancelable: true }),
      { clientX: 200, clientY: 100, button: 0, pointerId: 1, isPrimary: true, deltaMode: 0 }, opts)
    this.dispatchEvent(event)
    return event
  }
}
const viewport = new Viewport()
const surface = { style:{} }, label = {}
const camera = initialCamera()
const calls = []
let busy = false
const mount = () => attachCanvas(viewport, surface, camera, () => box, label, (_, at) => {
  calls.push(['start', at])
  return {
    move(p) { calls.push(['move', p]) },
    end(_, moved) { calls.push(['end', moved]) },
    cancel() { calls.push(['cancel']) },
  }
}, () => busy)
const control = mount()
const at = { x: 113, y: 67 }
const before = mapPoint(camera, at)
assert.ok(viewport.send('wheel', { deltaY: -115 }).defaultPrevented)
samePoint(mapPoint(camera, at), before)
assert.equal(camera.autoFit, false)
assert.equal(label.textContent, Math.round(camera.zoom * 100) + '%')
assert.ok(viewport.send('contextmenu').defaultPrevented)
for (const button of [0, 1, 2]) {
  // Left on empty space, middle/right even on top of a node.
  viewport.hit = button !== 0
  const old = { ...camera }
  viewport.send('pointerdown', { button })
  viewport.send('pointermove', { pointerId: 9, clientX: 600 })
  viewport.send('wheel', { deltaY: 100 })
  assert.deepEqual(camera, old)
  viewport.send('pointermove', { clientX: 242, clientY: 49 })
  viewport.send('pointerup')
  samePoint(camera, { x: old.x + 42, y: old.y - 51 })
  assert.equal(viewport.captured.size, 0)
  assert.deepEqual(calls, [])
}
for (const event of ['pointercancel', 'lostpointercapture', 'blur', 'Escape']) {
  const old = { ...camera }
  viewport.send('pointerdown', { button: 2 })
  viewport.send('pointermove', { clientX: 320 })
  if (event === 'blur') win.dispatchEvent(new Event('blur'))
  else if (event === 'Escape') viewport.send('keydown', { key: event })
  else viewport.send(event)
  assert.deepEqual(camera, old)
  assert.equal(viewport.captured.size, 0)
}
const kept = { ...camera }
viewport.observer.resize()
assert.deepEqual(camera, kept)
viewport.send('pointerdown')
viewport.send('pointermove', { clientX: 201 })
viewport.send('pointerup')
assert.deepEqual(calls.pop(), ['end', false])
samePoint(calls.pop()[1], mapPoint(camera, at))
viewport.send('pointerdown')
viewport.send('pointermove', { clientX: 225 })
viewport.send('pointerup')
assert.deepEqual(calls.pop(), ['end', true])
const moved = calls.pop()[1], start = calls.pop()[1]
near(moved.x - start.x, 25 / camera.zoom)
busy = true
viewport.send('pointerdown')
viewport.send('wheel', {deltaY: -90})
assert.equal(viewport.captured.size, 0)
assert.deepEqual(camera, kept)
busy = false
viewport.send('pointerdown')
control.dispose()
assert.equal(calls.pop()[0], 'cancel')
assert.ok(viewport.observer.disconnected)
assert.equal(viewport.captured.size, 0)
viewport.send('wheel', { deltaY: 80 })
assert.deepEqual(camera, kept)
const again = mount()
assert.deepEqual(camera, kept)
viewport.send('keydown', { key: '0' })
assert.ok(camera.autoFit)
viewport.clientWidth = 500
viewport.observer.resize()
near(camera.zoom, 500 / box.width)
again.reveal({ x: -600, y: -250, width: 200, height: 100 })
samePoint(mapPoint(camera, { x: 250, y: 275 }), { x: -500, y: -200 })
viewport.send('keydown', { key: 'ArrowLeft' })
near(camera.x, 250 + 500 * camera.zoom + 40)
again.dispose()
console.log('PASS map fit, anchor, zoom bounds, pan, pointer capture, cancel, node drag, resize, remount and keys')
