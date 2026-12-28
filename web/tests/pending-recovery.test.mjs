// 运行真实 Vue 组件的 setup 和侦听器。所有请求均在内存中处理，不接触游戏服务。
import test from 'node:test'
import assert from 'node:assert/strict'
import { setImmediate as flush } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { createPinia } from 'pinia'
import { createRenderer, proxyRefs, reactive, ref, ssrContextKey } from 'vue'
import { matchedRouteKey, routeLocationKey, routerKey } from 'vue-router'

const vite = await createServer({
  root: fileURLToPath(new URL('..', import.meta.url)), configFile: false, plugins: [vue()],
  optimizeDeps: { noDiscovery: true }, server: { middlewareMode: true, hmr: false, watch: null }, appType: 'custom',
})
test.after(() => vite.close())
const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
const originalFetch = globalThis.fetch
const first = { action: 'appoint', office: 3, target_role: 19, _approval_id: 'original', _save_slot: 'fixture' }
const second = { ...first, _approval_id: 'later' }
async function fixture(t, queue) {
  const pinia = createPinia()
  const data = { queue, rev: 5, slot: 'fixture', writes: [], previews: [], routes: [] }
  data.route = reactive({ path: '/court', query: {}, hash: '' })
  t.after(() => { globalThis.fetch = originalFetch })
  globalThis.fetch = async (url, options) => {
    const { rev, slot, queue } = data
    const json = value => Response.json(value)
    if (options?.method === 'POST') data.writes.push([url, JSON.parse(options.body)])
    switch (url) {
      case '/api/save/slots': return json({ active: slot, slots: [{ slot, rev }] })
      case '/api/actions/pending': return json({ pending: queue.length ? { slot, intents: [queue[0]] } : null, queue: Math.max(0, queue.length-1) })
      case '/api/state/summary': return json({ summary: {} })
      case '/api/state/time': return json({ ok: true, 临朝中: true })
      case '/api/turn/preview':
        data.previews.push(rev)
        return json({ ok: true, slot, rev, audiences: [] })
      case '/api/actions/approve':
      case '/api/actions/reject':
        queue.shift()
        if (url.endsWith('approve')) data.rev++
        return json({ ok: true, rev: data.rev })
      case '/api/turn/advance': return json({ ok: true })
      default:
        assert.notEqual(options?.method, 'POST')
        return json({ ok: true })
    }
  }
  data.mount = async (name, props = {}, emit = () => {}) => {
    const path = name === 'CourtView' ? 'views' : 'components'
    const component = (await vite.ssrLoadModule('/src/' + path + '/' + name + '.vue')).default
    let ui
    const app = renderer.createApp({ setup() {
      ui = proxyRefs(component.setup(props, { emit, expose() {} }))
      return () => null
    } }).use(pinia)
    app.provide(ssrContextKey, {}).provide(routerKey, {
      beforeEach: () => () => {}, push: path => data.routes.push(path),
      replace: target => Object.assign(data.route, target),
    }).provide(routeLocationKey, data.route).provide(matchedRouteKey, ref({ leaveGuards: new Set() }))
    app.mount({})
    t.after(() => app.unmount())
    await flush()
    return ui
  }
  data.review = async (origin, parent) => {
    const key = origin === 'turn' ? 'reviewing' : 'pendingOpen'
    return data.mount('PendingDialog', { origin, get modelValue() { return parent[key] } }, event => {
      if (event === 'update:modelValue') parent[key] = false
      if (event === 'resume' && origin === 'retire') parent.retire()
    })
  }
  data.verdict = async (panel, op) => {
    const card = panel.batch.cards[0]
    const memorial = await data.mount('Memorial', { card, rev: panel.batch.rev }, (event, value) => {
      if (event === 'busy') panel.saving = value
      if (event === 'settled') panel.settled(card, value)
    })
    await memorial.act(op)
    await flush()
  }
  return data
}

test('退朝被拦后留中重开原折，逐份办清，继续退朝仍须拟办朱批', async t => {
  const f = await fixture(t, [first, second])
  const court = await f.mount('CourtView')
  await court.retire()
  assert.equal(court.pendingOrigin, 'retire')
  assert.equal(court.retireOpen, false)
  const panel = await f.review('retire', court)
  assert.equal(panel.batch.queue, 1)
  panel.close()
  await flush()
  await court.retire()
  await flush()
  assert.deepEqual(panel.batch.cards[0].intent, first)
  assert.deepEqual(f.writes, [])
  await f.verdict(panel, 'reject')
  assert.equal(panel.cleared, false)
  assert.deepEqual(panel.batch.cards[0].intent, second)
  await f.verdict(panel, 'approve')
  assert.equal(panel.cleared, true)
  panel.resume()
  await flush()
  assert.equal(court.retireOpen, true)
  assert.deepEqual(f.writes.map(([path, body]) => [path, body.intents[0]]),
    [['/api/actions/reject', first], ['/api/actions/approve', second]])
  assert.deepEqual(f.routes, [])
})

