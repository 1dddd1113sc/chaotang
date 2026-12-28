/** main.js —— Electron 主进程
 *
 * 职责
 *   1. 启动 sidecar（yzg2_agent 本机核心）：
 *      - 发行包：resources/sidecar/chaotang-sidecar.exe
 *      - 开发态：python -m yzg2_agent.sidecar
 *   2. 读握手行（stdout 首行 JSON）拿到 loopback 端口与一次性 token
 *   3. 创建窗口，preload 注入 {base, token} 给渲染进程
 *   4. 支持 --smoke：无头冒烟（隐藏窗口 + 直接拉一次 /api/court + 退出码）
 *
 * 退出：所有窗口关闭 → 杀 sidecar → quit。
 */
const { app, BrowserWindow } = require('electron')
const { spawn } = require('node:child_process')
const path = require('node:path')
const fs = require('node:fs')
// Retain a handle to the parent frozen EXE (PyInstaller bootloader) so its
// one-file child is terminated as well; kill() alone can orphan that child.

const ROOT = app.isPackaged ? path.join(process.resourcesPath, 'game') : path.resolve(__dirname, '..')
if (app.isPackaged) {
  // Resolve the per-user directory before any module initializes save paths.
  app.setPath('userData', path.join(process.env.APPDATA || path.dirname(app.getPath('userData')), 'Chaotang'))
}
const DATA = path.join(app.getPath('userData'), 'runtime')
fs.mkdirSync(DATA, { recursive: true })
const DEV_URL = process.env.YZG2_DEV_URL || ''          // 指到 vite dev 时用
const SMOKE = process.argv.includes('--smoke')

let sidecar = null
let sidecarInfo = null                                  // {port, token, pid}
let mainWindow = null

// ---------- sidecar 启动与握手 ----------

function findSidecarCommand() {
  // 发行包内：resources/sidecar/chaotang-sidecar.exe
  const packed = process.resourcesPath
    ? path.join(process.resourcesPath, 'sidecar', 'chaotang-sidecar.exe')
    : ''
  if (packed && fs.existsSync(packed)) {
    return { cmd: packed, args: [], cwd: ROOT }
  }
  // 开发态：直接用 python 跑（系统 py 启动器 3.14 实测可用）
  return { cmd: 'py', args: ['-X', 'utf8', '-m', 'yzg2_agent.sidecar'], cwd: ROOT }
}

function startSidecar() {
  return new Promise((resolve, reject) => {
    const { cmd, args, cwd } = findSidecarCommand()
    const env = {
      ...process.env,
      YZG2_ROOT: ROOT,
      YZG2_WRITE_ROOT: DATA,
      YZG2_SAVE_DIR: process.env.YZG2_SAVE_DIR || path.join(app.getPath('userData'), 'saves'),
      YZG2_MEM_DIR: path.join(DATA, 'memory'),
      YZG2_LLM_CONFIG: process.env.YZG2_LLM_CONFIG || path.join(app.getPath('userData'), 'model-settings.json'),
      YZG2_JOURNAL: path.join(DATA, 'world_journal.jsonl'),
      YZG2_GW_LEDGER: path.join(DATA, 'gateway-ledger'),
      YZG2_DEV_URL: '',
      YZG2_API_DELTA_MS: '0',
      PYTHONIOENCODING: 'utf-8'
    }
    if (app.isPackaged) {
      for (const key of ['YZG2_LLM_MODE', 'YZG2_LLM_BASE_URL', 'YZG2_LLM_API_KEY',
                         'YZG2_LLM_MODEL', 'YZG2_GW_URL', 'YZG2_GW_KEY',
                         'YZG2_GW_MODEL', 'YZG2_API_MOCK', 'YZG2_API_TOKEN']) delete env[key]
    }
    fs.mkdirSync(env.YZG2_SAVE_DIR, { recursive: true })
    fs.mkdirSync(env.YZG2_MEM_DIR, { recursive: true })
    sidecar = spawn(cmd, args, { cwd, env, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] })

    let buf = ''
    const timer = setTimeout(() => reject(new Error('sidecar 握手超时')), 20000)

    sidecar.stdout.on('data', chunk => {
      buf += chunk.toString('utf8')
      const i = buf.indexOf('\n')
      if (i < 0) return
      const line = buf.slice(0, i).trim()
      clearTimeout(timer)
      try {
        const j = JSON.parse(line)
        if (j.event !== 'ready') throw new Error('握手事件异常: ' + line)
        sidecarInfo = j
        console.log('[sidecar] ready pid=' + j.pid + ' port=' + j.port + ' mock=' + j.mock)
        resolve(j)
      } catch (e) {
        reject(e)
      }
    })
    sidecar.stderr.on('data', d => process.stderr.write('[sidecar] ' + d))
    sidecar.on('exit', (code) => {
      console.log('[sidecar] exit', code)
      if (!sidecarInfo) reject(new Error('sidecar 启动即退出 code=' + code))
    })
    sidecar.on('error', reject)
  })
}

