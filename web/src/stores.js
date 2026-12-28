import { defineStore } from 'pinia'
import { toRaw } from 'vue'
import { chatStream, stageSettle } from './api.js'

// Devtools 会为每次 action 创建不同 Proxy；用稳定的原始 $state 作键，
// 保证浏览器开发模式与生产模式都能从 cancel 找到同一请求。
const activeRuns = new WeakMap()
const activeSettlements = new WeakMap()
export const COURT_DRAFT_PREFIX = 'yzg2_court_draft_v2:'
const DRAFT_KEY = 'yzg2-chat-drafts-v2'
const AUDIENCE_KEY = 'yzg2-chat-audiences-v1'
function newAudienceId() {
  return globalThis.crypto?.randomUUID?.() || `audience-${Date.now()}-${Math.random().toString(36).slice(2)}`
}
function readAudiences() {
  try {
    const value = JSON.parse(sessionStorage.getItem(AUDIENCE_KEY) || '{}')
    return value && typeof value === 'object' && !Array.isArray(value) ? value : {}
  } catch { return {} }
}
function readDrafts() {
  try {
    const drafts = JSON.parse(sessionStorage.getItem(DRAFT_KEY) || '{}')
    return drafts && typeof drafts === 'object' && !Array.isArray(drafts) ? drafts : {}
  } catch { return {} }
}
function draftKey(slot, role, personId) {
  const parts = [String(slot || ''), String(role || '')]
  // 编号入口本身已绑定真人，沿用旧草稿。官职、姓名则须区分每次实际召见的人。
  if (personId != null && !/^(?:role:)?[0-9]+$/.test(role)) parts.push(String(personId))
  return JSON.stringify(parts)
}
function freshConversation() {
  return {
    roleRef: '', personId: null, slot: '', name: '', title: '', scene: 'court',
    status: 'idle', phase: 'idle', toolNote: '',
    lines: [], current: '', staged: [], rejected: [],
    guardNote: '', refusedText: '', errorText: '', statusNote: '',
    meta: null, mode: '', history: [], draft: '', lastPrompt: '', task: '',
    audienceId: newAudienceId(), audience: null, settlementBusy: false, settlementError: '',
  }
}

