// Headless Edge only, with a simulated pywebview bridge. No Windows controls.
const assert=require('node:assert/strict');
const { chromium }=require('playwright-core');
const path=require('node:path');
const { pathToFileURL }=require('node:url');

async function check(browser) {
  const page=await browser.newPage({viewport:{width:980,height:48}, reducedMotion:'reduce'});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('console',m=>{if(m.type()==='error')errors.push(m.text());});
  page.setDefaultTimeout(3500);
  const by=selector=>page.locator(selector);
  const click=sel=>by(sel).click();
  const status=async(count,pressed)=>{
    await page.waitForFunction(({count,pressed})=>
      document.querySelector('#lock-count').textContent===count &&
      document.querySelector('#lock').getAttribute('aria-pressed')===pressed &&
      !document.querySelector('#lock').disabled,{count,pressed:String(pressed)});
  };
  await page.goto(pathToFileURL(path.resolve(__dirname,'../ui/shelf.html')).href);
  assert.equal(await by('#exit').isVisible(),false);
  // The bottom right must never be empty, even before the bridge is ready.
  for(const selector of ['#network','#volume']){
    assert.equal(await by(selector).isVisible(),true);
    assert.ok(await by(selector+' path').first().evaluate(path=>path.getTotalLength()>10));
  }
  assert.match(await by('#clock').innerText(),/^\d{2}:\d{2}$/);
  await click('#network');
  assert.equal(await by('#feedback').innerText(),'请按 Win + A 打开快速设置');
  await page.evaluate(()=>{
    const s=window.testState={required:false,ai:false,message:'',note:'',locked:false,lockCount:0,lockable:0,searching:true,tabs:[]};
    const calls=window.calls=[];
    window.pywebview={api:{
      async shelf(){return structuredClone(s);},
      async quick_settings(kind){calls.push(['quick',kind]);return {ok:!window.failQuick};},
      async set_layout_lock(value){
        calls.push(['lock',value]);
        if(window.rejectNext){window.rejectNext=false;return {ok:false,error:'窗口已关闭'};}
        if(window.delayNext){window.delayNext=false;await new Promise(r=>setTimeout(r,140));}
        s.locked=value;
        s.lockCount=value?s.lockable:0;
        s.tabs.forEach(t=>t.locked=value&&t.opened);
        return {ok:true};
      },
      async recall_layout(){calls.push(['recall']);s.searching=false;s.lockable=s.lockCount;return {ok:true};},
      async toggle_ai(){s.ai=!s.ai;calls.push(['ai',s.ai]);return {active:s.ai};},
      async search(){calls.push(['search']);s.searching=true;s.lockable=0;},
      async close(){
        calls.push(['exit']);
        if(s.required) return new Promise(r=>{ window.cancelEnd=()=>r({ok:false,cancelled:true}); });
      },
      async remove(id){calls.push(['remove',id]);return {ok:true};},
      async activate(id){calls.push(['activate',id]);return {ok:true};}
    }};
    dispatchEvent(new Event('pywebviewready'));
  });
  await status('',false);
  assert.equal(await by('#exit').innerText(),'返回桌面');
  await click('#lock');
  assert.match(await by('#feedback').innerText(),/先打开/);
  assert.deepEqual(await page.evaluate(()=>window.calls),[]);
  await page.evaluate(async()=>{
    testState.tabs=[
      {id:'b',title:'哔哩哔哩',opened:true,active:false},
      {id:'n',title:'Notion',opened:true,active:true},
      {id:'g',title:'ChatGPT',opened:false,pin:true},
    ];
    testState.lockable=2;
    testState.searching=false;
    window.rejectNext=true;
    await refresh();
  });
  await click('#lock');
  await status('2',false);
  assert.equal(await by('#feedback').innerText(),'窗口已关闭');
  await page.evaluate(()=>{
    window.delayNext=true;
    document.querySelector('#lock').click();
    document.querySelector('#lock').click();
  });
  await status('2',true);
  assert.equal(await by('#lock-name').innerText(),'解锁');
  assert.equal(await by('.tab.locked').count(),2);
  assert.match(await by('.tab.locked .name').first().getAttribute('aria-label'),/已锁定/);
  assert.equal(await by('#recall').getAttribute('aria-label'),'回到布局');
  assert.deepEqual(await page.evaluate(()=>window.calls),[['lock',true],['lock',true]]);
  await by('#feedback').waitFor({state:'hidden'});
  if(process.argv[2]) {
    await page.mouse.move(0,0);
    await page.screenshot({animations:'disabled',path:path.resolve(process.argv[2])});
  }
  await click('#search');
  await page.evaluate(()=>refresh());
  assert.equal(await by('#recall').isVisible(),true);
  await click('#recall');
  await page.waitForFunction(()=>!testState.searching);
  await click('#ai');
  await page.waitForFunction(()=>document.querySelector('#ai').classList.contains('on'));
  await by('.tab .name').first().click();
  await by('.tab .remove').last().click();
  await page.evaluate(async()=>{
    testState.tabs[0].status='回答中';
    testState.tabs[0].progress=45;
    testState.message='收到新回复';
    for(let i=0;i<12;i++)testState.tabs.push({id:'extra'+i,title:'附加学习窗口 '+i,opened:false});
    await refresh();
  });
  assert.equal(await by('.tab.locked .meter').first().evaluate(el=>el.style.width),'45%');
  assert.equal(await by('.tab.locked .mark').first().isVisible(),true);
  for (const width of [980,784,680,520,420,360,320,980]){
    await page.setViewportSize({width,height:48});
    await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
    const debug=await page.evaluate(()=>{
      const visible=['#search','#lock','#recall','#ai','#exit'].every(sel=>{
        const el=document.querySelector(sel);
        const b=el.getBoundingClientRect();
        return b.left>=0&&b.right<=innerWidth&&b.height>0&&b.bottom<=innerHeight&&el.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2));
      });
      return {visible,tabWidth:document.querySelector('#tabs').clientWidth};
    });
    assert.ok(debug.visible && debug.tabWidth>=38,JSON.stringify({width,...debug}));
  }
  assert.equal(await by('#next').isVisible(),true);
  await click('#next');
  await page.waitForFunction(()=>document.querySelector('#tabs').scrollLeft>0);
  await click('#lock');
  await status('2',false);
  assert.equal(await by('.tab.locked').count(),0);
  assert.equal(await by('#recall').isVisible(),false);
  await click('#exit');
  assert.deepEqual(await page.evaluate(()=>window.calls.slice(2)),
    [['search'],['recall'],['ai',true],['activate','b'],['remove','g'],['lock',false],['exit']]);
  await page.keyboard.press('Escape');
  await page.waitForFunction(()=>calls.length===10);
  assert.deepEqual(await page.evaluate(()=>calls.at(-1)),['exit']);

  // A schedule can take effect while the shelf still displays the previous mode.
  await page.evaluate(()=>{
    calls.length=0;
    testState.required=true;
    dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));
  });
  await page.waitForFunction(()=>calls.length===1);
  assert.deepEqual(await page.evaluate(()=>calls),[['search']]);
  await page.evaluate(async()=>{
    Object.assign(testState,{tabs:[],message:'',ai:false});
    await refresh();
  });
  assert.equal(await by('#exit').innerText(),'结束专注');
  assert.equal(await by('#search').innerText(),'搜索');
  assert.equal(await by('#tabs').innerText(),'');
  await page.evaluate(async()=>{
    testState.tabs=[
      {id:'b',title:'哔哩哔哩',opened:false,pin:true},
      {id:'n',title:'Notion',opened:true,locked:true},
      {id:'g',title:'ChatGPT',opened:true,status:'已回复'},
    ];
    Object.assign(testState,{ai:true,locked:true,lockCount:1});
    await refresh();
  });
  assert.deepEqual(await by('.tab .name .t').allTextContents(),['哔哩哔哩','Notion','ChatGPT']);
  assert.doesNotMatch(await by('.tab .remove').first().getAttribute('title'),/取消固定/);
  assert.equal(await by('#recall').isVisible(),true);
  assert.equal(await by('.tab[data-state="已回复"] .mark').isVisible(),true);
  await by('.tab .name').first().click();
  await page.keyboard.press('Escape');
  await click('#exit');
  assert.equal(await by('#exit').isDisabled(),true);
  await page.evaluate(()=>{document.querySelector('#exit').click();cancelEnd();});
  assert.equal(await by('#exit').isEnabled(),true);
  assert.equal(await by('#exit').innerText(),'结束专注');
  assert.deepEqual(await page.evaluate(()=>calls),[['search'],['activate','b'],['search'],['exit']]);

  // A status update must render even if the tabs have not changed.
  assert.equal(await by('#system-status').isVisible(),true);
  await page.setViewportSize({width:1600,height:48});
  await page.evaluate(async()=>{
    calls.length=0;
    testState.systemStatus={network:'wifi',volume:'muted',battery:83,clock:'09:10'};
    await refresh();
  });
  assert.match(await by('#network').getAttribute('aria-label'),/Wi-Fi/);
  assert.match(await by('#volume').getAttribute('aria-label'),/已静音/);
  assert.equal(await by('#battery').innerText(),'83%');
  assert.equal(await by('#clock').innerText(),'09:10');
  await click('#network');
  await click('#volume');
  assert.deepEqual(await page.evaluate(()=>calls),[['quick','network'],['quick','volume']]);
  assert.equal(await by('#feedback').isVisible(),false);
  await page.evaluate(async()=>{
    Object.assign(testState.systemStatus,{network:'wired',volume:'high',battery:null,clock:'09:11'});
    await refresh();
    window.failQuick=true;
  });
  assert.match(await by('#network').getAttribute('aria-label'),/有线/);
  assert.match(await by('#volume').getAttribute('aria-label'),/较高/);
  assert.equal(await by('#battery').isVisible(),false);
  assert.equal(await by('#clock').innerText(),'09:11');
  await click('#volume');
  assert.equal(await by('#feedback').innerText(),'请按 Win + A 打开快速设置');

  await page.evaluate(async()=>{
    document.querySelector('#feedback').hidden=true;
    Object.assign(testState.systemStatus,{network:'offline',volume:'low',battery:100});
    testState.message='收到新回复';
    testState.lockCount=12;
    await refresh();
  });
  assert.equal(await by('#system-status').isVisible(),true);
  assert.ok(await by('.dock').evaluate(el=>{
    const b=el.getBoundingClientRect();
    return Math.abs((b.left+b.right-innerWidth)/2)<1;
  }));
  await page.evaluate(async()=>{
    for(let i=0;i<12;i++)testState.tabs.push({id:'s'+i,title:'学习窗口 '+i});
    await refresh();
  });
  const widths=[320,360,361,390,391,420,440,441,505,506,520,540,541,640,641,750,751,760,784,850,851,980,1024,1025,1600];
  for(const width of widths){
    await page.setViewportSize({width,height:48});
    const debug=await page.evaluate(async()=>{
      await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
      const ids=['search','lock','recall','ai','exit','network','volume'];
      if(innerWidth>640)ids.push('clock');
      if(innerWidth>750)ids.push('battery');
      const visible=ids.every(id=>{
        const el=document.getElementById(id),b=el.getBoundingClientRect();
        return b.left>=0&&b.right<=innerWidth&&b.height>0&&b.bottom<=innerHeight&&el.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2));
      });
      const dock=document.querySelector('.dock').getBoundingClientRect();
      const system=document.querySelector('#system-status').getBoundingClientRect();
      return {visible,tabWidth:document.querySelector('#tabs').clientWidth,dockRight:dock.right,limit:system.left,rightGap:innerWidth-system.right};
    });
    assert.ok(debug.visible&&debug.tabWidth>=38&&debug.dockRight<=debug.limit&&debug.rightGap<=6,JSON.stringify({width,...debug}));
  }
  await page.evaluate(async()=>{delete testState.systemStatus;await refresh();});
  assert.equal(await by('#network').isVisible(),true);
  assert.equal(await by('#volume').isVisible(),true);
  assert.match(await by('#clock').innerText(),/^\d{2}:\d{2}$/);
  assert.deepEqual(errors,[]);
  await page.close();
  console.log('PASS: lock, unlock, recall, errors, repeated clicks, narrow screens, minimized tabs, AI, mode changes, exit, always-visible system status.');
}
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true});
  try{await check(browser);}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
