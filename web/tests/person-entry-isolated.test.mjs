import assert from 'node:assert/strict'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { build } from 'vite'
import vue from '@vitejs/plugin-vue'
import { chromium } from 'playwright-core'

test('同名选人、御前问学和场景召对', async t => {
  const bundle = await build({root:fileURLToPath(new URL('../',import.meta.url)), configFile:false,
    plugins:[vue()], publicDir:false, build:{write:false}, logLevel:'error'})
  const files = new Map(bundle.output.map(item => [item.fileName,item.code ?? item.source]))
  const browser = await chromium.launch({headless:true,executablePath:process.env.CHROME_EXE || chromium.executablePath()})
  try {
    for (const width of [390,1440]) await t.test(String(width),async () => {
      const page = await browser.newPage({viewport:{width,height:844},serviceWorkers:'block',reducedMotion:'reduce'})
      page.setDefaultTimeout(5000)
      const errors = [], chats = []
      await page.addInitScript(() => {
        const fetch = window.fetch.bind(window)
        window.fetch = (url, opts) => {
          if (url !== '/api/events') return fetch(url, opts)
          return Promise.resolve(new Response(new ReadableStream({start(controller) {
            window.updateWorld = () => controller.enqueue(new TextEncoder().encode('data:{"type":"state_changed"}\n\n'))
          }}), {headers:{'content-type':'text/event-stream'}}))
        }
      })
      const update = async (rev, slot='sample') => {
        data['/api/save/slots'] = {ok:true,active:slot,slots:[{slot,rev}]}
        await page.waitForFunction(() => typeof window.updateWorld === 'function')
        await page.evaluate(() => window.updateWorld())
      }
      let lag, refuse = false
      page.on('pageerror',e=>errors.push(e.message))
      const people = [{id:34,name:'同名',type:3,title:'皇子'}, {id:45,name:'同名',type:8,title:'驿馆来客',origin:42}]
      const entry = {kind:'role',role_id:45,luren_id:12,name:'同名',task:'求见核对来历'}
      const data = {
        '/api/save/slots':{ok:true,active:'sample',slots:[{slot:'sample',rev:1}]},
        '/api/state/summary':{ok:true,summary:{皇帝:{year:1,month:2}}},
        '/api/state/time':{ok:true,回合:2,年:1,月:2,时辰序号:0,时辰:'清晨'},
        '/api/actions/pending':{ok:true,pending:false,queue:0},
        '/api/assets/manifest':{portraits:{},scenes:{},mods:[]},
        '/api/roles/name:同名':{error:'姓名匹配多人',ambiguous:true},
        '/api/roles':{total:2,rows:people},
        '/api/roles/role:34':{...people[0],role_name:'同名',profile:{teacher:'周先生',training:0},prompts:['如今师从何人？']},
        '/api/roles/role:45':{...people[1],role_name:'同名',profile:{intro:'习历法'},prompts:['有何所长？']},
        '/api/roles/shiguan':{role_name:'起居注史官',fixed:true,prompts:['宗人府礼单有哪些？']},
        '/api/roles/chancellor':{role_name:'原任',office:'丞相',id:7,save_slot:'sample',save_rev:1},
        '/api/scene/enter':{ok:true,result:{encounters:[entry]}},
        '/api/scene/encounter/open':{ok:true,result:{...entry,role_ref:'role:45',narration:'来客求见'}},
      }
      await page.route('**/*',async r=>{
        const req=r.request(),url=new URL(req.url()),path=decodeURIComponent(url.pathname)
        if (url.hostname!=='people.invalid') return r.abort()
        if (path==='/api/chat') {
          chats.push(req.postDataJSON())
          const reply = refuse ? [{type:'refused',reason:'person_changed',text:'请重读人物'}] : [{type:'start',name:'同名'}, {type:'delta',text:'已据实回话。'}, {type:'done',meta:{mode:'rule'}}]
          return r.fulfill({contentType:'text/event-stream',body:reply.map(e=>'data: '+JSON.stringify(e)+'\n\n').join('')})
        }
        if (lag && path === '/api/roles/chancellor') {
          const request = lag
          lag = null
          request.started()
          await request.wait
          return r.fulfill({json:request.card}).catch(()=>{})
        }
        if(path.startsWith('/api/')) return r.fulfill({json:data[path] || {ok:true}})
        const key=req.isNavigationRequest()?'index.html':path.slice(1)
        if(!files.has(key))return r.abort()
        return r.fulfill({contentType:key.endsWith('.js')?'application/javascript':key.endsWith('.css')?'text/css':'text/html',body:files.get(key)})
      })
      const visit = path=>page.goto('https://people.invalid'+path,{waitUntil:'domcontentloaded'})
      const decree = page.locator('#stage-decree')
      const ready = async () => page.locator('.stage .role-caption').waitFor()
      await visit('/chat/name:同名')
      await page.getByRole('button',{name:'去名册选人'}).click()
      await page.locator('#roster-34').waitFor()
      assert.equal(await page.locator('.search').inputValue(),'同名')
      await page.locator('#roster-34').click()
      await ready()
      await page.locator('.quick-prompts summary').click()
      await page.getByRole('button',{name:'如今师从何人？'}).click()
      assert.equal(await decree.inputValue(),'如今师从何人？')
      assert.equal(chats.length,0)
      await page.locator('.stage .send').click()
      await page.locator('.stage .status.done').waitFor()
      assert.equal(chats[0].role,'role:34')
      assert.equal(chats[0].expected_person_id,34)
      assert.equal(chats[0].scene,'study')
      await decree.fill('尚未传旨')
      data['/api/roles/role:34'] = {...data['/api/roles/role:34'],title:'太子',save_rev:2,profile:{teacher:'孙先生',training:3}}
      await update(2)
      await page.locator('.role-caption').filter({hasText:'太子'}).waitFor()
      await page.locator('.profile-dossier summary').click()
      assert.match(await page.locator('.profile-sheet').innerText(),/孙先生/)
      await page.locator('.profile-sheet').press('Escape')
      assert.equal(await page.locator('.profile-dossier[open]').count(),0)
      assert.match(await page.locator('.history').textContent(),/已据实回话/)
      assert.equal(await decree.inputValue(),'尚未传旨')
      await decree.fill('')
      await page.locator('.return-link').click()
      await page.locator('#roster-34:focus').waitFor()
      await visit('/chat/shiguan?from=zongren&slot=sample&child=34&panel=lichu')
      await ready()
      await page.locator('.quick-prompts summary').click()
      await page.getByRole('button',{name:'宗人府礼单有哪些？'}).waitFor()
      assert.match(await page.locator('.return-link').getAttribute('href'),/zongren.*child=34.*panel=lichu/)
      await visit('/garden')
      await page.locator('.enc-chip.role').click()
      await ready()
      assert.match(await decree.inputValue(),/核对来历/)
      await page.locator('.stage .send').click()
      await page.locator('.stage .status.done').waitFor()
      assert.equal(chats[1].role,'role:45')
      assert.equal(chats[1].task,entry.task)
      await visit('/chat/role:34?slot=former&from=roster&say=旧档事由')
      await page.locator('.feedback').filter({hasText:'存档已切换'}).waitFor()
      assert.equal(await page.locator('.stage .send').isDisabled(),true)
      assert.equal(await decree.inputValue(),'')
      assert.equal(chats.length,2)
      data['/api/roles/chancellor'].save_rev = 2
      await visit('/chat/chancellor?say=给原任的口谕')
      await ready()
      assert.equal(await decree.inputValue(),'给原任的口谕')
      await page.waitForURL(url => !url.searchParams.has('say'))
      await decree.fill('原任草稿')
      await page.reload({waitUntil:'domcontentloaded'})
      await ready()
      assert.equal(await decree.inputValue(),'原任草稿')
      const delayCard = (rev) => {
        const start = Promise.withResolvers(), end = Promise.withResolvers()
        lag = {started:start.resolve, wait:end.promise, card:{...data['/api/roles/chancellor'],save_rev:rev,role_name:'迟到的人物卡'}}
        return {started:start.promise,finish:end.resolve}
      }
      const delayed = delayCard(3)
      await update(3)
      await delayed.started
      data['/api/roles/chancellor'] = {role_name:'新任',office:'丞相',id:12,save_slot:'sample',save_rev:4}
      await update(4)
      const caption = page.locator('.role-caption strong').first()
      await caption.filter({hasText:'新任'}).waitFor()
      delayed.finish()
      await page.locator('.stage .feedback').filter({hasText:'人选已变'}).waitFor()
      assert.equal(await decree.inputValue(),'')
      assert.equal(await page.locator('.stage .send').isDisabled(),true)
      await decree.fill('只给新任')
      refuse = true
      data['/api/roles/chancellor'] = {role_name:'再任',office:'丞相',id:7,save_slot:'sample',save_rev:5}
      await page.locator('.stage .send').click()
      await caption.filter({hasText:'再任'}).waitFor()
      assert.equal(chats.at(-1).expected_person_id,12)
      assert.equal(chats.at(-1).expected_rev,4)
      assert.equal(await decree.inputValue(),'原任草稿')
      const oldSlot = delayCard(6)
      await update(6)
      await oldSlot.started
      data['/api/roles/chancellor'] = {role_name:'异档阁臣',office:'丞相',id:7,save_slot:'second',save_rev:1}
      await update(1,'second')
      await caption.filter({hasText:'异档阁臣'}).waitFor()
      oldSlot.finish()
      assert.equal(await decree.inputValue(),'')
      assert.equal(chats.length,3)
      assert.equal(await caption.innerText(),'异档阁臣')
      for (const origin of ['hunting','fishing','palace-notes','baique','heique']) {
        await visit('/chat/shiguan?from=' + origin)
        await ready()
        assert.equal(await page.locator('.return-link').getAttribute('href'), '/' + origin)
        if (['hunting','fishing'].includes(origin)) assert.equal(await page.locator('.scene-select select').inputValue(),origin)
      }
      assert.deepEqual(errors,[])
      await page.close()
    })
  } finally { await browser.close() }
})