/** 一场召对：准备 → 查证 → 回复 → 待御批。写档仍只由御笔审批接口执行。 */
export const useChatStore = defineStore('chat', {
  state: () => ({ ...freshConversation(), drafts: readDrafts(), audiences: readAudiences() }),
  getters: {
    isBusy: state => state.status === 'streaming',
    statusLabel: state => ({
      preparing: '准备', checking: '查证', replying: '回复',
      approval: '待御批', done: '已奏毕', error: '待重试',
      stopped: '已停止', refused: '未能奏对', idle: '候旨',
    }[state.phase] || '候旨'),
  },
  actions: {
    setDraft(text) {
      this.draft = String(text ?? '')
      if (!this.roleRef) return
      this.drafts[draftKey(this.slot, this.roleRef, this.personId)] = this.draft
      try { sessionStorage.setItem(DRAFT_KEY, JSON.stringify(this.drafts)) } catch { /* 内存草稿继续可用 */ }
    },
    finishCurrent() {
      if (!this.current) return
      this.lines.push(this.current)
      this.history.push({ who: this.name || this.roleRef, text: this.current })
      this.current = ''
    },
    cancel(note = '已停止回复，口谕草稿已保留。') {
      const run = activeRuns.get(toRaw(this.$state))
      if (!run) return
      activeRuns.delete(toRaw(this.$state))
      run.controller.abort()
      this.finishCurrent()
      this.toolNote = ''
      this.status = 'stopped'
      this.phase = 'stopped'
      this.statusNote = note
      if (!this.draft) this.setDraft(this.lastPrompt)
    },
    persistAudience() {
      if (!this.roleRef) return
      this.audiences[draftKey(this.slot, this.roleRef, this.personId)] = { id: this.audienceId, receipt: this.audience ? { ...this.audience } : null }
      try { sessionStorage.setItem(AUDIENCE_KEY, JSON.stringify(this.audiences)) } catch { /* 本场回执仍留在内存 */ }
    },
    resetForRole(roleRef, slot = this.slot, personId = null) {
      this.cancel()
      this.setDraft(this.draft)
      this.persistAudience()
      const key = draftKey(slot, roleRef, personId)
      const draft = this.drafts[key] || ''
      let saved = this.audiences[key]
      const legacy = draftKey(slot, roleRef)
      if (!saved && legacy !== key && this.audiences[legacy]?.receipt?.role === 'role:' + personId) {
        saved = this.audiences[legacy]
        delete this.audiences[legacy]
      }
      this.$patch({ ...freshConversation(), roleRef, personId, slot: String(slot || ''), draft,
        audienceId: saved?.id || newAudienceId(), audience: saved?.receipt ? { ...saved.receipt } : null })
      this.persistAudience()
    },
    /** 已结算或服务端明确失效的场次才可结束，待重试的回执随原人物和原存档恢复。 */
    startAudience() {
      if (this.isBusy || this.settlementBusy || this.audience) return false
      this.audienceId = newAudienceId()
      this.settlementError = ''
      this.persistAudience()
      return true
    },
    async settleAudience(activeSlot = this.slot) {
      const receipt = this.audience ? { ...this.audience } : null
      if (!receipt?.ticket) return { ok: true, skipped: true }
      if (String(activeSlot || '') !== String(receipt.slot || '')) {
        this.settlementError = '存档已切换，本场回执已保留；回到原存档后可重试结算。'
        return { ok: false, slotMismatch: true, reason: this.settlementError }
      }
      const state = toRaw(this.$state)
      const pending = activeSettlements.get(state)
      if (pending) return pending
      const id = this.audienceId
      const key = draftKey(this.slot, this.roleRef, this.personId)
      const current = () => this.audienceId === id && this.audience?.ticket === receipt.ticket
      this.settlementBusy = true
      this.settlementError = ''
      const run = (async () => {
        try {
          const result = await stageSettle(receipt)
          if (result.expired !== true && (!result.ok || !result.result?.settled)) {
            throw new Error(result.reason || result.error || result.result?.reason || '本场尚未结算，请重试。')
          }
          if (current()) {
            this.audience = null
            this.audienceId = newAudienceId()
            this.settlementError = ''
            this.persistAudience()
          } else if (this.audiences[key]?.id === id && this.audiences[key]?.receipt?.ticket === receipt.ticket) {
            // 切档期间结束的召对只清理原档回执。
            this.audiences[key] = { id: newAudienceId(), receipt: null }
            try { sessionStorage.setItem(AUDIENCE_KEY, JSON.stringify(this.audiences)) } catch { /* 内存账目已更新 */ }
          }
          return result
        } catch (error) {
          if (current()) this.settlementError = error.message || '召对结算暂未完成，请重试。'
          return { ok: false, reason: error.message || '召对结算暂未完成，请重试。' }
        } finally {
          activeSettlements.delete(state)
          if (this.audienceId === id || this.audience == null) this.settlementBusy = false
        }
      })()
      activeSettlements.set(state, run)
      return run
    },
    setSlot(slot) {
      if (String(slot || '') !== this.slot) this.resetForRole(this.roleRef, slot)
    },
    /** 今日事由（encounter 召对注入）：随下一条口谕带上，一次性。 */
    setTask(text) { this.task = String(text || '') },
    clearDraftsForSlot(slot) {
      // 新朝可以复用旧档位和人物编号，朝堂与单人召对一起清理。
      try {
        for (let i = sessionStorage.length - 1; i >= 0; i--) {
          const key = sessionStorage.key(i)
          if (key?.startsWith(COURT_DRAFT_PREFIX)) {
            const prefix = COURT_DRAFT_PREFIX + '[' + JSON.stringify(String(slot || '')) + ','
            if (key.startsWith(prefix)) sessionStorage.removeItem(key)
          }
        }
      } catch { /* 浏览器可能禁用会话存储 */ }
      for (const key of Object.keys(this.drafts)) {
        try { if (JSON.parse(key)[0] === String(slot || '')) delete this.drafts[key] } catch { /* 略过无效旧项 */ }
      }
      for (const key of Object.keys(this.audiences)) {
        try { if (JSON.parse(key)[0] === String(slot || '')) delete this.audiences[key] } catch { /* 略过无效旧项 */ }
      }
      if (this.slot === String(slot || '')) {
        this.draft = ''
        this.audience = null
        this.audienceId = newAudienceId()
        this.settlementError = ''
      }
      try {
        sessionStorage.setItem(DRAFT_KEY, JSON.stringify(this.drafts))
        sessionStorage.setItem(AUDIENCE_KEY, JSON.stringify(this.audiences))
      } catch { /* 内存草稿与回执继续可用 */ }
    },
    async speak(value, expectedRev) {
      const text = String(value ?? '').trim()
      if (!text || !this.roleRef || this.isBusy || this.settlementBusy) return { ok: false }
      this.finishCurrent()
      const run = { controller: new AbortController(), roleRef: this.roleRef, personId: this.personId, slot: this.slot,
        audienceId: this.audienceId, task: this.task, reply: '', guarded: false }
      activeRuns.set(toRaw(this.$state), run)
      const isCurrent = () => activeRuns.get(toRaw(this.$state)) === run && this.roleRef === run.roleRef && this.slot === run.slot && this.audienceId === run.audienceId
      this.status = 'streaming'
      this.phase = 'preparing'
      this.toolNote = ''
      this.guardNote = ''
      this.refusedText = ''
      this.errorText = ''
      this.statusNote = ''
      this.staged = []
      this.rejected = []
      this.meta = null
      this.mode = ''
      this.lastPrompt = text
      // 发送后直到收到 done 才清除草稿；失败或中止仍可直接编辑重试。
      if (!this.draft) this.setDraft(text)
      this.history.push({ who: '朕', text })
      let terminal = false
      try {
        for await (const event of chatStream({
          role: run.roleRef,
          expected_person_id: run.personId ?? undefined,
          expected_rev: expectedRev ?? undefined,
          text,
          session_id: 'web-' + run.roleRef,
          slot: run.slot,
          audience_id: run.audienceId,
          scene: this.scene,
          task: run.task || undefined,
        }, { signal: run.controller.signal })) {
          if (!isCurrent()) break
          switch (event.type) {
            case 'start':
              this.name = event.name || this.name || run.roleRef
              this.title = event.title || this.title
              this.mode = event.mode || this.mode
              break
            case 'scene':
              this.scene = event.key || this.scene
              break
            case 'tool':
              this.phase = 'checking'
              this.toolNote = event.label || '正在查证…'
              break
            case 'delta':
              this.phase = 'replying'
              this.toolNote = ''
              this.current += event.text || ''
              run.reply += event.text || ''
              break
            case 'reset':
              // 服务端守卫或 JSON 意图轮会清掉已流出的草稿，再重放一份干净正文。
              // 历史对话保留，当前回复与本次票据判定从头开始。
              this.current = ''
              run.reply = ''
              run.guarded = false
              this.guardNote = ''
              this.staged = []
              this.rejected = []
              this.phase = 'replying'
              break
            case 'guard':
              run.guarded = true
              this.guardNote = event.note || '已按口径修正'
              break
            case 'actions':
              this.staged = Array.isArray(event.staged) ? event.staged : []
              this.rejected = Array.isArray(event.rejected) ? event.rejected : []
              if (this.staged.length) this.phase = 'approval'
              for (const reason of this.rejected) this.lines.push('（拟办未成 — ' + reason + '）')
              break
            case 'refused':
              terminal = true
              run.refusal = event.reason
              this.status = 'refused'
              this.phase = 'refused'
              this.refusedText = event.text || '本次未能奏对，请调整口谕后再传。'
              break
            case 'done': {
              if (event.ok === false || event.meta?.ok === false || event.meta?.error || event.meta?.refused) {
                throw new Error(event.meta?.error?.message || event.meta?.error || event.error?.message || event.error || '本次奏对尚未完成，请重试。')
              }
              terminal = true
              this.meta = event.meta || null
              this.mode = event.meta?.mode || this.mode
              this.status = 'done'
              this.phase = this.staged.length ? 'approval' : 'done'
              const receipt = event.meta?.audience
              if (!run.guarded && !event.meta?.guard_rewritten && run.reply.trim() && receipt?.ticket && receipt?.role &&
                  (run.personId == null || receipt.role === 'role:' + run.personId) && String(receipt.slot || '') === run.slot) {
                this.audience = { ticket: receipt.ticket, role: receipt.role, slot: receipt.slot }
                this.persistAudience()
              }
              if (this.draft.trim() === text) this.setDraft('')
              if (run.task && this.task === run.task && run.reply.trim() && !run.guarded && !event.meta?.guard_rewritten) this.setTask('')
              break
            }
            case 'error':
              throw new Error(event.error?.message || event.error || event.message || '服务暂时异常，请重试。')
          }
          // done/refused 后立即归还流，不等服务器的 keep-alive 或额外尾帧。
          if (terminal) break
        }
        if (isCurrent() && !terminal) {
          throw new Error('回复连接提前结束，已保留现有内容和口谕草稿。')
        }
      } catch (error) {
        if (isCurrent()) {
          if (error.name === 'AbortError') {
            this.status = 'stopped'
            this.phase = 'stopped'
            this.statusNote = '已停止回复，口谕草稿已保留。'
          } else {
            this.status = 'error'
            this.phase = 'error'
            this.errorText = error.message || '连接异常，请重试。'
          }
          if (!this.draft) this.setDraft(text)
        }
      } finally {
        if (isCurrent()) {
          this.finishCurrent()
          this.toolNote = ''
          activeRuns.delete(toRaw(this.$state))
        }
      }
      return { ok: terminal && this.status === 'done', cancelled: run.controller.signal.aborted, reason: run.refusal }
    },
    retry() {
      return this.speak(this.lastPrompt)
    },
  },
})

