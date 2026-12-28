/** api.js —— 后端客户端
 *
 * 两种运行形态（同一份代码）：
 *   ① 浏览器开发模式：相对路径 + vite proxy（window.__YZG2__ 不存在）
 *   ② 桌面壳（Electron）：preload 注入 window.__YZG2__ = {base, token}
 *      → 直连 sidecar 的 loopback 端口，带 X-YZG2-Token
 */
import portraitBindings from './portrait-bindings.json' with { type: 'json' }

function cfg() {
  return (typeof window !== 'undefined' && window.__YZG2__) || null
}
/** API 基址：桌面壳给 http://127.0.0.1:PORT，浏览器模式为空串（走相对路径） */
export function apiBase() {
  const c = cfg()
  return c && c.base ? c.base : ''
}
/** 静态资源 URL（立绘/场景）：桌面壳必须走 sidecar，file:// 下绝对路径会失效 */
export function asset(p) {
  if (!p) return ''
  if (/^https?:/.test(p)) return p
  return apiBase() + p
}
function authHeaders(extra) {
  const c = cfg()
  const h = { ...(extra || {}) }
  if (c && c.token) h['X-YZG2-Token'] = c.token
  return h
}

/** 模组覆盖表（assets/mod/各mod/mod.json 合并）：mods > gen > 原生 > 兜底。
 *  运行时热替换：api 端按目录指纹缓存，放文件夹即生效、删掉即回落，
 *  不用重启、不用改代码。 */
let _modMap = { portraits: {}, scenes: {}, mods: [] }
export async function loadModManifest(force = false) {
  try {
    _modMap = await getJSON('/api/assets/manifest')
  } catch (e) { /* 保持现状 */ }
  return _modMap
}
export const modMap = () => _modMap

/**
 * 立绘候选链（唯一口径，名册与舞台共用）：
 *   ① /assets/mod/.../{id}      模组覆盖（manifest 里命中的）
 *   ② /assets/gen_cut/{id}.webp 与 /assets/gen/{id}.jpg
 *      当前 icon 与 portrait-bindings.json 的已核实来源相同时使用
 *   ③ /assets/role_cut/...png   透明抠图版（与 icon 同路径，扩展名换 .png）
 *   ④ 存档 icon 原生路径（带背景 jpg）
 *   ⑤ ''                         水墨姓氏剪影兜底
 * 详见 docs/archive/art/立绘缺口记录与生图对接口径.md
 *
 * ③ 于 2026-10-19 新增：用 rembg(u2net + alpha matting) 抠掉 260 张原生立绘的
 * 背景，输出到 web/public/assets/role_cut/（目录结构与 role/ 一致）。
 * 透明版可叠在场景背景上、不再有方框底；缺图自动回落原生 jpg。
 * 生成脚本 tools/cut_portraits.py（断点续跑，清单 role_cut/_manifest.json）。
 *
 * ②' 于 2026-10-21 新增：assets/gen/*.jpg 那 414 张 AI 立绘同样是**带深灰影棚
 * 背景的 RGB JPG（无 alpha）**，贴到场景上是一块块灰方砖。已用同一套
 * rembg+matting 输出 /assets/gen_cut/{id}.png，并排在 gen/{id}.jpg **之前**。
 * 缺抠图时自动回落原 jpg，所以分批抠图也不会白屏。
 * （早期 2026-10-16「透明小像 gen/{id}.png」计划因当时无抠图能力而废弃，
 *   现在补的是 gen_cut/，不是当年的同名约定。）
 * 人物编号随存档重新分配。来源未核实或 icon 不符时，使用当前人物原画。
 * tools/build_portrait_bindings.py 从历史生图记录重建绑定表。
 */
