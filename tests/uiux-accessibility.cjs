const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright');
const base='http://127.0.0.1:8877';
const out=path.resolve(__dirname,'../docs/uiux');
const checks=[];
async function scenario(name){assert((await fetch(base+'/__fixture',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({scenario:name})})).ok);}
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
function luminance(hex){const rgb=hex.replace('#','').match(/../g).map(n=>parseInt(n,16)/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);return rgb[0]*.2126+rgb[1]*.7152+rgb[2]*.0722;}
function contrast(a,b){const values=[luminance(a),luminance(b)].sort((x,y)=>y-x);return (values[0]+.05)/(values[1]+.05);}
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
 const context=await browser.newContext({viewport:{width:390,height:844},hasTouch:true,isMobile:true});
 const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 const ready=()=>page.waitForFunction(()=>document.getElementById('dashboard-status').textContent==='Dashboard connected');
 await scenario('demo');await page.goto(base+'/?mode=demo');await ready();
 await page.locator('#start-button').click();await page.waitForFunction(()=>document.getElementById('pause-button').textContent==='Pause new buys');
 await page.locator('#pause-button').click();await page.waitForFunction(()=>document.getElementById('pause-button').textContent==='Resume new buys');
 await page.locator('#pause-button').click();await page.waitForFunction(()=>document.getElementById('pause-button').textContent==='Pause new buys');
 await page.locator('#more-actions summary').click();await page.locator('#stop-button').click();assert.match(await page.locator('#confirm-copy').innerText(),/Holdings remain.*protective exits/);
 await page.keyboard.press('Escape');await page.waitForFunction(()=>document.activeElement===document.querySelector('#more-actions summary'));
 await page.locator('#more-actions summary').click();await page.locator('#stop-button').click();await page.locator('#confirm-continue').click();await page.waitForFunction(()=>document.getElementById('start-button').textContent==='Start Demo bot');
 checks.push('Fake Demo start/pause/resume/stop, Stop warning, Escape and focus restoration');
 await page.locator('.nav-item[data-view="settings"]').click();await page.locator('[name="max_order_usdt"]').fill('18');
 await page.setViewportSize({width:390,height:500});await page.locator('#save-settings').click();assert.equal(await page.locator('.execution-bar').isVisible(),false);const dialog=await page.locator('#confirm-dialog').boundingBox();assert(dialog.height<=476&&dialog.y>=0&&dialog.y+dialog.height<=500);
 await page.locator('#confirm-continue').scrollIntoViewIfNeeded();const confirm=await page.locator('#confirm-continue').boundingBox();assert(confirm.y>=0&&confirm.y+confirm.height<=500);
 await page.screenshot({path:path.join(out,'mobile-confirmation-390x500.png')});
 for(let i=0;i<8;i++){await page.keyboard.press('Tab');assert.equal(await page.evaluate(()=>document.activeElement.closest('dialog')?.id),'confirm-dialog');}
 await page.keyboard.press('Escape');await page.locator('#reset-settings').click();await page.locator('#confirm-continue').click();checks.push('Reduced-height confirmation remains scrollable; controls reachable, modal focus contained, action bar hidden');
 await page.setViewportSize({width:390,height:844});
 await page.screenshot({path:path.join(out,'mobile-settings-editable-390.png'),fullPage:true});
 for(const view of ['overview','trades','strategy','settings']){
  await page.locator(`.nav-item[data-view="${view}"]`).click();
  assert.equal(await page.locator(`.nav-item[data-view="${view}"]`).getAttribute('aria-current'),'page');
  const bad=await page.evaluate(()=>[...document.querySelectorAll('button,select,summary,input:not([type=checkbox])')].filter(el=>el.getClientRects().length&&getComputedStyle(el).visibility!=='hidden'&&!el.closest('[hidden]')).filter(el=>{const r=el.getBoundingClientRect();return r.width<44||r.height<44}).map(el=>({id:el.id,text:el.textContent,width:el.getBoundingClientRect().width,height:el.getBoundingClientRect().height})));
  assert.deepEqual(bad,[],`${view} targets`);
 }
 const fonts=await page.locator('#settings-form input:not([type=checkbox])').evaluateAll(inputs=>inputs.map(el=>getComputedStyle(el).fontSize));assert(fonts.every(size=>parseFloat(size)>=16));checks.push('Visible controls at least 44×44 CSS px; inputs 16 px; active destination announced');
 const tokens=await page.evaluate(()=>Object.fromEntries(['--bg','--panel','--text','--muted','--green','--danger','--yellow'].map(name=>[name,getComputedStyle(document.documentElement).getPropertyValue(name).trim()])));
 const ratios=[];for(const foreground of ['--text','--muted','--green','--danger','--yellow'])for(const background of ['--bg','--panel']){const ratio=contrast(tokens[foreground],tokens[background]);assert(ratio>=4.5);ratios.push({foreground,background,ratio:Number(ratio.toFixed(2))});}
 const buttonBorder=contrast('#607866','#172019');assert(buttonBorder>=3);ratios.push({foreground:'control border #607866',background:'#172019',ratio:Number(buttonBorder.toFixed(2))});checks.push('Measured text token contrast >=4.5:1; interactive border contrast >=3:1');
 // Simulated lifecycle events cover GET reconciliation; physical lock/unlock is still pending.
 await scenario('paper');await page.goto(base+'/');await ready();const before=(await (await fetch(base+'/__calls')).json()).length;
 await page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});document.dispatchEvent(new Event('visibilitychange'));});
 assert.equal(await page.locator('#pause-button').isDisabled(),true);
 await page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>false});document.dispatchEvent(new Event('visibilitychange'));});await ready();
 await page.evaluate(()=>window.dispatchEvent(new Event('pageshow')));await ready();assert.equal((await (await fetch(base+'/__calls')).json()).length,before);checks.push('Simulated hidden/foreground/pageshow reconcile using GET only; hidden controls lock');
 let concurrent=0,maxConcurrent=0,count=0;
 await page.route('**/api/status?*',async route=>{count++;concurrent++;maxConcurrent=Math.max(maxConcurrent,concurrent);await wait(4500);await route.continue();concurrent--;});
 await page.locator('#retry-button').evaluate(el=>el.click());await wait(5500);assert.equal(maxConcurrent,1);assert.equal(count,1);await page.unroute('**/api/status?*');checks.push('Slow status requests do not overlap');
 await page.route('**/api/status?*',async route=>{const response=await route.fetch(),data=await response.json();data.state.heartbeat=data.server_time-120;data.state.market_data.fresh=false;data.state.market_data.quote_age_seconds=120;await route.fulfill({response,json:data});});await page.locator('#retry-button').evaluate(el=>el.click());await page.locator('#engine-status').filter({hasText:'heartbeat delayed'}).waitFor();assert.match(await page.locator('#freshness-summary').innerText(),/quotes stale/);await page.unroute('**/api/status?*');checks.push('Fresh dashboard reachability remains distinct from delayed engine heartbeat and stale quotes');
 // Actual touch coordinates inspect an available historical point.
 await page.locator('[data-interval="900"]').click();await page.waitForFunction(()=>document.getElementById('chart-readout').textContent.includes('Latest'));await page.locator('#price-chart').scrollIntoViewIfNeeded();const r=await page.locator('#price-chart').boundingBox();await page.touchscreen.tap(r.x+70,r.y+50);assert.match(await page.locator('#chart-readout').innerText(),/Inspecting/);checks.push('Touch tap inspects actual fixture points');
 // Cached backend version must fail closed without changing the bot.
 await page.route('**/api/status?*',async route=>{const response=await route.fetch();const data=await response.json();delete data.control_context_required;delete data.edit_eligibility;await route.fulfill({response,json:data});});await page.locator('#retry-button').evaluate(el=>el.click());await page.locator('#error-banner').filter({hasText:'backend update pending'}).waitFor();assert.equal(await page.locator('#pause-button').isDisabled(),true);await page.unroute('**/api/status?*');checks.push('Older running backend locks controls and explains safe restart requirement');
 assert.deepEqual(errors,[]);
 fs.writeFileSync(path.join(out,'accessibility-results.json'),JSON.stringify({browser:'Microsoft Edge / Chromium emulation',checks,contrast:ratios,limitations:['Not an automated WCAG certification','Physical iPhone Safari, VoiceOver, native keyboard, touch drag/vertical scroll and safe areas require device verification']},null,2));
 console.log(checks.join('\n'));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