test('月度结算遇新折后原页重读预览，只按办清后的版本确认一次', async t => {
  const f = await fixture(t, [])
  const props = reactive({ modelValue: false })
  const turn = await f.mount('TurnDialog', props)
  props.modelValue = true
  await flush()
  f.queue.push(first)
  await turn.advance()
  assert.equal(turn.game.pending, 1)
  turn.reviewing = true
  const panel = await f.review('turn', turn)
  assert.equal(turn.result, null)
  panel.close()
  await flush()
  assert.equal(turn.game.pending, 1)
  assert.deepEqual(f.writes, [])
  turn.reviewing = true
  await flush()
  await f.verdict(panel, 'approve')
  panel.resume()
  await flush()
  assert.deepEqual(f.previews, [5, 5, 6])
  assert.equal(f.writes.length, 1)
  await Promise.all([turn.advance(), turn.advance()])
  assert.deepEqual(f.writes.slice(1), [['/api/turn/advance', { expect_slot: 'fixture', expect_rev: 6 }]])
  assert.deepEqual(f.routes, [])
})

test('后台刷新不替换在读的原折，切档后拒绝沿用旧档票据', async t => {
  const f = await fixture(t, [first])
  const panel = await f.mount('PendingDialog', { modelValue: true })
  f.queue[0] = second
  f.rev++
  await panel.game.refresh()
  assert.deepEqual(panel.batch.cards[0].intent, first)
  assert.equal(panel.batch.rev, 5)
  f.slot = 'other'
  await panel.load()
  assert.match(panel.error, /存档已切换/)
  assert.equal(panel.cleared, false)
  assert.equal(panel.batch, null)
  assert.deepEqual(f.writes, [])
})

test('奏报入口用完移除标记，留中后再次进入仍能打开，保留无关参数', async t => {
  const f = await fixture(t, [first])
  f.route.query = { panel: 'pending', source: 'desk' }
  const court = await f.mount('CourtView')
  assert.equal(court.pendingOpen, true)
  assert.deepEqual(f.route.query, { source: 'desk' })
  court.pendingOpen = false
  await flush()
  f.route.query = { panel: 'pending' }
  await flush()
  assert.equal(court.pendingOpen, true)
  assert.deepEqual(f.route.query, {})
  assert.deepEqual(f.writes, [])
})

test('键盘准驳后焦点留在批阅区，办清后转到返回入口', async t => {
  const f = await fixture(t, [first, second])
  const panel = await f.mount('PendingDialog', { modelValue: true, origin: 'turn' })
  const focus = []
  panel.reviewBody = { focus: () => focus.push('review') }
  await f.verdict(panel, 'reject')
  assert.equal(focus.at(-1), 'review')
  panel.resumeButton = { focus: () => focus.push('resume') }
  await f.verdict(panel, 'approve')
  assert.equal(panel.cleared, true)
  assert.equal(focus.at(-1), 'resume')
})

test('月度批阅期间切档，关闭御案不会自动转到新档结算，重开才读取新档', async t => {
  const f = await fixture(t, [first])
  const props = reactive({ modelValue: false })
  const turn = await f.mount('TurnDialog', props)
  props.modelValue = true
  await flush()
  turn.reviewing = true
  const panel = await f.review('turn', turn)
  turn.settlementNote = '前档的召对提示'
  turn.pendingAudiences = [{ ticket: 'old' }]
  f.slot = 'other'
  f.rev++
  f.queue = []
  await turn.game.refresh()
  assert.equal(panel.switched, true)
  panel.close()
  await flush()
  assert.equal(turn.switched, true)
  assert.equal(turn.result, null)
  assert.equal(turn.settlementNote, '')
  assert.deepEqual(turn.pendingAudiences, [])
  await turn.preview()
  await turn.advance()
  assert.deepEqual(f.previews, [5])
  assert.deepEqual(f.writes, [])
  props.modelValue = false
  await flush()
  props.modelValue = true
  await flush()
  assert.equal(turn.result.slot, 'other')
  assert.deepEqual(f.previews, [5, 6])
})

test('原档朱批回执晚于切档，解除忙碌后仍须关闭，切回原档也不能沿用', async t => {
  const f = await fixture(t, [first])
  const parent = reactive({ reviewing: true })
  const panel = await f.review('turn', parent)
  const card = panel.batch.cards[0]
  panel.saving = true
  f.slot = 'other'
  await panel.game.refresh()
  panel.close()
  assert.equal(parent.reviewing, true)
  panel.settled(card, { op: 'approve' })
  panel.saving = false
  await flush()
  assert.equal(panel.game.reviewedId, '')
  assert.equal(panel.notice, '')
  f.slot = 'fixture'
  await panel.game.refresh()
  assert.equal(panel.switched, true)
  assert.equal(panel.cleared, false)
  panel.close()
  assert.equal(parent.reviewing, false)
  assert.deepEqual(f.writes, [])
})
