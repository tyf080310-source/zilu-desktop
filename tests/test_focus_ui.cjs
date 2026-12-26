// Run with Node.js, playwright-core and Edge. Only in-memory data and a fake bridge.
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright-core');

async function check(browser) {
  const page = await browser.newPage({viewport: {width:784, height:552}, reducedMotion:'reduce'});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.setDefaultTimeout(4000);
  const click = sel => page.locator(sel).first().click();
  await page.goto(pathToFileURL(path.resolve(__dirname, '../ui/index.html')).href);
  assert.deepEqual(await page.locator('.dock-item span').allTextContents(), ['专注','方案','专注桌面']);
  assert.deepEqual(await page.locator('.hero-links button span').allTextContents(), ['常用标签','AI 防分心']);
  assert.equal(await page.locator('#settings-btn, #settings-pop, #motion-toggle').count(), 0);
  assert.equal(await page.locator('.top-actions button').count(), 2);
  assert.equal(await page.locator('#brand-logo').getAttribute('src'), './umbrella.svg');
  assert.equal(await page.locator('#pwd-quick-btn svg rect').count(), 1);
  assert.equal(await page.evaluate(() => artState().reduced), true);
  await page.emulateMedia({reducedMotion:'no-preference'});
  assert.equal(await page.evaluate(() => artState().reduced), false);
  await page.emulateMedia({reducedMotion:'reduce'});
  await click('#pwd-quick-btn');
  assert.equal(await page.locator('.modal-title').innerText(), '设置密码');
  assert.match(await page.locator('#pw-note').innerText(), /退出自律/);
  assert.equal(await page.locator('#pw-old').count(), 0);
  await click('[data-close]');
  await page.evaluate(() => { S.hasPassword = true; renderChrome(); });
  await click('#pwd-quick-btn');
  assert.equal(await page.locator('.modal-title').innerText(), '更改密码');
  assert.ok(await page.locator('#pw-old').isVisible());
  await click('[data-close]');
  await page.evaluate(() => { S.hasPassword = false; renderChrome(); });
  await click('#theme-toggle');
  assert.equal(await page.locator('html').getAttribute('data-theme'),'dark');
  await click('#theme-toggle');
  assert.equal(await page.locator('#prev-choice').count(),0);
  await click('#scheme-name');
  assert.equal(await page.locator('#add-entry').isVisible(), true);
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('#add-entry').isVisible(), false);
  await page.evaluate(() => {
    S.countdowns.push({index:1, name:'建模跟练', minutes:60, method:'只计时', quiet:''},
                      {index:2, name:'自由学习', minutes:0, method:'只计时', quiet:''});
    S.guards = {avoid_wait:true, read_limit:false, ask_limit:false};
    S.aiLimitMinutes = 1;
    renderView();
  });
  assert.equal(await page.locator('.ring-arrow, .ring-dots, #prev-choice, #next-choice, [data-pick]').count(),0);
  await page.locator('#scheme-name').focus();
  await page.keyboard.press('ArrowRight');
  assert.equal(await page.locator('#scheme-name span').innerText(), '建模跟练');
  await click('#scheme-name');
  assert.deepEqual(await page.locator('[data-choice] small').allTextContents(), ['45 分钟','60 分钟','不限时']);
  await click('#add-entry');
  assert.equal(await page.locator('.modal-title').innerText(), '添加倒计时');
  await click('[data-close]');
  await click('#scheme-name');
  await click('[data-choice="2"]');
  assert.equal(await page.locator('.hero-time').innerText(),'不限时');
  await page.keyboard.press('ArrowLeft');
  assert.equal(await page.locator('#scheme-name span').innerText(), '建模跟练');
  await click('.hero-time');
  assert.equal(await page.locator('.modal-title').innerText(), '编辑倒计时');
  await click('[data-close]');
  await click('[data-nav="study"]');
  assert.equal(await page.locator('details[open]').count(),0);
  assert.equal(await page.locator('.setup, [data-layout-mode], #scan-layout-btn').count(),0);
  assert.deepEqual(await page.locator('.desk-section summary > span:first-of-type').allInnerTexts(),
    ['AI 工具', '防分心规则', '自动切回与提醒']);
  assert.equal(await page.locator('#desk-pins span').innerText(),'常用标签');
  await page.evaluate(() => {
    let open = false;
    window.deskCalls = [];
    window.pywebview = {api:{
      open_curtain: async () => { window.deskCalls.push('open'); open=true; return {ok:true}; },
      close_curtain: async () => { window.deskCalls.push('close'); open=false; return {ok:true}; },
      get_state: async () => ({ ...S, curtainOpen:open }),
    }};
  });
  await click('#manual-link-btn:has-text("进入专注桌面")');
  await click('#manual-link-btn:has-text("退出专注桌面")');
  await page.locator('#manual-link-btn:has-text("进入专注桌面")').waitFor();
  assert.deepEqual(await page.evaluate(() => window.deskCalls),['open','close']);
  await page.evaluate(() => { delete window.pywebview; });
  assert.ok(await page.evaluate(() => document.querySelector('.advanced').getBoundingClientRect().bottom <
                                      document.querySelector('#nav-list').getBoundingClientRect().top));
  await click('.targets summary');
  await click('[data-ai-id="hermes"]');
  assert.equal(await page.locator('.targets[open] [data-ai-id="hermes"]').getAttribute('aria-pressed'),'true');
  await click('.rules summary');
  await click('[data-guard="read_limit"]');
  assert.equal(await page.locator('.rules .desk-value').innerText(),'已开 2 项');
  assert.ok(await page.locator('[data-limit="read_minutes"]').isVisible());
  await click('.advanced summary');
  await click('#ai-inc');
  assert.equal(await page.locator('.advanced .desk-value').innerText(),'无输出 2 分钟');
  await click('[data-option="ai_return"]');
  assert.equal(await page.locator('[data-option="ai_return"]').getAttribute('aria-checked'),'false');
  assert.equal(await page.locator('details[open]').count(),1);
  await click('#toggle-ai-btn');
  await click('[data-nav="home"]');
  assert.equal(await page.locator('#ai-direct').getAttribute('aria-pressed'),'true');
  await click('[data-lock-mode="schedule"]');
  await click('#ai-direct');
  assert.equal(await page.locator('#ai-direct').getAttribute('aria-pressed'),'false');
  await click('[data-lock-mode="countdown"]');
  await page.evaluate(() => {
    window.calls=[];
    window.pywebview={api:{
      start_countdown: async index => {
        calls.push(['start', index]);
        await new Promise(r=>setTimeout(r,50));
        return {ok:true, message:'模拟开始', state:{...S, running:true, activeIndex:index,
          durationMinutes:60, remainingSeconds:3600, curtainOpen:true}};
      },
      stop_countdown: async () => {
        calls.push(['stop']);
        return {ok:true, message:'模拟结束', state:{...S,running:false,curtainOpen:false}};
      }
    }};
  });
  await page.evaluate(() => Promise.all([handleToggleFocus(1),handleToggleFocus(1)]));
  assert.equal(await page.locator('#live-clock').innerText(), '60:00');
  assert.equal(await page.locator('#add-entry').count(),0);
  await click('[data-run]');
  await page.locator('#scheme-name').waitFor();
  assert.deepEqual(await page.evaluate(()=>window.calls), [['start',1],['stop']]);
  assert.deepEqual(errors,[]);
  console.log('PASS focus UI, countdown selection, study settings and mocked timer bridge');
}

(async () => {
  const browser = await chromium.launch({channel:'msedge',headless:true});
  try { await check(browser); } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode=1; });
