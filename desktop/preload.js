/** preload.js —— 只暴露一个只读配置，不给 Node 能力（contextIsolation 保持 true） */
const { contextBridge } = require('electron')

function argOf(prefix) {
  const hit = process.argv.find(a => a.startsWith(prefix + '='))
  return hit ? hit.slice(prefix.length + 1) : ''
}

const port = argOf('--yzg2-port')
const token = argOf('--yzg2-token')
const mock = argOf('--yzg2-mock') === '1'

contextBridge.exposeInMainWorld('__YZG2__', {
  base: port ? `http://127.0.0.1:${port}` : '',
  token,
  mock,
  desktop: true
})
