import test from 'node:test'
import assert from 'node:assert/strict'
import { setImmediate as nextTurn } from 'node:timers/promises'
import { createPinia, setActivePinia } from 'pinia'
import { chatStream, chatModeLabel, subscribeEvents, postJSON, getJSON } from '../src/api.js'
import { useChatStore } from '../src/stores.js'

const encoder = new TextEncoder()
const originalFetch = globalThis.fetch
const storage = new Map()
globalThis.sessionStorage = { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value) }
function store(role = 'role:1') {
  setActivePinia(createPinia())
  const chat = useChatStore()
  chat.resetForRole(role)
  return chat
}
function stream(text, bytewise = false) {
  const bytes = encoder.encode(text)
  return new Response(new ReadableStream({ start(controller) {
    if (bytewise) for (const byte of bytes) controller.enqueue(new Uint8Array([byte]))
    else controller.enqueue(bytes)
    controller.close()
  } }), { headers: { 'Content-Type': 'text/event-stream' } })
}
function controlled() {
  let controller
  let cancelled = 0
  const response = new Response(new ReadableStream({
    start(value) { controller = value },
    cancel() { cancelled++ },
  }))
  return { response, push(text) { controller.enqueue(encoder.encode(text)) }, get cancelled() { return cancelled } }
}
async function frames(response, signal) {
  globalThis.fetch = async (_url, options) => { assert.equal(options.signal, signal); return response }
  const result = []
  for await (const event of chatStream({ text: '查证' }, signal)) result.push(event)
  return result
}
test.after(() => { globalThis.fetch = originalFetch })

