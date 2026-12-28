import test from 'node:test'
import assert from 'node:assert/strict'
import {suspendedDepartments, officeCriteria} from '../src/court-rules.js'

test('C03 同档同回合稳定，次回合调整，六轮各部机会相同',()=>{
  for (const slot of ['game_100','game_101']) for (let n=0;n<=6;n++) {
    const seen = new Map()
    for(let i=1;i<=6;i++) {
      const draw=suspendedDepartments(slot,i,n)
      assert.equal(draw.size,n)
      assert.deepEqual(draw,suspendedDepartments(slot,String(i),n))
      if(n>0 && n<6) assert.notDeepEqual(draw,suspendedDepartments(slot,i+1,n))
      for(const d of draw) seen.set(d, (seen.get(d)||0)+1)
    }
    assert.ok([...seen.values()].every(v=>v===n))
  }
})
test('E02 按文武职务切换参考项，保留品行',()=>{
  assert.equal(officeCriteria('户部尚书')[0][0], 'zhengzhi')
  assert.equal(officeCriteria('兵部尚书')[0][0], 'tongyu')
  assert.equal(officeCriteria('太傅')[0][0], 'zhili')
  assert.deepEqual(officeCriteria('武将').slice(2),officeCriteria('太傅').slice(2))
})
