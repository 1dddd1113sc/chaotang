import test from 'node:test'
import assert from 'node:assert/strict'
import { setImmediate as nextTurn } from 'node:timers/promises'
import { createPinia, setActivePinia } from 'pinia'
import { COURT_DRAFT_PREFIX, useChatStore } from '../src/stores.js'
import { actOnMemorial, memorialBody, stageSettle } from '../src/api.js'

const originalFetch = globalThis.fetch
const encoder = new TextEncoder()
const storage = new Map()
globalThis.sessionStorage = { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value),
  get length() { return storage.size }, key: index => [...storage.keys()][index], removeItem: key => storage.delete(key) }
const receipt = { ticket: 'ticket-a', role: 'role:7', slot: 'fixture-a' }
function store(role = 'role:7', slot = 'fixture-a') {
  setActivePinia(createPinia())
  const chat = useChatStore()
  chat.resetForRole(role, slot)
  return chat
}
function stream(...events) {
  return new Response(new ReadableStream({ start(controller) {
    controller.enqueue(encoder.encode(events.map(event => 'data:' + JSON.stringify(event) + '\n\n').join('')))
    controller.close()
  } }), { headers: { 'Content-Type': 'text/event-stream' } })
}
const json = value => new Response(JSON.stringify(value), { headers: { 'Content-Type': 'application/json' } })
const success = (audience = receipt) => stream({ type: 'delta', text: '臣拟查明，候陛下裁示。' }, { type: 'done', meta: { audience } })
async function complete(chat, audience = receipt) {
  globalThis.fetch = async () => success(audience)
  assert.equal((await chat.speak('查明此事')).ok, true)
}
test.beforeEach(() => storage.clear())
test('复用旧档开局会清空该档五席的草稿，保留其他档位', () => {
  const chat = store()
  const key = (slot, id) => COURT_DRAFT_PREFIX + JSON.stringify([slot,'chancellor',id])
  for (const slot of ['fixture-a','fixture-ab']) for (const id of [7,12]) storage.set(key(slot,id),'原朝口谕')
  chat.clearDraftsForSlot('fixture-a')
  for (const id of [7,12]) {
    assert.equal(storage.has(key('fixture-a',id)),false)
    assert.equal(storage.get(key('fixture-ab',id)),'原朝口谕')
  }
})
test.after(() => { globalThis.fetch = originalFetch })

test('职务或姓名入口按真人分开储存草稿、重试和回执', async () => {
  for (const role of ['chancellor','name:李']) {
    const chat = store(role)
    chat.resetForRole(role, receipt.slot, 7)
    await complete(chat)
    const first = chat.audienceId
    chat.setDraft('问原任')
    chat.setTask('前任事由')
    chat.resetForRole(role, receipt.slot, 12)
    assert.notEqual(chat.audienceId,first)
    assert.equal(chat.audience,null)
    assert.equal(chat.lastPrompt,'')
    assert.equal(chat.draft,'')
    assert.equal(chat.task,'')
    globalThis.fetch = async (_url,req) => {
      assert.equal(JSON.parse(req.body).expected_person_id,12)
      return success(receipt)
    }
    assert.equal((await chat.speak('问新任')).ok,true)
    assert.equal(chat.audience,null)
    const reloaded = store(role)
    reloaded.resetForRole(role, receipt.slot, 7)
    assert.equal(reloaded.audienceId,first)
    assert.deepEqual(reloaded.audience,receipt)
    assert.equal(reloaded.draft,'问原任')
  }
})

test('场景事由随失败重试保留，有效答复后清除，不带到下一轮', async () => {
  const chat = store()
  chat.setTask('求见核对粮饷')
  const tasks = []
  globalThis.fetch = async (_path, options) => {
    tasks.push(JSON.parse(options.body).task)
    return tasks.length === 1 ? stream({type:'error',error:'暂时中断'}) : success()
  }
  assert.equal((await chat.speak('奏来')).ok, false)
  assert.equal(chat.task,'求见核对粮饷')
  assert.equal((await chat.retry()).ok, true)
  assert.equal(chat.task,'')
  await chat.speak('再问一事')
  assert.deepEqual(tasks,['求见核对粮饷','求见核对粮饷',undefined])
})

