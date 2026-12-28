// 城池只以存档内编号定位，名称仅供核对。同名城不可互相替代。
export function citySort(value) {
  return ['民心', '治安'].includes(value) ? value : '兵力'
}

export function cityQuery(id, sort, slot) {
  return { city: String(id), sort: citySort(sort), slot: slot || undefined }
}

// 同一城的重复导航不会触发路由侦听，仍需从月报或在途回报把焦点交还城池。
export function focusCity(id) {
  if (!Number.isSafeInteger(id)) return
  const button = globalThis.document?.getElementById('map-city-' + id)
  if (button?.getAttribute('aria-pressed') !== 'true') return
  button.focus({ preventScroll: true })
  button.scrollIntoView({ block: 'center' })
}

export function matchCity(rows, query, slot) {
  if (query.slot && query.slot !== slot) return null
  return rows.find(c => Number.isSafeInteger(c.id) && String(c.id) === query.city) || null
}

export function sortedCities(rows, sort) {
  const field = citySort(sort)
  return [...rows].sort((a, b) => (field === '兵力' ? b[field] - a[field] : a[field] - b[field]) || a.id - b.id)
}

export function inspectionProgress(order, turn) {
  const left = Math.max(0, order.due - turn)
  return order.name + '赴' + order.city + '（城号 ' + order.city_id + '）' + order.op + '，还需 ' + left + ' 次月结'
}

export function monthGroups(result, preview) {
  const { inspection, inspectionResult: outcome, huihe } = result.report || {}
  const groups = [
    { title: '需处理', rows: [] },
    { title: preview ? '预计发生' : '已发生', rows: [] },
    { title: '稍后回报', rows: [] },
  ]
  if (outcome) groups[outcome.cancelled ? 0 : 1].rows.push({ text: outcome.text, city: outcome.city_id })
  if (inspection) groups[2].rows.push({ text: inspectionProgress(inspection, huihe), city: inspection.city_id })
  for (const step of result.steps || []) {
    for (const text of step.说明 || []) {
      if (text === outcome?.text) continue
      const urgent = /^(!!|兵变！|大牢新收一犯)|未发出|差遣取消|撤差|驾崩|超退位线/.test(text)
      const delayed = /尚余|待季度结算|计时起算/.test(text)
      // 常规计数与无事条目保留在完整明细，摘要优先列出需要决断和已经到期的事项。
      if (!urgent && !delayed && !['lockMap', 'junBu', 'money', 'tianlao', 'harem', 'wulinrumor'].includes(step.key)) continue
      if (/无在册太后|预览模式|本月无事可传|无武林人物/.test(text)) continue
      groups[urgent ? 0 : delayed ? 2 : 1].rows.push({ text, random: preview && step.random })
    }
  }
  return groups
}
