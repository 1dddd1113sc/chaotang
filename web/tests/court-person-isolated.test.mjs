// 朝堂五席：真实页面与内存接口，不接触活动存档。
import assert from 'node:assert/strict'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { build } from 'vite'
import vue from '@vitejs/plugin-vue'
import { chromium } from 'playwright-core'

test('五席换人、重名点名、草稿隔离和旧响应均由同一人物校验约束', async context => {
  const bundle = await build({ root:fileURLToPath(new URL('../',import.meta.url)), configFile:false,
    plugins:[vue()], publicDir:false, build:{write:false}, logLevel:'error' })
  const files = new Map(bundle.output.map(item => [item.fileName,item.code ?? item.source]))
  const browser = await chromium.launch({headless:true,executablePath:process.env.CHROME_EXE || chromium.executablePath()})
  try {
    for (const width of [390,1440]) await context.test(String(width),async () => {
      const page = await browser.newPage({viewport:{width,height:844},serviceWorkers:'block',reducedMotion:'reduce'})
      page.setDefaultTimeout(5000)
      const errors = [], chats = [], holds = []
      page.on('pageerror',e=>errors.push(e.message))
      let slot = 'alpha', rev = 7
      let people = {
        chancellor: {role:'chancellor',名号:'丞相',holder:'甲',id:7,slot:2,prompts:['国库几何','眼下何职空缺？']},
        bingbu: {role:'bingbu',名号:'兵部尚书',holder:'兵',id:8,slot:1,prompts:['军务近况','军费与兵额如何？']},
        shiguan: {role:'shiguan',名号:'起居注史官',holder:'史',id:5,slot:3,fixed:true,prompts:['宗人府礼单有哪些？']},
        taijian: {role:'taijian',名号:'司礼监掌印太监',holder:'副',id:12,slot:0,prompts:['今日还余几个时段']},
        yushi: {role:'yushi',名号:'御史中丞',holder:'兵',id:9,slot:4,prompts:['忠野风险如何？']},
      }
      const court = () => ({ok:true,slot,rev:people.chancellor.id, save_rev:rev,
        court:Object.values(people).map(row=>({...row,save_rev:rev,save_slot:slot}))})
      const emit = events => events.map(e=>'data:'+JSON.stringify(e)+'\n\n').join('')
      await page.route('**/*',async route=>{
        const req=route.request(), url=new URL(req.url()), path=decodeURIComponent(url.pathname)
        if(url.hostname!=='court.invalid')return route.abort()
        if(path==='/api/save/slots')return route.fulfill({json:{active:slot,slots:[{slot,rev,label:'测试朝'}]}})
        if(path==='/api/state/summary')return route.fulfill({json:{ok:true,summary:{皇帝:{year:1,month:2}}}})
        if(path==='/api/state/time')return route.fulfill({json:{ok:true,回合:1,年:1,月:2,时辰:'清晨'}})
        if(path==='/api/actions/pending')return route.fulfill({json:{ok:true,pending:false,queue:0}})
        if(path==='/api/assets/manifest')return route.fulfill({json:{portraits:{},scenes:{},mods:[]}})
        if(path==='/api/state/officials')return route.fulfill({json:{ok:true,officials:[],vacant_offices:[],followers:[],factions:[]}})
        if(path==='/api/court')return route.fulfill({json:court()})
        if(path==='/api/chat'){
          const body=req.postDataJSON(); chats.push(body)
          if(body.text==='等候旧档回复'){
            const response=await new Promise(resolve=>holds.push(resolve))
            return route.fulfill({contentType:'text/event-stream',body:emit(response)}).catch(()=>{})
          }
          if(body.role==='chancellor' && body.expected_person_id!==people.chancellor.id)
            return route.fulfill({contentType:'text/event-stream',body:emit([{type:'refused',reason:'person_changed',text:'眼前人物已更新，请重读。'},{type:'done',meta:{refused:true}}])})
          return route.fulfill({contentType:'text/event-stream',body:emit([
            {type:'start',name:body.role,title:'臣'}, {type:'delta',text:'臣谨奏。'}, {type:'done',meta:{mode:'rule'}}])})
        }
        if(path.startsWith('/api/'))return route.fulfill({json:{ok:true}})
        const key=req.isNavigationRequest()?'index.html':path.slice(1)
        if(!files.has(key))return route.abort()
        return route.fulfill({contentType:key.endsWith('.js')?'application/javascript':key.endsWith('.css')?'text/css':'text/html',body:files.get(key)})
      })
      await page.goto('https://court.invalid/court',{waitUntil:'domcontentloaded'})
      await page.locator('.cast-slot').nth(2).waitFor()
      assert.equal(await page.locator('.cast-slot').count(),5)
      await page.locator('.chips summary').click()
      await page.getByRole('button',{name:'国库几何'}).click()
      assert.equal(await page.locator('#court-prompt').inputValue(),'国库几何')
      assert.equal(chats.length,0)
      const decree = page.locator('#court-prompt')
      const submit = async text => {
        await decree.fill(text)
        await page.locator('.dialog-area button[type=submit]').click()
      }
      const refresh = () => page.evaluate(() => document.querySelector('#app').__vue_app__
        .config.globalProperties.$pinia._s.get('game-session').refresh({force:true}))
      const seat = name => page.locator('.cast-slot').filter({hasText:name})
      const notice = text => page.locator('.court-notice').filter({hasText:text}).waitFor()
      const done = () => page.locator('.agent-phase.done').waitFor()
      await decree.fill('旧丞相的口谕')
      await seat('兵部尚书').click()
      assert.equal(await decree.inputValue(),'')
      await submit('@不存在的尚书 传旨')
      await notice('未能认定')
      await submit('@兵 核对军饷')
      await notice('重名')
      assert.equal(chats.length,0)
      await submit('@丞相')
      await notice('请补全口谕')
      assert.equal(chats.length,0)
      assert.equal(await decree.inputValue(),'旧丞相的口谕')
      await seat('兵部尚书').click()
      await submit('@丞相，问国库')
      await done()
      assert.equal(chats.length,1)
      assert.equal(chats[0].text,'问国库')
      assert.equal(chats[0].expected_person_id,7)
      assert.equal(chats[0].expected_rev,7)
      await seat('起居注史官').click()
      await submit('宗人府礼单有哪些？')
      await done()
      assert.equal(chats[1].expected_person_id,undefined)
      assert.equal(chats[1].expected_rev,7)
      await seat('丞相').click()
      await decree.fill('问原任')
      people.chancellor = {...people.chancellor,holder:'乙',id:22,prompts:['有可荐之才否']}
      rev++
      await refresh()
      await seat('乙').waitFor()
      await notice('在任者已变')
      assert.equal(await decree.inputValue(),'')
      await page.locator('.chips summary').click()
      await page.getByRole('button',{name:'有可荐之才否'}).click()
      assert.equal(chats.length,2)
      people.chancellor = {...people.chancellor,holder:'甲',id:7}
      rev++
      await submit('请核实')
      await seat('甲').waitFor()
      assert.equal(await decree.inputValue(),'问原任')
      assert.equal(chats[2].expected_person_id,22)
      await submit('等候旧档回复')
      await page.locator('.agent-phase.streaming').waitFor()
      slot='beta'
      rev=1
      await refresh()
      await page.locator('#court-prompt:enabled').waitFor()
      assert.equal(await decree.inputValue(),'')
      assert.equal(holds.length,1)
      holds[0]([{type:'delta',text:'旧档回话'},{type:'done',meta:{mode:'rule'}}])
      await submit('本档问话')
      await done()
      assert.equal(chats.at(-1).slot,'beta')
      assert.equal(chats.at(-1).expected_rev,1)
      assert.doesNotMatch(await page.locator('.dialog-area').textContent(),/旧档回话/)
      assert.deepEqual(errors,[])
      await page.close()
    })
  } finally { await browser.close() }
})