test('chat carries the viewed save and stable audience id across successful turns', async () => {
  const chat = store()
  const audienceId = chat.audienceId
  const bodies = []
  globalThis.fetch = async (_path, options) => { bodies.push(JSON.parse(options.body)); return success() }
  await chat.speak('核明钱粮')
  await chat.speak('再核军需')
  assert.equal(bodies.length, 2)
  assert.deepEqual(bodies.map(body => [body.slot, body.role, body.audience_id, body.session_id]), [
    ['fixture-a', 'role:7', audienceId, 'web-role:7'], ['fixture-a', 'role:7', audienceId, 'web-role:7'],
  ])
  assert.deepEqual(chat.audience, receipt)
  assert.equal(chat.audienceId, audienceId)
})

test('narration, empty completion, rewritten reply and mismatched slot never accept a receipt', async () => {
  for (const events of [
    [{ type: 'done', meta: { audience: receipt } }],
    [{ type: 'delta', text: '   ' }, { type: 'done', meta: { audience: receipt } }],
    [{ type: 'guard', note: '已修正' }, { type: 'delta', text: '回奏' }, { type: 'done', meta: { audience: receipt } }],
    [{ type: 'delta', text: '回奏' }, { type: 'done', meta: { guard_rewritten: true, audience: receipt } }],
    [{ type: 'delta', text: '回奏' }, { type: 'done', meta: { audience: { ...receipt, slot: 'other' } } }],
  ]) {
    const chat = store()
    chat.lines.push('（旁白）候在殿外')
    globalThis.fetch = async () => stream(...events)
    await chat.speak('上前回话')
    assert.equal(chat.audience, null)
  }
})

test('error and incomplete stream create no receipt; a prior successful receipt survives retry failures', async () => {
  const chat = store()
  globalThis.fetch = async () => stream({ type: 'delta', text: '半段' }, { type: 'error', error: '断线' })
  assert.equal((await chat.speak('口谕')).ok, false)
  assert.equal(chat.audience, null)
  await complete(chat)
  const id = chat.audienceId
  globalThis.fetch = async () => stream({ type: 'delta', text: '半段' }, { type: 'done', meta: { ok: false, error: '服务繁忙', audience: receipt } })
  assert.equal((await chat.speak('下一条')).ok, false)
  assert.equal(chat.status, 'error')
  assert.deepEqual(chat.audience, receipt)
  assert.equal(chat.audienceId, id)
})

test('stopping a turn accepts no new receipt and preserves the previous successful one', async () => {
  const chat = store()
  await complete(chat)
  let cancelled = 0
  globalThis.fetch = async () => new Response(new ReadableStream({
    start(controller) { controller.enqueue(encoder.encode('data:{"type":"delta","text":"尚未奏毕"}\n\n')) },
    cancel() { cancelled++ },
  }))
  const pending = chat.speak('再议')
  await nextTurn()
  chat.cancel()
  assert.equal((await pending).ok, false)
  assert.equal(cancelled, 1)
  assert.deepEqual(chat.audience, receipt)
  assert.equal(chat.status, 'stopped')
})

test('server refusal cannot replace a previously accepted receipt', async () => {
  const chat = store()
  await complete(chat)
  globalThis.fetch = async () => stream({ type: 'refused', text: '未能回奏' }, { type: 'done', meta: { audience: { ...receipt, ticket: 'new' } } })
  assert.equal((await chat.speak('再议')).ok, false)
  assert.deepEqual(chat.audience, receipt)
})

