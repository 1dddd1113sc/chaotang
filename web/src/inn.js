export function dutyText(duty) {
  if (!duty) return '人选已不在可用名册，请回驿馆核对。'
  return '正在办理' + duty.op + '，' + (Number.isInteger(duty.left) ? '尚余 ' + duty.left + ' 回合' : '回报时间待定')
}

export function innDutyRoute(visitor, slot, court = false) {
  const query = { slot, follower: String(visitor.id), name: visitor.name }
  return court ? { path: '/court', query: { ...query, panel: 'libu', tab: 'faction' } }
    : { path: '/yamen', query: { ...query, panel: 'investigate' } }
}

export function innChoice(query, slot, rows, away) {
  if (!Object.hasOwn(query, 'follower')) return null
  if (!slot || query.slot !== slot || typeof query.follower !== 'string' || !/^\d+$/.test(query.follower)) {
    return { reason: '存档或随从编号有变，请回驿馆重新点选。' }
  }
  const person = rows?.find(a => a.job === '随从' && String(a.id) === query.follower && a.name === query.name)
  return person ? { person } : { reason: dutyText(away?.[query.follower]) }
}