function originalPortraitIcon(icon) {
  const path = String(icon || '').replace(/\\/g, '/').replace(/\/+/g, '/').split(/[?#]/, 1)[0]
  const match = path.match(/(?:^|\/)role\/(.+)$/)
  return match ? `/assets/role/${match[1]}` : ''
}

export function portraitCandidates(id, icon) {
  const out = []
  const original = originalPortraitIcon(icon)
  if (id != null && id !== '') {
    const over = _modMap.portraits && _modMap.portraits[String(id)]
    if (over) out.push(asset(over))
    const binding = portraitBindings.portraits[String(id)]
    if (original && binding?.icon === original && binding.visualReview?.status !== 'rejected') {
      out.push(asset(`/assets/gen_cut/${id}.webp`))
      out.push(asset(`/assets/gen/${id}.jpg`))
    }
  }
  if (icon) {
    if (original) {
      const cut = original.replace('/assets/role/', '/assets/role_cut/')
      out.push(asset(cut.replace(/\.(jpe?g|webp)$/i, '.png')))
    }
    out.push(asset(original || icon))
  }
  out.push('')
  return out
}

/* ── UI 皮肤开关 ────────────────────────────────────────────
 * 'css'  默认：纯 CSS 重绘古风贴图（不依赖任何图片）
 * 'orig' 原版：用 mirror 里抽出的原版 UI 贴图（assets/ui/*）
 * 通过 localStorage 记忆；右上角小按钮切换。
 * ─────────────────────────────────────────────────────────── */
let _skin = 'css'
try {
  const saved = typeof localStorage !== 'undefined' && localStorage.getItem('yzg2_ui_skin')
  if (saved === 'orig' || saved === 'css') _skin = saved
} catch (e) { /* 隐私模式忽略 */ }

export function uiSkin() { return _skin }
export function setUiSkin(v) {
  _skin = v === 'orig' ? 'orig' : 'css'
  try { localStorage.setItem('yzg2_ui_skin', _skin) } catch (e) { /* ignore */ }
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.uiSkin = _skin
  }
  return _skin
}
export function toggleUiSkin() { return setUiSkin(_skin === 'orig' ? 'css' : 'orig') }
if (typeof document !== 'undefined') {
  document.documentElement.dataset.uiSkin = _skin
}

/** 已实际存在素材的场景 key。
 *
 * 为什么要有这份名单：Vite dev server 对不存在的 `/assets/scene/xxx.jpg`
 * 会走 SPA fallback，**返回 index.html 且状态码 200**（Content-Type: text/html）。
 * 浏览器把它当图片加载必然失败 → 背景一片空白，但控制台不报 404、看不出原因。
 * 实测踩过：`sceneUrl('jianghu')` 被 RumorView / WulinView 引用，
 * 而 jianghu.jpg 从来不存在，两页背景一直是空的。
 *
 * 新增场景图时**必须同步这里**，否则会静默退到 court。
 * 与 web/public/assets/scene/*.jpg 一一对应（tools/verify_assets.py 可校验）。
 */
const SCENE_KEYS = new Set([
  'arena', 'battlefield', 'city', 'city_gate', 'countryside', 'court', 'chuxiu',
  'changlegong', 'court_overlook', 'drillyard', 'examhall', 'ferry', 'garden',
  'garden_snow', 'hunting', 'lantern', 'library', 'liuchunju', 'pagoda', 'prison', 'fishing',
  'study', 'study_night', 'summerpalace', 'temple', 'throne_room', 'zhaohuizhu',
])

/** 场景 URL（也走模组覆盖）：场景 key 在 manifest 里命中就用模组图 */
export function sceneUrl(key) {
  // 页面切换和异步场景数据可能短暂没有 key，统一回到可用的朝堂背景，
  // 避免把 undefined 拼成一个看似成功但实际不存在的图片 URL。
  if (!key) return asset('/assets/scene/court.jpg')
  const over = _modMap.scenes && _modMap.scenes[key]
  if (over) return asset(over)
  if (key && !SCENE_KEYS.has(key)) {
    // 不要静默：缺图时明说，否则排查"背景怎么是白的"要花很久
    console.warn(`[yzg2] 场景图缺失：${key}.jpg 不在素材名单，已退回 court`)
    return asset('/assets/scene/court.jpg')
  }
  return asset(`/assets/scene/${key}.jpg`)
}

function requestSignal(options) {
  // 同时接受 chatStream(body, { signal }) 与 chatStream(body, signal)。
  return options?.signal || (options?.addEventListener ? options : undefined)
}
function abortError() {
  const error = new Error('请求已停止')
  error.name = 'AbortError'
  return error
}
function errorMessage(payload, fallback) {
  return payload?.reason || payload?.error?.message || payload?.error || payload?.message || fallback
}
async function responsePayload(response) {
  const text = await response.text()
  if (!text.trim()) return {}
  try { return JSON.parse(text) } catch {
    return { error: response.ok ? '服务返回了非 JSON 数据' : `HTTP ${response.status}：${text.slice(0, 160)}` }
  }
}

export async function getJSON(path, options = {}) {
  const externalSignal = requestSignal(options)
  const timeout = AbortSignal.timeout(options?.timeoutMs ?? 15000)
  const signal = externalSignal ? AbortSignal.any([externalSignal, timeout]) : timeout
  try {
    const r = await fetch(apiBase() + path, { headers: authHeaders(), signal })
    if (!r.ok) {
      const payload = await responsePayload(r)
      throw new Error(errorMessage(payload, `HTTP ${r.status}`))
    }
    return await r.json()
  } catch (error) {
    if (timeout.aborted && !externalSignal?.aborted) {
      const failure = new Error('读取超时，请重试。')
      failure.name = 'TimeoutError'
      throw failure
    }
    throw error
  }
}

/** 当前权威档（slot / rev / 国号）——御笔批阅要带 expect_rev 防覆盖新进度 */
export async function getActiveSave(options = {}) {
  try {
    const j = await getJSON('/api/save/slots', options)
    const slot = j.active
    const meta = (j.slots || []).find(s => s.slot === slot) || {}
    return { slot, rev: meta.rev ?? null, label: meta.label || '', dir: j.dir }
  } catch (e) {
    if (e.name === 'AbortError') throw e
    return { slot: null, rev: null, label: '' }
  }
}

export async function postJSON(path, obj, options = {}) {
  const r = await fetch(apiBase() + path, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(obj),
    signal: requestSignal(options),
  })
  const payload = await responsePayload(r)
  if (!r.ok) {
    const reason = errorMessage(payload, `HTTP ${r.status}`)
    return { ...payload, ok: false, reason, error: reason, status: r.status }
  }
  // 保留现有 j.ok / j.conflict 契约，非 JSON 成功响应也给出可见失败。
  return payload.error && payload.ok == null ? { ...payload, ok: false, reason: payload.error } : payload
}