test('settlement failure retains the exact ticket and success clears it and starts a fresh audience', async () => {
  const chat = store()
  await complete(chat)
  const id = chat.audienceId
  const requests = []
  globalThis.fetch = async (path, options) => {
    requests.push([path, JSON.parse(options.body)])
    return json(requests.length === 1 ? { ok: false, reason: '底档正忙' } : { ok: true, slot: receipt.slot, rev: 2, result: { settled: true } })
  }
  assert.equal((await chat.settleAudience()).ok, false)
  assert.deepEqual(chat.audience, receipt)
  assert.match(chat.settlementError, /底档正忙/)
  assert.equal(chat.audienceId, id)
  assert.equal((await chat.settleAudience()).ok, true)
  assert.deepEqual(requests, [['/api/stage/settle', receipt], ['/api/stage/settle', receipt]])
  assert.equal(chat.audience, null)
  assert.notEqual(chat.audienceId, id)
  assert.equal(chat.settlementError, '')
  assert.equal(chat.settlementBusy, false)
  assert.equal((await chat.settleAudience()).skipped, true)
  assert.equal(requests.length, 2)
})

test('a response without committed settlement keeps its receipt', async () => {
  const chat = store()
  await complete(chat)
  const id = chat.audienceId
  globalThis.fetch = async () => { throw new Error('网络中断') }
  assert.equal((await chat.settleAudience()).ok, false)
  assert.deepEqual(chat.audience, receipt)
  assert.equal(chat.audienceId, id)
  globalThis.fetch = async () => json({ ok: true, result: { settled: false, reason: '人物不在场' } })
  assert.equal((await chat.settleAudience()).ok, false)
  assert.deepEqual(chat.audience, receipt)
  assert.match(chat.settlementError, /人物不在场/)
})

test('explicit expiry closes a departed audience, persists a new id and preserves the reason', async () => {
  const chat = store()
  await complete(chat)
  const id = chat.audienceId
  const expired = { ok: false, settled: false, expired: true, reason: '召对人物身份已变，本场结束，未额外耗时。' }
  globalThis.fetch = async () => json(expired)
  assert.deepEqual(await chat.settleAudience(), expired)
  assert.equal(chat.audience, null)
  assert.notEqual(chat.audienceId, id)
  assert.equal(chat.settlementBusy, false)
  assert.equal(chat.settlementError, '')
  assert.equal((await chat.settleAudience()).skipped, true)
  const restored = store()
  assert.equal(restored.audience, null)
  assert.equal(restored.audienceId, chat.audienceId)
  await complete(restored, { ...receipt, ticket: 'next-scene' })
  assert.equal(restored.audience.ticket, 'next-scene')
})

test('simultaneous settlement clicks share one request', async () => {
  const chat = store()
  await complete(chat)
  let requests = 0
  let finish
  globalThis.fetch = async () => { requests++; return new Promise(resolve => { finish = resolve }) }
  const a = chat.settleAudience()
  const b = chat.settleAudience()
  assert.equal(chat.settlementBusy, true)
  assert.equal(requests, 1)
  finish(json({ ok: true, result: { settled: true } }))
  assert.equal((await a).ok, true)
  assert.equal((await b).ok, true)
  assert.equal(requests, 1)
})

test('slot switches never send old tickets to a new save and restoring the old save recovers its audience', async () => {
  const chat = store()
  await complete(chat)
  const id = chat.audienceId
  globalThis.fetch = async () => { throw new Error('unexpected network write') }
  assert.equal((await chat.settleAudience('fixture-b')).slotMismatch, true)
  assert.deepEqual(chat.audience, receipt)
  chat.setSlot('fixture-b')
  assert.equal(chat.audience, null)
  assert.notEqual(chat.audienceId, id)
  chat.setSlot('fixture-a')
  assert.deepEqual(chat.audience, receipt)
  assert.equal(chat.audienceId, id)
  const restored = store()
  assert.deepEqual(restored.audience, receipt)
  assert.equal(restored.audienceId, id)
})

