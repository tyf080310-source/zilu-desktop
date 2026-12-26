// Headless only. Both the search window and the optional preview shelf use fake data.
const assert = require('node:assert/strict');
const { chromium } = require('playwright-core');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

async function preview(page, folder) {
  // The Windows host places a second WebView on the last 48 pixels of the screen.
  const shelf = await page.evaluateHandle(() => {
    const frame = document.createElement('iframe');
    frame.style.cssText = 'position:fixed;inset:auto 0 0;width:100%;height:48px;border:0;z-index:30';
    frame.src = './shelf.html';
    document.body.append(frame);
    return frame;
  });
  const frame = await shelf.asElement().contentFrame();
  await frame.waitForSelector('#search');
  await frame.evaluate(() => {
    window.shelfState = {required:true,ai:false,searching:true,lockable:0,tabs:[]};
    window.pywebview = {api:{async shelf() { return structuredClone(shelfState); }}};
    dispatchEvent(new Event('pywebviewready'));
  });
  await frame.waitForSelector('#exit');
  const capture = name => page.screenshot({path:path.resolve(folder,name),animations:'disabled'});
  await capture('workspace-search.png');
  await frame.evaluate(async () => {
    Object.assign(shelfState,{ai:true,locked:true,lockCount:2,tabs:[
      {id:'b',title:'哔哩哔哩',opened:true,locked:true},
      {id:'n',title:'Notion',opened:true,locked:true},
      {id:'g',title:'ChatGPT',opened:true,status:'已回复'},
    ]});
    await refresh();
  });
  await capture('workspace-tabs.png');
  await shelf.evaluate(frame => frame.remove());
}

async function check(browser) {
  const page = await browser.newPage({viewport:{width:1180,height:720}});
  const errors = [];
  page.on('pageerror',e => errors.push(e.message));
  page.on('console',m => { if (m.type()==='error') errors.push(m.text()); });
  page.setDefaultTimeout(3500);
  const input = page.locator('#search-input');
  const rows = page.locator('.result-row');
  const exit = page.locator('#exit-btn');
  const escape = () => page.keyboard.press('Escape');
  const waitCleared = () => page.waitForFunction(() => !document.querySelector('#search-input').value);
  await page.goto(pathToFileURL(path.resolve(__dirname,'../ui/workspace.html')).href);
  assert.equal(await exit.isVisible(),false);
  await input.fill('VS Code');
  assert.equal(await rows.count(),0);
  await escape();
  await waitCleared();
  await page.evaluate(() => {
    const st = window.testState = {required:true,running:true,time:'14:30',date:'1月1日',weekday:'周五',
      countdown:'24:58',policy:'白名单',searching:true,reset:0};
    const calls = window.calls = [];
    window.pywebview = {api:{
      async clock_state() { return structuredClone(st); },
      async typing() {},
      async close() { calls.push(['close']); },
      async show_search() { calls.push(['search']); st.reset++; st.searching=true; },
      async add(item) { calls.push(['add',item.title]); return {ok:true,message:'已添加'}; },
      async launch(item) { calls.push(['launch',item.title]); st.searching=false; return {ok:true}; },
      async search(q) {
        calls.push(['query',q]);
        if (q==='delay') await new Promise(r => { window.resume=r; });
        return {items:[{kind:'应用',title:q},{kind:'网站',title:q+'.org'}],hint:'↵ 打开'};
      }
    }};
    dispatchEvent(new Event('pywebviewready'));
  });
  await page.waitForFunction(() => document.querySelector('#hero-clock').textContent==='24:58');
  assert.equal(await exit.isVisible(),false);
  assert.equal(await page.locator('#results-drawer').isVisible(),false);
  assert.deepEqual(await page.evaluate(() => calls),[]);
  if (process.argv[2]) await preview(page,process.argv[2]);

  await input.fill('旧结果');
  await rows.first().waitFor();
  await input.fill('delay');
  assert.equal(await page.locator('#results-list').evaluate(list => list.inert),true);
  await input.press('Enter');
  assert.equal(await page.evaluate(() => calls.some(c => c[0]==='launch')),false);
  await escape();
  await waitCleared();
  await page.evaluate(() => resume());
  assert.equal(await rows.count(),0);
  await input.fill('Notion');
  await rows.first().waitFor();
  assert.equal(await page.locator('.pin-result').count(),0);
  await input.press('ArrowDown');
  await input.press('Enter');
  await input.waitFor({state:'hidden'});
  await escape();
  await input.waitFor();
  await waitCleared();
  assert.deepEqual(await page.evaluate(() => calls.slice(-2)),[['launch','Notion.org'],['search']]);
  await input.fill('微信');
  await rows.first().click();
  await input.waitFor({state:'hidden'});
  await escape();
  await input.waitFor();
  assert.deepEqual(await page.evaluate(() => calls.slice(-2)),[['launch','微信'],['search']]);

  // A live schedule may have no countdown. It must still require an explicit end.
  await page.evaluate(async () => { testState.running=false; await updateClock(); });
  assert.equal(await exit.isVisible(),false);
  await escape();
  assert.equal(await page.evaluate(() => calls.some(c => c[0]==='close')),false);
  await page.evaluate(async () => { testState.required=false; await updateClock(); });
  assert.equal(await exit.isVisible(),true);
  await input.fill('记事本');
  await page.locator('.pin-result').first().click();
  await escape();
  await exit.click();
  assert.deepEqual(await page.evaluate(() => calls.slice(-3)),[['add','记事本'],['close'],['close']]);

  // Pressing Esc as a scheduled session begins must not send a stale close request.
  await page.evaluate(() => {
    calls.length=0;
    testState.required=true;
    dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));
  });
  await waitCleared();
  await exit.waitFor({state:'hidden'});
  assert.deepEqual(await page.evaluate(() => calls),[]);
  assert.deepEqual(errors,[]);
  console.log('PASS: empty search, delayed results, website and app launch, countdown, schedule, manual mode and Esc.');
}
(async () => {
  const browser = await chromium.launch({channel:'msedge',headless:true});
  try { await check(browser); } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode=1; });