function stopSidecar() {
  if (!sidecar) return
  const proc = sidecar
  sidecar = null
  try {
    // PyInstaller one-file's child exits after the handshake PID is terminated.
    if (process.platform === 'win32' && sidecarInfo && sidecarInfo.pid) {
      spawn('taskkill', ['/PID', String(sidecarInfo.pid), '/T', '/F'],
            { windowsHide: true, stdio: 'ignore', detached: true }).unref()
    } else proc.kill()
  } catch (e) {}
}

// ---------- 窗口 ----------

function createWindow() {
  const { port, token } = sidecarInfo
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 810,
    // 冒烟默认隐藏；但要截图时必须可见（隐藏窗口在 Windows 上 capturePage 可能是白图）
    show: !SMOKE || !!process.env.YZG2_SMOKE_SHOT,
    backgroundColor: '#14100c',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      // 把 sidecar 连接信息经启动参数传给 preload
      additionalArguments: [`--yzg2-port=${port}`, `--yzg2-token=${token}`,
                            `--yzg2-mock=${sidecarInfo.mock ? '1' : '0'}`]
    }
  })

  const target = DEV_URL || path.join(ROOT, 'web', 'dist', 'index.html')
  if (DEV_URL) {
    mainWindow.loadURL(DEV_URL)
  } else {
    mainWindow.loadFile(target)
  }

  if (SMOKE) {
    mainWindow.webContents.on('did-finish-load', async () => {
      // 冒烟：渲染进程里直接拉一次 /api/court（经 preload 注入的 base+token）
      try {
        // S1 后默认落地紫禁城（hash 路由），先导航到朝堂再断言
        await mainWindow.webContents.executeJavaScript(`
          location.hash = '#/court'
        `)
        // 等朝堂五席渲染出来再断言/截图（沙箱内无法用 CDP，用页面轮询）
        await mainWindow.webContents.executeJavaScript(`
          new Promise((res, rej) => {
            const t0 = Date.now()
            const tick = () => {
              const n = document.querySelectorAll('.cast-slot').length
              if (n >= 5) return res(n)
              if (Date.now() - t0 > 20000) return rej(new Error('朝堂五席未渲染'))
              setTimeout(tick, 200)
            }
            tick()
          })
        `)
        const out = await mainWindow.webContents.executeJavaScript(`
          (async () => {
            const c = window.__YZG2__ || {}
            if (!c.base) return { ok: false, error: 'no __YZG2__' }
            const r = await fetch(c.base + '/api/court', {
              headers: { 'X-YZG2-Token': c.token }
            })
            const j = await r.json()
            const scene = getComputedStyle(document.querySelector('.scene-layer')).backgroundImage
            return { ok: r.ok, count: (j.court || []).length, mock: c.mock,
                     seats: document.querySelectorAll('.cast-slot').length,
                     sceneViaSidecar: /127\\.0\\.0\\.1:\\d+\\/assets\\/scene/.test(scene) }
          })()
        `)
        console.log('SMOKE_RESULT ' + JSON.stringify(out))

        const shot = process.env.YZG2_SMOKE_SHOT
        let shotWritten = false
        if (shot) {
          // 等场景图/立绘加载完再截（did-finish-load 时图还没画出来，会截到白图）
          await new Promise(r => setTimeout(r, 2500))
          const img = await mainWindow.webContents.capturePage()
          const png = img.toPNG()
          const tmpShot = shot + '.tmp'
          fs.writeFileSync(tmpShot, png)
          fs.renameSync(tmpShot, shot)
          shotWritten = fs.existsSync(shot) && fs.statSync(shot).size > 0
          console.log('SMOKE_SHOT ' + shot)
        }
        // Stop only after the screenshot; detached taskkill keeps the child
        // server from holding the portable launcher's stdout pipe open.
        stopSidecar()
        const ok = out && out.ok && out.count === 5 && out.seats === 5 && out.sceneViaSidecar
        if (shot && !shotWritten) {
          console.log('SMOKE_SHOT_FAILED ' + shot)
        }
        if (mainWindow) mainWindow.destroy()
        app.exit(ok && (!shot || shotWritten) ? 0 : 1)
      } catch (e) {
        console.log('SMOKE_RESULT ' + JSON.stringify({ ok: false, error: String(e) }))
        stopSidecar()
        app.exit(1)
      }
    })
  }

  mainWindow.on('closed', () => { mainWindow = null })
}

// ---------- 生命周期 ----------

app.whenReady().then(async () => {
  try {
    await startSidecar()
  } catch (e) {
    console.error('sidecar 启动失败：', e)
    app.exit(2)
    return
  }
  createWindow()

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow()
  })
})

app.on('window-all-closed', () => {
  stopSidecar()
  app.quit()
})
app.on('before-quit', stopSidecar)