/** SSE 按行解析：支持 CRLF/CR/LF、分块 UTF-8、多行 data 与没有空行的末帧。 */
async function* _sseFrames(response, signal) {
  if (!response.body) throw new Error('服务没有返回数据流')
  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let data = []
  let eventType = ''
  const takeFrame = () => {
    const raw = data.join('\n')
    const type = eventType
    data = []
    eventType = ''
    if (!raw.trim()) return null
    if (raw.trim() === '[DONE]') return { type: 'done' }
    let value
    try { value = JSON.parse(raw) } catch {
      if (type === 'error') return { type: 'error', error: raw }
      throw new Error('流式响应格式异常，请重试')
    }
    if (value == null || typeof value !== 'object' || Array.isArray(value)) {
      if (type === 'error') return { type: 'error', error: String(value) }
      throw new Error('流式响应事件格式异常，请重试')
    }
    return type && !value.type ? { ...value, type } : value
  }
  const acceptLine = line => {
    if (line === '') return takeFrame()
    if (line.startsWith(':')) return null
    const colon = line.indexOf(':')
    const field = colon < 0 ? line : line.slice(0, colon)
    let value = colon < 0 ? '' : line.slice(colon + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'data') data.push(value)
    if (field === 'event') eventType = value
    return null
  }
  const cancelReader = () => { reader.cancel().catch(() => {}) }
  signal?.addEventListener('abort', cancelReader, { once: true })
  try {
    while (true) {
      if (signal?.aborted) throw abortError()
      const { done, value } = await reader.read()
      if (signal?.aborted) throw abortError()
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true })
      let match
      while ((match = /\r\n|\r|\n/.exec(buffer))) {
        // CR 可能与下一块的 LF 配对，先保留边界。
        if (!done && match[0] === '\r' && match.index === buffer.length - 1) break
        const line = buffer.slice(0, match.index)
        buffer = buffer.slice(match.index + match[0].length)
        const frame = acceptLine(line)
        if (frame) yield frame
      }
      if (done) {
        if (buffer) acceptLine(buffer)
        const frame = takeFrame()
        if (frame) yield frame
        break
      }
    }
  } finally {
    signal?.removeEventListener('abort', cancelReader)
    // for-await 提前退出、异常、路由卸载都会归还 reader 并释放连接。
    try { await reader.cancel() } catch { /* 已关闭 */ }
    reader.releaseLock()
  }
}

async function assertStreamResponse(response) {
  if (!response.ok) {
    const payload = await responsePayload(response)
    throw new Error(errorMessage(payload, `HTTP ${response.status}`))
  }
  if (!response.body) throw new Error('服务没有返回数据流')
}

export function chatModeLabel(mode) {
  if (mode === 'rule') return '离线奏对'
  if (mode === 'gateway' || mode === 'direct') return '在线奏对'
  if (mode === 'mock') return '模拟奏对'
  return ''
}

export async function* chatStream(body, options = {}) {
  const signal = requestSignal(options)
  const url = apiBase() + '/api/chat'
  const response = await fetch(url, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json', Accept: 'text/event-stream' }),
    body: JSON.stringify(body),
    signal,
  })
  await assertStreamResponse(response)
  let requestId = ''
  const cancel = () => {
    if (!requestId) return
    const id = requestId
    requestId = ''
    // 停止读取不会立即唤醒等待上游的线程，另发一次带鉴权的单轮中止请求。
    void fetch(url + '/cancel', {
      method: 'POST', keepalive: true,
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ request_id: id }),
    }).catch(() => { /* 断网时由服务端的流断开检测收尾 */ })
  }
  signal?.addEventListener('abort', cancel, { once: true })
  try {
    for await (const event of _sseFrames(response, signal)) {
      if (event.type === 'start') requestId = event.request_id || ''
      if (['done', 'refused', 'error'].includes(event.type)) requestId = ''
      yield event
    }
  } finally {
    signal?.removeEventListener('abort', cancel)
    cancel()
  }
}

