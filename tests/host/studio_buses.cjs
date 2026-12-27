// Render the actual graph module with an in-memory model, without a browser.
const assert = require('node:assert/strict')
const path = require('node:path')
const { buildSync } = require('esbuild')
const code = buildSync({
  stdin: {
    contents: `export {state as s} from './state'
      export {graph, focusNode} from './graph'
      export {installWidgets, resetWidgets} from './widgets'
      export {appearance} from './locale'
      export {busTaps, CARD} from './map-layout'`,
    resolveDir: path.resolve(__dirname, '../../tools/studio/src'), loader: 'ts',
  },
  loader: {'.svg':'text'}, platform:'node', bundle:true, format:'cjs', write:false,
})
const mod = { exports:{} }
const listeners = {}
const doc = { documentElement:{dataset:{}}, addEventListener(k, fn) { listeners[k] = fn } }
new Function('module','exports','window','document',code.outputFiles[0].text)(
  mod, mod.exports, { addEventListener() {} }, doc)
const { s, graph, focusNode, appearance, installWidgets, resetWidgets, busTaps, CARD } = mod.exports
installWidgets()
s.catalog = {profiles:[]}
const app = (name, inputs, outputs) => ({
  name, permissions:[], threads:[{}],
  ports: [...inputs, ...outputs].map(key => ({ name:key, direction:inputs.includes(key) ? 'Input' : 'Output',
    data_type:'Sample', message_bytes:80, schema_version:3, accepts:['Queue','State'] })),
})
const link = (from, to) => ({ from, to, channel:'Queue', capacity:2 })
const system = {
  mode: 'Protected',
  apps: [app('source', [], ['data']), app('sink',['one','two','three'],[]),
         app('log',['copy'],[]), app('display',['raw'],[])],
  topics: [{name:'a',source:'source.data'}, {name:'b',source:'source.data'}],
  connections: [link('source.data','display.raw'),link('@a','sink.one'),link('@a','log.copy'),
                link('@b','sink.two'),link('@b','sink.three')],
}
s.model = {system,hardware:{}}
const original = structuredClone(system)
function render(edit) {
  s.page = edit ? 'connections' : 'structure'
  resetWidgets()
  return graph(edit ? '' : 'details', edit ? '' : 'controls')
}
const count = (html, re) => [...html.matchAll(re)].length
const click = id => listeners.click({target:{closest:()=>({dataset:{act:id},matches:()=>false})}})
async function check() {
  for (const language of ['zh-CN', 'en']) {
    appearance.language = language
    const view = render(false)
    const layout = structuredClone(s.positions)
    const edit = render(true)
    assert.deepEqual(s.positions, layout)
    for (const html of [view,edit]) {
      assert.equal(count(html,/class="node map-node/g),4)
      assert.equal(count(html,/class="node topic-node bus-rail/g),2)
      assert.equal(count(html,/data-publisher=/g),2)
      assert.equal(count(html,/data-bus="@a"/g),3)
      assert.equal(count(html,/data-bus="@b"/g),3)
      assert.equal(count(html,/data-link=/g),5)
      assert(!html.includes('NaN'))
      assert(!html.includes('data-node="@a" style="--accent:undefined'))
    }
    assert(!view.includes('data-end='))
    assert.match(edit,/data-end="@a" title="[^"]+80 B · v3/)
    const apps = system.apps.map(a=>({ key:a.name, height:96 + 30*a.ports.length }))
    const taps = busTaps(apps,system.topics,system.connections,layout)
    assert.equal(taps.size,6)
    assert(!taps.has(0)) // direct edge
    assert.equal(new Set([...taps.values()].map(t=>t.x)).size,6)
    for(const tap of taps.values()) {
      const node = layout.get(tap.port.split('.')[0])
      const bar = layout.get(tap.bus)
      assert(tap.x > node.x && tap.x < node.x + CARD && tap.y < bar.y)
      assert(apps.every(app=>layout.get(app.key).y + app.height < bar.y))
    }
    assert(layout.get('@a').y < layout.get('@b').y)
  }
  assert(!s.dirty)
  assert.deepEqual(system,original)
  focusNode('@b',false)
  const title = render(true)
  assert(title.indexOf('value="b"') < title.indexOf('value="a"'))
  const remove = title.match(/data-act="(\d+)"[^>]*title="Remove bus"/)
  assert(remove)
  let asked = ''
  s.confirm = async (_, detail) => { asked = detail; return false }
  await click(remove[1])
  assert(asked.includes('sink.two') && asked.includes('sink.three'))
  assert.deepEqual(system,original)
  assert(!s.dirty)
  s.confirm = async () => true
  await click(remove[1])
  assert(s.dirty)
  assert.deepEqual(system.connections,original.connections.slice(0,3))
  assert.deepEqual(system.topics,[original.topics[0]])
  system.connections = [original.connections[0]]
  assert.equal(count(render(false),/data-bus="@a"/g),1) // no subscribers
  system.topics = []
  assert.equal(count(render(false),/bus-rail/g),0)
  console.log('PASS bilingual rails, endpoint metadata, shared publishers, independent subscriptions, cancel and removal')
}
check().catch(err=>{console.error(err);process.exitCode=1})