test('role changes isolate pending receipts and allow a new audience only after settlement', async () => {
  const chat = store()
  await complete(chat)
  const id = chat.audienceId
  assert.equal(chat.startAudience(), false)
  chat.resetForRole('role:8')
  assert.equal(chat.audience, null)
  chat.resetForRole('role:7')
  assert.deepEqual(chat.audience, receipt)
  assert.equal(chat.audienceId, id)
})

test('late settlement success clears its original saved receipt without touching the new scene', async () => {
  const chat = store()
  await complete(chat)
  let finish
  globalThis.fetch = async () => new Promise(resolve => { finish = resolve })
  const pending = chat.settleAudience()
  chat.setSlot('fixture-b')
  const nextReceipt = { ticket: 'ticket-b', role: 'role:7', slot: 'fixture-b' }
  await complete(chat, nextReceipt)
  const nextId = chat.audienceId
  finish(json({ ok: true, slot: 'fixture-a', result: { settled: true } }))
  assert.equal((await pending).ok, true)
  assert.deepEqual(chat.audience, nextReceipt)
  assert.equal(chat.audienceId, nextId)
  assert.equal(chat.settlementBusy, false)
  chat.setSlot('fixture-a')
  assert.equal(chat.audience, null)
})

test('reusing a save slot clears its drafts and audience records while preserving another save', async () => {
  const chat = store()
  await complete(chat)
  const oldId = chat.audienceId
  chat.setDraft('旧档口谕')
  chat.resetForRole('role:8')
  await complete(chat, { ...receipt, role: 'role:8', ticket: 'role-eight' })
  chat.setSlot('fixture-b')
  const otherReceipt = { ...receipt, role: 'role:8', slot: 'fixture-b', ticket: 'other-save' }
  await complete(chat, otherReceipt)
  chat.setSlot('fixture-a')
  chat.clearDraftsForSlot('fixture-a')
  assert.equal(chat.audience, null)
  chat.resetForRole('role:7')
  assert.equal(chat.audience, null)
  assert.equal(chat.draft, '')
  assert.notEqual(chat.audienceId, oldId)
  chat.resetForRole('role:8')
  assert.equal(chat.audience, null)
  chat.setSlot('fixture-b')
  assert.deepEqual(chat.audience, otherReceipt)
})

test('settlement transport requires a receipt and posts only its slot, role and ticket', async () => {
  let calls = 0
  globalThis.fetch = async (path, options) => {
    calls++
    assert.equal(path, '/api/stage/settle')
    assert.deepEqual(JSON.parse(options.body), receipt)
    return json({ ok: true, result: { settled: true } })
  }
  assert.equal((await stageSettle('role:7')).ok, false)
  assert.equal(calls, 0)
  assert.equal((await stageSettle({ ...receipt, clientStat: 999 })).ok, true)
  assert.equal(calls, 1)
})

test('approve and reject preserve complete clicked intent and its save binding', async () => {
  const intent = { action: 'appoint', agent: 'role:7', target_role: 9, office_id: 5,
    level: 2, count: 3, op: '任命', rationale: '拟荐此人', _approval_id: 'approval-a',
    _save_slot: 'fixture-a', _proposer_role: 'role:7', _proposer_name: '李相' }
  const card = { action: 'appoint', intent, approval_id: 'approval-a' }
  const expected = { note: '准奏', expect_rev: 4, slot: 'fixture-a', intents: [{ ...intent }] }
  assert.deepEqual(memorialBody(card, { note: '准奏', rev: 4 }), expected)
  const requests = []
  globalThis.fetch = async (path, options) => { requests.push([path, JSON.parse(options.body)]); return json({ ok: true }) }
  await actOnMemorial('approve', card, { note: '准奏', rev: 4 })
  await actOnMemorial('reject', card, { note: '准奏', rev: 4 })
  assert.deepEqual(requests, [['/api/actions/approve', expected], ['/api/actions/reject', expected]])
  assert.equal(card.intent, intent)
  assert.deepEqual(memorialBody({ ...card, slot: 'displayed-slot' }).slot, 'displayed-slot')
})