export async function* eventStream(signal) {
  const response = await fetch(apiBase() + '/api/events', {
    headers: authHeaders({ Accept: 'text/event-stream' }),
    signal,
  })
  await assertStreamResponse(response)
  yield* _sseFrames(response, signal)
}

/** 共享事件总线：有订阅才连接，最后退订立即断流并撤销重试定时器。 */
const _eventSubs = new Set()
let _eventBusRun = null
function waitToReconnect(signal) {
  return new Promise(resolve => {
    if (signal.aborted) return resolve()
    const finish = () => {
      clearTimeout(timer)
      signal.removeEventListener('abort', finish)
      resolve()
    }
    const timer = setTimeout(finish, 2000)
    signal.addEventListener('abort', finish, { once: true })
  })
}
function startEventBus() {
  if (_eventBusRun || !_eventSubs.size) return
  const controller = new AbortController()
  _eventBusRun = controller
  ;(async () => {
    try {
      while (_eventSubs.size && !controller.signal.aborted) {
        try {
          for await (const event of eventStream(controller.signal)) {
            if (controller.signal.aborted || _eventBusRun !== controller) break
            for (const sub of [..._eventSubs]) {
              if (!_eventSubs.has(sub)) continue
              try { sub.onEvent(event) } catch { /* 单个订阅者不影响其余订阅 */ }
            }
          }
        } catch { /* 活跃订阅断线后重连 */ }
        if (_eventSubs.size && !controller.signal.aborted) await waitToReconnect(controller.signal)
      }
    } finally {
      if (_eventBusRun === controller) {
        _eventBusRun = null
        startEventBus()
      }
    }
  })()
}
/** 剧情触发 / 场景个体（plotevent 引擎） */
export async function sceneEnter(scene) { return postJSON('/api/scene/enter', { scene }) }
export async function encounterOpen(lurenId, roleId, story = false) { return postJSON('/api/scene/encounter/open', { luren_id: lurenId, role_id: roleId, story }) }
export async function encounterNarrate(lurenId, nodeId) { return postJSON('/api/scene/encounter/narrate', { luren_id: lurenId, node_id: nodeId ?? null }) }
export async function encounterChoose(lurenId, nodeId, btnIndex, selection) {
  return postJSON('/api/scene/encounter/choose', { luren_id: lurenId, node_id: nodeId, btn_index: btnIndex, selection })
}
export async function scenePress(scene, btnId) { return postJSON('/api/scene/press', { scene, btn_id: btnId }) }
/** 召对只凭服务端成功回执结算；始终使用票据绑定的人物与存档。 */
export async function stageSettle(audience, options = {}) {
  const { role, ticket, slot } = audience || {}
  if (!role || !ticket || !slot) return { ok: false, reason: '尚无可结算的召对回执。' }
  return postJSON('/api/stage/settle', { role, ticket, slot }, options)
}

/** 批阅完整的当前卡片，协议字段原样回传，仅在界面隐藏。 */
export function memorialBody(card, { note = '', rev = null } = {}) {
  const intent = card?.intent ? { ...card.intent } : Object.fromEntries(
    ['action', 'agent', 'target_role', 'delta', 'rationale'].filter(key => card?.[key] != null).map(key => [key, card[key]]),
  )
  const body = { note, intents: [intent] }
  const slot = card?.slot || intent._save_slot
  if (slot) body.slot = slot
  if (rev != null) body.expect_rev = rev
  return body
}
export async function actOnMemorial(op, card, options = {}) {
  if (!['approve', 'reject'].includes(op)) throw new Error('朱批事项无效')
  return postJSON('/api/actions/' + op, memorialBody(card, options))
}

const TASK_KEY = 'yzg2-scene-task'
export function setSceneTask(task) {
  try { sessionStorage.setItem(TASK_KEY, JSON.stringify(task || null)) } catch { /* 会话内事由丢失可重取 */ }
}
export function getSceneTask() {
  try { return JSON.parse(sessionStorage.getItem(TASK_KEY) || 'null') } catch { return null }
}
export function clearSceneTask() {
  try { sessionStorage.removeItem(TASK_KEY) } catch { /* 同上 */ }
}

export function subscribeEvents(onEvent) {
  // 每次订阅独立计数，即使复用同一个回调也可以分别退订。
  const subscription = { onEvent }
  _eventSubs.add(subscription)
  startEventBus()
  return () => {
    _eventSubs.delete(subscription)
    if (!_eventSubs.size && _eventBusRun) {
      const controller = _eventBusRun
      _eventBusRun = null
      controller.abort()
    }
  }
}
