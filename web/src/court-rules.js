// 回合决定抽签顺序，朝局只决定停办数量。同档同回合可重放，抽签不推进游戏随机数。
export function suspendedDepartments(slot, turn, count) {
  const pool = ['libu', 'hubu', 'libu2', 'bingbu', 'xingbu', 'gongbu']
  let seed = 17
  for (const char of String(slot)) seed = (Math.imul(seed, 31) + char.charCodeAt(0)) >>> 0
  const order = []
  while (pool.length) {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
    order.push(pool.splice(seed % pool.length, 1)[0])
  }
  // 六回合轮换，保证同数量、非全停办时至少有一部复开。
  const start = Math.max(0, Math.trunc(Number(turn) || 0)) % order.length
  return new Set(order.concat(order).slice(start, start + Math.max(0, Math.min(6, count))))
}

export function officeCriteria(name = '') {
  const focus = /武|军|卫|兵|尉|都督|提督/.test(name) ? [['tongyu','统御'],['wuli','武力']]
    : /太傅|师|学|翰林|史官/.test(name) ? [['zhili','智力'],['zhengzhi','政治']]
      : [['zhengzhi','政治'],['zhili','智力']]
  return [...focus, ['daode','道德'], ['zhongcheng','忠诚']]
}