test('SSE accepts byte-split UTF-8/CRLF, multiline data, comments, no-space fields and final frame', async () => {
  const result = await frames(stream(': heartbeat\r\nevent: delta\r\ndata: {"text":\r\ndata: "臣已查证"}\r\n\r\ndata:{"type":"tool","label":"国库"}\n\ndata: {"type":"done"}', true))
  assert.deepEqual(result, [{ type: 'delta', text: '臣已查证' }, { type: 'tool', label: '国库' }, { type: 'done' }])
})
test('SSE supports bare CR and [DONE]', async () => {
  assert.deepEqual(await frames(stream('data:{"type":"delta","text":"甲"}\r\rdata:[DONE]\r', true)), [{ type: 'delta', text: '甲' }, { type: 'done' }])
})
test('malformed SSE frame is visible and unlocks reader', async () => {
  const response = stream('data:{broken}\n\n')
  await assert.rejects(() => frames(response), /流式响应格式异常/)
  assert.equal(response.body.locked, false)
})
test('named error event preserves service error message', async () => {
  assert.deepEqual(await frames(stream('event:error\ndata:Service temporarily unavailable')), [{ type: 'error', error: 'Service temporarily unavailable' }])
})
test('HTTP failures retain action conflict/j.ok contract', async () => {
  globalThis.fetch = async () => new Response(JSON.stringify({ ok: true, conflict: true, reason: '底档过期' }), { status: 409 })
  assert.deepEqual(await postJSON('/api/actions/approve', { expect_rev: 4 }), { ok: false, conflict: true, reason: '底档过期', error: '底档过期', status: 409 })
  globalThis.fetch = async () => new Response(JSON.stringify({ error: '服务忙碌' }), { status: 503 })
  await assert.rejects(async () => { for await (const event of chatStream({ text: '甲' })) void event }, /服务忙碌/)
})
test('ordinary GET defaults to a deadline, propagates external abort and reports timeout', async () => {
  const abort = new AbortController()
  let requestSignal
  globalThis.fetch = async (_url, { signal }) => {
    requestSignal = signal
    return new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(signal.reason), { once: true }))
  }
  const pending = getJSON('/api/roles/role:1', { signal: abort.signal })
  abort.abort()
  await assert.rejects(pending, { name: 'AbortError' })
  assert.equal(requestSignal.aborted, true)
  const keepAlive = setTimeout(() => {}, 100)
  try { await assert.rejects(getJSON('/api/health', { timeoutMs: 5 }), { name: 'TimeoutError', message: '读取超时，请重试。' }) }
  finally { clearTimeout(keepAlive) }
})
test('breaking for-await and AbortSignal both cancel and unlock the stream', async () => {
  const first = controlled()
  globalThis.fetch = async () => first.response
  first.push('data:{"type":"delta","text":"甲"}\n\n')
  for await (const event of chatStream({})) { assert.equal(event.text, '甲'); break }
  assert.equal(first.cancelled, 1)
  assert.equal(first.response.body.locked, false)
  const second = controlled()
  const abort = new AbortController()
  globalThis.fetch = async () => second.response
  const run = (async () => { for await (const event of chatStream({}, { signal: abort.signal })) void event })()
  await nextTurn()
  abort.abort()
  await assert.rejects(run, { name: 'AbortError' })
  assert.equal(second.cancelled, 1)
  assert.equal(second.response.body.locked, false)
})
test('stopping a known turn cancels it once on a separate authenticated request, retry uses final mode', async t => {
  const previousWindow = globalThis.window
  t.after(() => { globalThis.window = previousWindow })
  const base = 'http://127.0.0.1:48123'
  globalThis.window = { __YZG2__: { base, token: 'test' } }
  const chat = store('role:retry')
  const pending = controlled()
  const calls = []
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options })
    if (url.endsWith('/cancel')) return new Response('{}')
    if (calls.length === 1) return pending.response
    return stream('data:{"type":"start","request_id":"second","mode":"gateway"}\n\ndata:{"type":"delta","text":"先前草稿"}\n\ndata:{"type":"reset"}\n\ndata:{"type":"delta","text":"据玉牒核实"}\n\ndata:{"type":"done","meta":{"mode":"rule"}}\n\n')
  }
  const run = chat.speak('再查皇嗣')
  pending.push('data:{"type":"start","request_id":"first","mode":"gateway"}\n\n')
  await nextTurn()
  chat.cancel()
  await run
  assert.equal(chat.status, 'stopped')
  assert.equal(chat.draft, '再查皇嗣')
  assert.equal(calls[0].options.signal.aborted, true)
  assert.equal(calls[1].url, base + '/api/chat/cancel')
  assert.equal(calls[1].options.headers['X-YZG2-Token'], 'test')
  assert.equal(calls[1].options.keepalive, true)
  assert.equal(calls[1].options.signal, undefined)
  assert.deepEqual(JSON.parse(calls[1].options.body), { request_id: 'first' })
  await chat.retry()
  assert.equal(chat.status, 'done')
  assert.deepEqual(chat.lines, ['据玉牒核实'])
  assert.equal(chatModeLabel(chat.mode), '离线奏对')
  assert.equal(chatModeLabel('gateway'), '在线奏对')
  assert.equal(chatModeLabel('direct'), '在线奏对')
  assert.equal(chatModeLabel('mock'), '模拟奏对')
  assert.equal(chatModeLabel(''), '')
  assert.equal(calls.length, 3)
})
test('store progresses preparing/checking/replying/approval and ends on done before socket closes', async () => {
  const chat = store()
  const response = controlled()
  globalThis.fetch = async () => response.response
  chat.setDraft('查国库')
  const run = chat.speak(chat.draft)
  assert.equal(chat.phase, 'preparing')
  response.push('data:{"type":"tool","label":"读取国库"}\n\n')
  await nextTurn(); assert.equal(chat.phase, 'checking')
  response.push('data:{"type":"start","name":"李相"}\n\ndata:{"type":"delta","text":"臣已查明。"}\n\n')
  await nextTurn(); assert.equal(chat.phase, 'replying')
  response.push('data:{"type":"actions","staged":[{"action":"fund"}]}\n\n')
  await nextTurn(); assert.equal(chat.phase, 'approval')
  response.push('data:{"type":"done","meta":{"mode":"rule"}}\n\n')
  assert.equal((await run).ok, true)
  assert.equal(chat.status, 'done')
  assert.equal(chat.phase, 'approval')
  assert.equal(chat.draft, '')
  assert.equal(chat.current, '')
  assert.equal(chat.lines.at(-1), '臣已查明。')
  assert.equal(response.cancelled, 1)
})
test('store EOF without done finalizes partial reply and retains retry draft', async () => {
  const chat = store()
  globalThis.fetch = async () => stream('data:{"type":"delta","text":"半段回复"}')
  await chat.speak('旧口谕')
  assert.equal(chat.status, 'error')
  assert.equal(chat.isBusy, false)
  assert.equal(chat.current, '')
  assert.equal(chat.lines.at(-1), '半段回复')
  assert.equal(chat.draft, '旧口谕')
  assert.match(chat.errorText, /提前结束/)
  globalThis.fetch = async () => stream('data:{"type":"delta","text":"重试完成"}\n\ndata:{"type":"done"}')
  await chat.retry()
  assert.equal(chat.status, 'done')
  assert.equal(chat.draft, '')
})
test('store error event preserves output, draft and resets tool state', async () => {
  const chat = store()
  globalThis.fetch = async () => stream('data:{"type":"tool","label":"查证"}\n\ndata:{"type":"delta","text":"已有内容"}\n\ndata:{"type":"error","error":"网关繁忙"}\n\n')
  await chat.speak('口谕')
  assert.equal(chat.status, 'error')
  assert.equal(chat.errorText, '网关繁忙')
  assert.equal(chat.toolNote, '')
  assert.equal(chat.current, '')
  assert.equal(chat.lines.at(-1), '已有内容')
  assert.equal(chat.draft, '口谕')
})
test('cancel and rapid role switch prevent stale writes and keep per-role drafts', async () => {
  const chat = store('role:old')
  const old = controlled()
  let releaseFetch
  globalThis.fetch = () => new Promise(resolve => { releaseFetch = resolve })
  const run = chat.speak('旧人物草稿')
  chat.resetForRole('role:new')
  chat.setDraft('新人物草稿')
  old.push('data:{"type":"delta","text":"迟来的旧回复"}\n\ndata:{"type":"done"}\n\n')
  releaseFetch(old.response)
  await run
  assert.equal(chat.roleRef, 'role:new')
  assert.equal(chat.draft, '新人物草稿')
  assert.deepEqual(chat.lines, [])
  assert.equal(chat.status, 'idle')
  assert.equal(old.cancelled, 1)
  chat.resetForRole('role:old')
  assert.equal(chat.draft, '旧人物草稿')
  const pending = controlled()
  globalThis.fetch = async () => pending.response
  const active = chat.speak(chat.draft)
  await nextTurn()
  chat.cancel()
  await active
  assert.equal(chat.status, 'stopped')
  assert.equal(chat.isBusy, false)
  assert.equal(chat.draft, '旧人物草稿')
  const restored = store('role:new')
  assert.equal(restored.draft, '新人物草稿')
})
test('different action proxy identities still share cancellation ownership', async () => {
  const chat = store('role:proxy')
  const live = controlled()
  globalThis.fetch = async () => live.response
  const speakingProxy = new Proxy(chat, {})
  const cancelProxy = new Proxy(chat, {})
  const run = chat.speak.call(speakingProxy, '开发模式口谕')
  await nextTurn()
  chat.cancel.call(cancelProxy)
  await run
  assert.equal(live.cancelled, 1)
  assert.equal(chat.status, 'stopped')
})
test('drafts are isolated by slot and role, including reused new-game slots', async () => {
  const chat = store('role:1')
  chat.setSlot('a'); chat.setDraft('甲档草稿')
  chat.setSlot('b'); assert.equal(chat.draft, '')
  chat.setDraft('乙档草稿')
  chat.setSlot('a'); assert.equal(chat.draft, '甲档草稿')
  chat.clearDraftsForSlot('a')
  assert.equal(chat.draft, '')
  chat.setSlot('b'); assert.equal(chat.draft, '乙档草稿')
  chat.setSlot('a'); assert.equal(chat.draft, '')
})
test('event bus shares one stream, independently counts identical callbacks, aborts final unsubscribe', async () => {
  let fetches = 0
  let signal
  const live = controlled()
  globalThis.fetch = async (_url, options) => { fetches++; signal = options.signal; return live.response }
  let received = 0
  const callback = () => received++
  const offA = subscribeEvents(callback)
  const offB = subscribeEvents(callback)
  live.push('data:{"type":"alert","text":"奏报"}\n\n')
  await nextTurn()
  assert.equal(fetches, 1)
  assert.equal(received, 2)
  offA(); offA()
  assert.equal(signal.aborted, false)
  offB()
  await nextTurn()
  assert.equal(signal.aborted, true)
  assert.equal(live.cancelled, 1)
})
test('event bus clears reconnect timer on final unsubscribe and resumes for a fresh subscriber', async () => {
  const actualSet = globalThis.setTimeout
  const actualClear = globalThis.clearTimeout
  const timers = new Set()
  globalThis.setTimeout = callback => { const timer = { callback }; timers.add(timer); return timer }
  globalThis.clearTimeout = timer => timers.delete(timer)
  try {
    let fetches = 0
    globalThis.fetch = async () => { fetches++; return stream('data:{"type":"heartbeat"}\n\n') }
    const off = subscribeEvents(() => {})
    await nextTurn()
    assert.equal(fetches, 1)
    assert.equal(timers.size, 1)
    off()
    await nextTurn()
    assert.equal(timers.size, 0)
    const nextOff = subscribeEvents(() => {})
    await nextTurn()
    assert.equal(fetches, 2)
    nextOff()
    await nextTurn()
    assert.equal(timers.size, 0)
  } finally { globalThis.setTimeout = actualSet; globalThis.clearTimeout = actualClear }
})
