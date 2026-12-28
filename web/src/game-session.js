import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { getJSON, subscribeEvents } from './api.js'

export const useGameSession = defineStore('game-session', () => {
  const slots = ref([]), active = ref(''), summary = ref({}), clock = ref({})
  const health = ref(null), loading = ref(false), error = ref('')
  const pendingBatch = ref(null), reviewedId = ref('')
  const pending = computed(() => (pendingBatch.value?.pending ? 1 : 0) + Number(pendingBatch.value?.queue || 0))
  const reports = ref([]), toast = ref(null), connected = ref(false)
  const activeSave = computed(() => slots.value.find(s => s.slot === active.value) || null)
  const emperor = computed(() => summary.value.皇帝 || {})
  const unread = computed(() => reports.value.filter(r => !r.read).length)
  const dateLabel = computed(() => {
    const year = clock.value.年 ?? emperor.value.year
    const month = Number(clock.value.月 ?? emperor.value.month)
    if (year == null || !Number.isInteger(month) || month < 0 || month > 11) return '御历待载'
    return `${year}年 · ${'春夏秋冬'[Math.floor(month / 3)]}${month + 1}月`
  })
  const moneyLabel = computed(() => {
    const n = emperor.value.money
    return n == null ? '—' : Number(n).toLocaleString('zh-CN') + ' 两'
  })
  let unsubscribe, timer, toastTimer, request = 0, pendingRefresh = null, live = false, eventGeneration = 0, eventReady = false
  const storageKey = () => `yzg2_reports_v2:${active.value || 'none'}`
  function restoreReports() {
    try { const a = JSON.parse(localStorage.getItem(storageKey()) || '[]'); reports.value = Array.isArray(a) ? a.slice(0, 60) : [] }
    catch { reports.value = [] }
  }
  function saveReports() {
    try { localStorage.setItem(storageKey(), JSON.stringify(reports.value.slice(0, 60))) } catch {}
  }
  function selectSlot(slot) {
    const next = slot || ''
    if (active.value !== next) {
      active.value = next
      summary.value = {}
      clock.value = {}
      pendingBatch.value = null
      reviewedId.value = ''
      toast.value = null
      restoreReports()
    }
  }
  async function fetchSlots() {
    const j = await getJSON('/api/save/slots')
    if (!Array.isArray(j.slots)) throw new Error(j.error || '存档列表未就绪')
    return j
  }
  async function loadSlots() {
    const j = await fetchSlots()
    slots.value = j.slots
    selectSlot(j.active)
    return j
  }
  function clearPlayState() {
    summary.value = {}
    clock.value = {}
    health.value = null
    pendingBatch.value = null
    reports.value = []
  }
  async function refresh(options = {}) {
    const force = options?.force === true
    if (pendingRefresh && !force) return pendingRefresh
    const version = ++request
    loading.value = true
    let current
    current = (async () => {
      // 先读活动档，再决定能否读取案情。旧请求若被强制刷新取代，
      // 不能在晚到时把新档的活动槽或摘要写回。
      const slotsResult = await Promise.allSettled([fetchSlots()])
      if (version !== request) return false
      if (slotsResult[0].status === 'rejected') {
        error.value = '存档列表暂未更新，可重试。'
        return false
      }
      const slotData = slotsResult[0].value
      slots.value = slotData.slots
      selectSlot(slotData.active)
      if (!active.value) {
        clearPlayState()
        error.value = ''
        return true
      }
      const results = await Promise.allSettled([
        getJSON('/api/state/summary'), getJSON('/api/state/time'),
        getJSON('/api/actions/pending'), getJSON('/api/health')
      ])
      if (version !== request) return false
      const val = i => results[i].status === 'fulfilled' ? results[i].value : null
      if (val(0)?.summary) summary.value = val(0).summary
      if (val(1)?.ok) clock.value = val(1)
      else if (val(0)?.clock) clock.value = val(0).clock
      if (val(2)) pendingBatch.value = val(2)
      if (val(3)) health.value = val(3)
      const failed = results.some(r => r.status === 'rejected')
      error.value = failed ? '部分御案资料暂未更新，可重试。' : ''
      return !failed
    })()
    pendingRefresh = current
    try {
      return await current
    } finally {
      if (pendingRefresh === current) pendingRefresh = null
      if (version === request) loading.value = false
    }
  }
  // 固定本次呈阅的票据和底档。后台定时刷新不能把眼前的折子换成下一份。
  async function readPending(slot = active.value) {
    if (!await refresh({ force: true }) || !pendingBatch.value || activeSave.value?.rev == null) {
      throw new Error('御案资料尚未更新，请重新读取。')
    }
    const { pending: head, queue } = pendingBatch.value
    const intents = head?.intents?.length ? head.intents : head?.intent ? [head.intent] : []
    if (head?.error) throw new Error(head.error)
    if ((head || queue) && (!Array.isArray(intents) || !intents.length || intents.some(item => !item?.action))) {
      throw new Error('未能取到待批奏折，请重新读取。')
    }
    if ((slot && active.value !== slot) || (head?.slot && head.slot !== active.value)
        || intents.some(item => item._save_slot && item._save_slot !== active.value)) {
      throw new Error('存档已切换，请关闭御案后重新进入。')
    }
    return {
      slot: active.value, rev: activeSave.value.rev, queue: Number(queue || 0),
      cards: intents.map(intent => ({ ...intent, slot: active.value, intent })),
    }
  }
  function markRead(key) {
    reports.value.forEach(r => { if (!key || r.key === key) r.read = true })
    saveReports()
  }
  async function ingest(ev) {
    if (!live) return
    const generation = eventGeneration, previousSlot = active.value
    connected.value = true
    if (ev.type === 'hello') { eventReady = true; return }
    if (ev.type === 'state_changed') {
      // Let an in-flight pre-mutation read settle, then read the committed state.
      if (pendingRefresh) await pendingRefresh
      if (!live || generation !== eventGeneration) return
      await refresh()
      if (!live || generation !== eventGeneration || previousSlot !== active.value) return
    }
    if (!['alert', 'state_changed'].includes(ev.type) || !active.value) return
    const text = ev.text || ev.note || ''
    const key = ev.fp || [ev.type, ev.rev || '', ev.title || '', text].join('|')
    if (reports.value.some(r => r.key === key)) return
    const item = { key, title: ev.title || '御案已更新', text, who: ev.who || '内侍',
      role: ev.role || '', level: ev.level || '示', read: false, t: ev.t || Date.now() / 1000 }
    reports.value.unshift(item)
    reports.value = reports.value.slice(0, 60)
    saveReports()
    // 保存回响记入奏报；只有新预警浮现提示，不打断口谕或朱批。
    if (ev.type === 'alert' && eventReady) {
      toast.value = item
      clearTimeout(toastTimer)
      toastTimer = setTimeout(() => { toast.value = null }, 6000)
    }
  }
  async function startEvents() {
    if (live) return
    live = true
    const generation = ++eventGeneration
    eventReady = false
    await refresh()
    if (!live || generation !== eventGeneration) return
    unsubscribe = subscribeEvents(ev => { ingest(ev).catch(() => {}) })
    timer = setInterval(() => { if (document.visibilityState === 'visible') refresh() }, 30000)
  }
  function stopEvents() {
    live = false
    eventGeneration++
    unsubscribe?.(); unsubscribe = null
    clearInterval(timer); clearTimeout(toastTimer)
    connected.value = false; toast.value = null
  }
  return { slots, active, activeSave, summary, emperor, clock, health, pending, loading, error,
    reports, unread, toast, connected, dateLabel, moneyLabel, loadSlots, refresh,
    selectSlot, markRead, startEvents, stopEvents, readPending, reviewedId }
})