// 全局任务互斥锁：原版 JuQingDialogueUI 全屏剧情层天然挡住一切点击；
// 新版拆成路由/组件后，由这里统一复刻「一事未毕，不得移驾或另起一事」。
// holder 只代表正在执行的任务（奏对、朱批、月度结算、场合事务），不锁纯浏览。
export const useTaskStore = defineStore('task', {
  state: () => ({ holder: null }),
  getters: {
    busy: state => !!state.holder,
    label: state => state.holder?.label || '',
    hint: state => state.holder
      ? `正在${state.holder.label}，待其完毕方可移驾或另行差遣。`
      : '',
  },
  actions: {
    acquire(owner, label = '料理事务') {
      const key = String(owner || 'task')
      if (this.holder && this.holder.owner !== key) return false
      this.holder = { owner: key, label: String(label || '料理事务'), since: Date.now() }
      return true
    },
    release(owner) {
      if (this.holder && (!owner || this.holder.owner === String(owner))) this.holder = null
    },
    busyError() {
      const error = new Error(this.hint || '已有事务进行中，请稍候。')
      error.code = 'TASK_BUSY'
      return error
    },
    async withTask(owner, label, fn) {
      if (!this.acquire(owner, label)) throw this.busyError()
      try { return await fn() } finally { this.release(owner) }
    },
  },
})
