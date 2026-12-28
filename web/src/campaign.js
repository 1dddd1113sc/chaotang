export function cityResult(row) {
  if (row.行动 === 'gongcheng' && row.归属[0] !== row.归属[1]) return '易主'
  if (row.结果 === '相持撤军') return '相持'
  return ''
}

// 城池卡片展示最近一次交战。后来从该城补兵不改变最近战果。
export function latestBattles(rows) {
  const latest = new Map()
  for (const row of rows) {
    if (row.行动 !== 'reinforce') latest.set(row.城号, cityResult(row))
  }
  return latest
}

export function transferCount(army, city) {
  if (!army || !city) return 0
  return Math.max(0, Math.min(army.上限 - army.兵力, city.兵力))
}
