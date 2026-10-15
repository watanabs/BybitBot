'use strict';
const $ = id => document.getElementById(id);
let state=null, session='', currentView='overview', pendingConfirmation=null, confirmationOpener=null, toastTimer;
let chartView=null, chartContext='', chartTimer, chartRequest=null, chartError='', inspectedTime=null;
let connected=false, sessionFailed=false, lastSuccess=0, statusRequest=null, statusTimer, failures=0, discovered=false;
let actionBusy=false, requested=null, requestNotice='', settingsDirty=false, settingsSeeded=false, settingsConfigKey='', tradeFilter='all';
const scrollPositions={}, modes=['demo','paper','testnet','live'];
const mobileLayout=window.matchMedia('(max-width:950px)');
const overviewMetrics=document.querySelector('.metrics'),overviewGrid=document.querySelector('.main-grid');
const chartPanel=document.querySelector('.chart-panel'),riskPanel=document.querySelector('.risk-panel');
const minorMetrics=[...document.querySelectorAll('.metric.minor')];
const metricNotes=[$('allocation-note'),$('pnl-note')],metricNoteParents=metricNotes.map(note=>note.parentElement);
const activityPanel=document.querySelector('.activity-panel');
let riskAlertKey='',chartAlertKey='';
// Move the existing elements rather than duplicate prices, controls or account state.
function syncMobileLayout(){
  $('account-details').hidden=!mobileLayout.matches;
  if(mobileLayout.matches){
    $('overview-view').insertBefore(chartPanel,overviewMetrics);
    minorMetrics.forEach(metric=>$('mobile-risk-metrics').append(metric));
    metricNotes.forEach(note=>$('account-notes').append(note));
    $('account-details').append(riskPanel);
    $('overview-view').insertBefore($('chart-meta'),activityPanel);
    if(riskAlertKey)$('account-details').open=true;
  }else{
    overviewGrid.prepend(chartPanel);overviewGrid.append(riskPanel);
    minorMetrics.forEach(metric=>overviewMetrics.append(metric));
    metricNotes.forEach((note,index)=>metricNoteParents[index].append(note));
    chartPanel.append($('chart-meta'));
  }
  $('chart-meta').open=!mobileLayout.matches||!!chartError;
  requestAnimationFrame(renderCharts);
}
mobileLayout.addEventListener('change',syncMobileLayout);
const modeNames={demo:'Demo',paper:'Paper',testnet:'Testnet',live:'Live'};
const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const numeric = value => Number.isFinite(Number(value)) ? Number(value) : 0;
const money = value => new Intl.NumberFormat('en-US',{minimumFractionDigits:2,maximumFractionDigits:2}).format(numeric(value));
const price = value => new Intl.NumberFormat('en-US',{minimumFractionDigits:2,maximumFractionDigits:numeric(value)<1?12:2}).format(numeric(value))+' USDT';
const pct = value => `${new Intl.NumberFormat('en-US',{maximumFractionDigits:4}).format(numeric(value))}%`;
const setText = (id,value) => $(id).textContent=value;
const clock = value => new Date(value).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
const timestamp = value => new Date(value).toLocaleString([],{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'});
const safeStorage = (key,value) => {try {if(value===undefined)return localStorage.getItem(key);localStorage.setItem(key,value);}catch{}return null;};
const fresh = () => connected && session && !document.hidden && Date.now()-lastSuccess<10000 && state?.mode===$('mode').value;
function toast(message){clearTimeout(toastTimer);setText('toast',message);$('toast').hidden=false;toastTimer=setTimeout(()=>$('toast').hidden=true,7000);}
function loseConnection(message, forbidden=false){connected=false;sessionFailed=forbidden; if(forbidden)session='';$('connection-banner').hidden=false;setText('connection-copy',forbidden?'Session unavailable. Connect Tailscale with the allowed account, then reload this session.':`${message} Values are Last known. Actions are disabled until a fresh update.`);setText('retry-button',forbidden?'Reload session':'Retry');setText('dashboard-status','Last known · disconnected');$('dashboard-status').classList.remove('connected');updateControls();updateFreshness();}
async function readJSON(path){const abort=new AbortController(),timeout=setTimeout(()=>abort.abort(),8000);try{const response=await fetch(path,{signal:abort.signal,cache:'no-store'});const data=await response.json();if(!response.ok){const error=new Error(data.error||'Dashboard unavailable');error.forbidden=response.status===403;throw error;}return data;}finally{clearTimeout(timeout);}}
async function getSession(){const data=await readJSON('/api/session');session=data.token;sessionFailed=false;}
function acknowledged(r){if(!state || state.mode!==r.mode)return false;switch(r.path){case 'start':return state.running&&state.active_mode===r.mode;case 'stop':return !state.running;case 'pause':return state.running&&state.active_mode===r.mode&&state.entries_paused;case 'resume':return state.running&&state.active_mode===r.mode&&!state.entries_paused;case 'flatten':return state.flatten_requested;case 'research':return state.research_running || state.research_exit_code!==null;case 'pair':return state.config.symbol===r.symbol;case 'config':return Object.entries(r.changes).every(([k,v])=>k==='model_filter'?state.config[k]===v:numeric(state.config[k])===numeric(v));default:return false;}}
async function action(path,body={}){
  if(actionBusy || requested)throw new Error('A request is already awaiting confirmation.');
  if(!fresh())throw new Error('Refresh current dashboard state before acting.');
  if(!state.control_context_required)throw new Error('The dashboard backend needs a restart to enable safe controls.');
  if(['pause','resume','stop','flatten'].includes(path) && (!state.running||state.active_mode!==body.mode||body.mode!==state.mode))throw new Error('View the running bot before acting.');
  actionBusy=true;requestNotice='';requested={path,mode:state.mode,symbol:body.symbol,changes:body,at:Date.now()};updateControls();toast('Requested · waiting for server confirmation');
  const abort=new AbortController(),timeout=setTimeout(()=>abort.abort(),15000);
  try{
    const response=await fetch(`/api/${path}`,{method:'POST',headers:{'Content-Type':'application/json','X-Session-Token':session},body:JSON.stringify(body),signal:abort.signal});
    const data=await response.json();
    if(!response.ok){requested=null;const error=new Error(data.error||'Request rejected');if(response.status===403)loseConnection(error.message,true);throw error;}
    await refresh();
    return data;
  }catch(error){
    if(requested){loseConnection('Request outcome is uncertain. It will not be retried. Check state and journal before issuing another action.');requested=null;}
    else if(!sessionFailed)await refresh();
    throw error;
  }finally{clearTimeout(timeout);actionBusy=false;updateControls();}
}
function ask(title,copy,word,actionFn){if($('confirm-dialog').open||actionBusy||requested)return;confirmationOpener=document.activeElement?.id==='stop-button'?$('more-actions').querySelector('summary'):document.activeElement;pendingConfirmation={word,actionFn};setText('confirm-title',title);setText('confirm-copy',copy);$('confirm-input').value='';$('confirm-input').removeAttribute('aria-invalid');setText('confirm-error','');$('confirm-label').hidden=!word;$('confirm-label').firstChild.textContent=word?`Type ${word} to continue`:'';$('more-actions').open=false;$('confirm-dialog').showModal();}
function closeConfirm(){if($('confirm-continue').disabled)return;$('confirm-dialog').close();pendingConfirmation=null;}
function routeName(){return ({journal:'trades',research:'strategy'}[location.hash.slice(1)]||location.hash.slice(1))||'overview';}
function navigate(view){if(view===currentView)return;location.hash=view;}
function applyView(view){scrollPositions[currentView]=window.scrollY;currentView=view;for(const key of ['overview','trades','strategy','settings'])$(key+'-view').hidden=key!==view;document.querySelectorAll('.nav-item').forEach(button=>{const active=button.dataset.view===view;button.classList.toggle('selected',active);if(active)button.setAttribute('aria-current','page');else button.removeAttribute('aria-current');});const name=view[0].toUpperCase()+view.slice(1);setText('page-label',name);document.title=`Basis — ${name}`;clearTimeout(chartTimer);if(view==='overview'&&!document.hidden){refreshChart();renderCharts();}else{chartRequest?.abort();}requestAnimationFrame(()=>{window.scrollTo(0,scrollPositions[view]||0);$('main-content').focus({preventScroll:true});});}
function handleRoute(){const target=routeName();if(!['overview','trades','strategy','settings'].includes(target)){history.replaceState(null,'','#overview');applyView('overview');return;}if(currentView==='settings'&&settingsDirty&&target!=='settings'){history.replaceState(null,'','#settings');ask('Discard unsaved settings?','Your entered values have not been saved. Discard them before leaving Settings.','',async()=>{settingsDirty=false;populateSettings(true);location.hash=target;});return;}applyView(target);}
function changeMode(mode,explicit=true){
  if(!modes.includes(mode)||actionBusy||requested)return;
  $('mode').value=mode;
  if(explicit){const url=new URL(location.href);url.searchParams.set('mode',mode);history.replaceState(null,'',url);safeStorage('basis-viewing-mode',mode);}
  connected=false;lastSuccess=0;state=null;chartView=null;inspectedTime=null;chartContext='';
  chartRequest?.abort();chartRequest=null;clearTimeout(chartTimer);
  for(const id of ['equity','pnl','exposure','drawdown','quote'])setText(id,'—');
  for(const id of ['activity-list','journal-body','trade-cards'])$(id).replaceChildren();
  $('mode-notice').querySelector('b').textContent=`Viewing: ${modeNames[mode]}`;
  $('mode-notice').querySelector('div > span').textContent='Loading this mode. Controls are locked until its state is confirmed.';
  $('mode-notice').querySelector('.notice-tag').textContent='UPDATING';
  setText('position-summary','Loading holdings in this mode…');setText('guard-status','Loading risk state…');setText('account-risk-summary','Loading account state…');
  setText('chart-readout','Loading this mode…');setText('execution-title','Updating viewing mode…');
  updateControls();setText('dashboard-status','Updating view…');refresh();
}
async function refresh(){
  if(statusRequest)return statusRequest;
  clearTimeout(statusTimer);
  statusRequest=(async()=>{
    try{
      if(!session)await getSession();
      const mode=$('mode').value;
      let data=await readJSON(`/api/status?mode=${encodeURIComponent(mode)}`);
      if(mode!==$('mode').value)return false;
      if(!discovered){const explicit=new URL(location.href).searchParams.get('mode');discovered=true;if(data.running&&modes.includes(data.active_mode)&&!modes.includes(explicit)&&data.active_mode!==mode){$('mode').value=data.active_mode;data=await readJSON(`/api/status?mode=${data.active_mode}`);}}
      if(data.mode!==$('mode').value)return false;
      state=data;connected=true;lastSuccess=Date.now();failures=0;sessionFailed=false;$('connection-banner').hidden=true;
      if(requested&&acknowledged(requested)){const done=requested.path;requested=null;toast(done==='flatten'?'Sell request registered. Monitor confirmed fills; holdings may remain.':done==='research'?'Research request confirmed. Results remain simulations.':`${done==='config'?'Settings saved':done==='pair'?'Pair saved':done==='stop'?'Bot stopped':done==='start'?'Bot running':done==='pause'?'New buys paused':'New buys resumed'} · confirmed by server state`);if(done==='config'){settingsDirty=false;settingsSeeded=false;}}
      if(requested&&Date.now()-requested.at>15000){requested=null;requestNotice='Request accepted, but its resulting state was not confirmed. Inspect the current state and journal before another action. The request was not retried.';}
      render();return true;
    }catch(error){failures++;loseConnection(error.name==='AbortError'?'Dashboard update timed out.':error.message,error.forbidden);return false;}
    finally{statusRequest=null;if(!document.hidden&&!sessionFailed)statusTimer=setTimeout(refresh,Math.min(30000,2500*2**Math.min(failures,4)));}
  })();
  return statusRequest;
}
function updateFreshness(){
  if(!state)return;
  const age=Math.max(0,(Date.now()-lastSuccess)/1000),ready=!!fresh();
  const s=state.state,active=state.running&&state.active_mode===state.mode;
  const heartbeat=s.heartbeat?Math.max(0,numeric(state.server_time||lastSuccess/1000)-numeric(s.heartbeat)+age):null;
  const delayed=active&&(heartbeat===null||heartbeat>Math.max(5,numeric(state.config.poll_seconds)*2+5));
  const feed=s.market_data,quoteAge=feed?.quote_age_seconds==null?null:numeric(feed.quote_age_seconds)+age;
  const quoteStale=active&&feed?.transport==='websocket'&&(!feed.fresh||quoteAge===null||quoteAge>5);
  setText('dashboard-status',ready?'Dashboard connected':'Last known · updating');
  $('dashboard-status').classList.toggle('connected',ready);
  setText('engine-status',`${ready?'':'Last known · '}${state.running?'Running: '+modeNames[state.active_mode]:'Bot stopped'}${delayed?' · heartbeat delayed':''}`);
  $('engine-status').classList.toggle('running',!!state.running&&ready&&!delayed);
  setText('freshness-summary',`${ready?'Updated':'Last known'} ${lastSuccess?new Date(lastSuccess).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit',second:'2-digit'}):'—'}${quoteStale?' · quotes stale':''}${connected&&age>=10?' · dashboard stale':''}`);
  setText('heartbeat-status',active?`Engine heartbeat: ${heartbeat===null?'unavailable':heartbeat.toFixed(0)+'s ago'}${delayed?' · delayed; inspect engine log':''}`:`Viewed ${modeNames[state.mode]} engine stopped${state.running?`; ${modeNames[state.active_mode]} is running`:''}.`);
  const feedDetail=!active?'No active market feed in this view.':state.mode==='demo'?'Offline synthetic prices; simulated orders.':feed?.transport==='websocket'?`Market quotes: ${quoteStale?'stale / unavailable':'fresh'} · ${quoteAge===null?'age unknown':quoteAge.toFixed(1)+'s old'} · ${feed.entries_ready?'candle history ready':'candle history recovering'}`:`REST polling · last engine observation ${heartbeat===null?'unknown':heartbeat.toFixed(0)+'s ago'}; public chart is separate.`;
  setText('market-connection',feedDetail);
  const held=numeric(s.qty)+numeric(s.dust_qty)>0;
  setText('allocation-note',`${money(state.config.budget_usdt)} USDT allocated${held?(quoteStale||delayed||!ready?' · Last known quote':' · engine-price snapshot'):''}`);
}
function updateControls(){
  const ready=!!fresh()&&state?.control_context_required===true,busy=actionBusy||!!requested,active=state?.running&&state.active_mode===state.mode,editing=ready&&state?.edit_eligibility?.allowed===true;
  $('mode').disabled=!state||busy; $('pair-button').disabled=!editing||busy;
  $('view-running').hidden=!(state?.running&&state.active_mode!==state.mode);$('view-running').disabled=!ready||busy;
  $('start-button').hidden=!!active;$('pause-button').hidden=!active;
  $('start-button').disabled=!ready||busy||!!state?.running||!!state?.research_running;
  $('pause-button').disabled=!ready||busy||!active;$('stop-button').disabled=!ready||busy||!active;
  $('flatten-button').disabled=!ready||busy||!active||(!numeric(state?.state.qty)&&!numeric(state?.state.dust_qty)&&!state?.state.pending)||!!state?.flatten_requested;
  $('export-journal').disabled=!state||state.mode!==$('mode').value;
  for(const id of ['backtest-button','train-button'])$(id).disabled=!ready||busy||!!state?.running||!!state?.research_running;
  $('save-settings').disabled=!editing||busy||!settingsDirty;setText('save-settings',actionBusy&&requested?.path==='config'?'Saving…':'Review & save settings');
  $('reset-settings').disabled=busy||!settingsDirty;
  for(const input of $('settings-form').querySelectorAll('input')){if(input.type==='checkbox')input.disabled=!editing||busy;else input.readOnly=!editing||busy;}
  if(state){setText('start-button',busy?'Requested…':`Start ${modeNames[state.mode]} bot`);setText('pause-button',busy?'Requested…':state.entries_paused?'Resume new buys':'Pause new buys');$('view-running').hidden=!(state.running&&state.active_mode!==state.mode);$('view-running').disabled=!ready||busy;setText('pair-lock',state.edit_eligibility?.allowed?'':`Pair locked: ${(state.edit_eligibility?.reasons||['edit eligibility unavailable']).join('; ')}`);setText('settings-eligibility',!ready?'Last known settings. Reconnect before editing.':editing?`All journal states checked for holdings, dust and pending orders. ${state.edit_eligibility.note||''}`:`Read-only: ${(state.edit_eligibility?.reasons||['edit eligibility unavailable']).join('; ')}. ${state.edit_eligibility?.note||''}`);setText('settings-state',settingsDirty?'Unsaved edits':'Current server settings');}
}
function populateSettings(force=false){if(!state||(!force&&settingsDirty))return;const key=JSON.stringify(state.config);if(settingsSeeded&&!force&&key===settingsConfigKey)return;for(const [key,value]of Object.entries(state.config)){const input=$('settings-form').elements.namedItem(key);if(!input)continue;if(input.type==='checkbox')input.checked=value;else input.value=key.endsWith('_fraction')?numeric(value)*100:value;}settingsSeeded=true;settingsConfigKey=key;}
function eventLabel(event){if(event.kind==='fill')return `${event.side==='Buy'?'Buy':'Sell'} confirmed`;if(event.kind==='intent')return `${event.side||''} order requested`;if(event.kind==='signal')return `${event.signal} signal`;if(event.kind==='error')return 'Engine needs attention';return String(event.kind||'event').replaceAll('_',' ');}
function eventReason(event){return event.reason||event.message||(event.kind==='signal'?({HOLD:'No completed-candle EMA crossover',BUY:'Bullish completed-candle EMA crossover; entry gates still apply',SELL:'Bearish completed-candle EMA crossover'}[String(event.signal).toUpperCase()]||event.signal):'No additional reason recorded');}
function renderTrades(){const events=state?.events||[],filter=e=>tradeFilter==='all'||(tradeFilter==='trades'?['fill','intent'].includes(e.kind):tradeFilter==='signals'?e.kind==='signal':e.kind==='error');const selected=events.filter(filter),value=e=>e.value!=null?`${money(e.value)} USDT`:e.equity!=null?`Equity ${money(e.equity)} USDT`:'—';$('trade-empty').hidden=!!selected.length;const opened=new Set([...$('trade-cards').querySelectorAll('details[open]')].map(el=>el.dataset.id));$('journal-body').innerHTML=selected.map(e=>`<tr><td>${escape(timestamp(e.timestamp))}<small>${escape(modeNames[state.mode])}</small></td><td>${escape(eventLabel(e))}<small>${escape(e.symbol||state.config.symbol)}</small></td><td>${escape(eventReason(e))}</td><td>${escape(e.qty??e.filled_qty??'—')}</td><td>${escape(value(e))}</td></tr>`).join('');$('trade-cards').innerHTML=selected.map((e,i)=>`<article class="trade-card"><b>${escape(eventLabel(e))}</b><p>${escape(timestamp(e.timestamp))} · ${escape(modeNames[state.mode])} · ${escape(e.symbol||state.config.symbol)}</p><p>${escape(eventReason(e))}</p><p>Quantity: ${escape(e.qty??e.filled_qty??'—')} · ${escape(value(e))}</p><details data-id="${escape(e.id??i)}" ${opened.has(String(e.id??i))?'open':''}><summary>Event details</summary><pre>${escape(JSON.stringify(e,null,2))}</pre></details></article>`).join('');setText('export-journal',`Export latest ${Math.min(100,events.length)} events`);}
function render(){
  const s=state.state,c=state.config,mode=state.mode,running=state.running,activeHere=running&&state.active_mode===mode;
  const budget=numeric(c.budget_usdt),bid=numeric(s.latest?.bid),qty=numeric(s.qty)+numeric(s.dust_qty),hasValuation=qty===0||bid>0;
  const equity=numeric(s.cash)+qty*bid,exposure=equity>0?qty*bid/equity*100:0,peak=numeric(s.peak_equity)||budget,drawdown=peak>0?Math.max(0,(1-equity/peak)*100):0;
  setText('equity',hasValuation?money(equity):'Unknown');setText('allocation-note',`${money(budget)} USDT allocated`);
  setText('pnl',hasValuation?money(equity-budget):'Unknown');$('pnl').className='metric-value '+(equity>budget?'positive':equity<budget?'negative':'');setText('pnl-note',`Realized ${money(s.realized_pnl)} USDT`);
  setText('exposure',hasValuation?pct(exposure):'Unknown');setText('exposure-note',qty?`${qty.toFixed(8)} ${c.symbol.slice(0,-4)} held`:'No position');setText('drawdown',hasValuation?pct(drawdown):'Unknown');setText('drawdown-note',`${pct(numeric(c.max_drawdown_fraction)*100)} latched limit`);
  setText('symbol',c.symbol.replace(/USDT$/,' / USDT'));setText('pair-button',`${c.symbol} · Pair`);
  setText('risk-trade',pct(numeric(c.risk_fraction)*100));setText('max-order',c.max_order_usdt);setText('stop-tp',`${pct(numeric(c.stop_loss_fraction)*100)} / ${pct(numeric(c.take_profit_fraction)*100)}`);setText('daily-limit',pct(numeric(c.daily_loss_fraction)*100));setText('daily-entries',`${s.day_entries||0} / ${c.max_daily_entries}`);
  const halt=s.daily_halted||s.drawdown_halted;setText('guard-status',s.pending?'Order pending · reconciliation required':halt?'Loss threshold reached · new buys halted':activeHere&&state.entries_paused?'New buys paused · exits monitored':activeHere?'Configured risk gates active':'Engine stopped · local exits inactive');
  const riskAlert=s.pending?'Order pending':halt?'New buys halted':qty&&!activeHere?'Holdings · local exits inactive':'';
  setText('account-risk-summary',riskAlert||`${hasValuation?pct(exposure):'Unknown exposure'}${hasValuation?' exposed':''}`);
  const alertKey=riskAlert?`${mode}:${riskAlert}`:'';
  if(mobileLayout.matches&&alertKey&&alertKey!==riskAlertKey)$('account-details').open=true;
  riskAlertKey=alertKey;
  setText('position-summary',qty?`${qty.toFixed(8)} ${c.symbol.slice(0,-4)} tracked${numeric(s.dust_qty)?' · includes dust':''}${!activeHere?' · local exits inactive':''}`:'No tracked holdings');
  setText('engine-status',running?`Running: ${modeNames[state.active_mode]}`:'Bot stopped');$('engine-status').classList.toggle('running',running);
  const notices={demo:['Viewing: Demo','Synthetic prices and simulated orders.','NO REAL MONEY'],paper:['Viewing: Paper','Market prices with simulated orders.','SIMULATED'],testnet:['Viewing: Testnet','Testnet credentials and test funds.','TEST FUNDS'],live:['Viewing: Live','Real money. Local exits need an online engine.','REAL MONEY']};const notice=notices[mode];$('mode-notice').classList.toggle('live',mode==='live');$('mode-notice').classList.toggle('mismatch',running&&!activeHere);$('mode-notice').querySelector('b').textContent=notice[0];$('mode-notice').querySelector('div > span').textContent=notice[1]+(running&&!activeHere?` Running: ${modeNames[state.active_mode]}. Controls disabled in this view.`:'');$('mode-notice').querySelector('.notice-tag').textContent=notice[2];
  const failure=!state.control_context_required?'Dashboard backend update pending: restart the dashboard when safe to enable controls. The running bot is unchanged.':s.last_error||requestNotice||(!running&&state.exit_code?`Engine exited (${state.exit_code}). Inspect Advanced engine log in Trades.`:'');$('error-banner').hidden=!failure;setText('error-banner',failure);
  setText('execution-title',requested?'Requested · awaiting state':activeHere?(s.pending?'Order pending':halt?'New buys halted':state.entries_paused?'New buys paused':'Bot running'):running?`View ${modeNames[state.active_mode]} for controls`:'Bot stopped');setText('execution-detail',activeHere?'Pause keeps local exits running. Stop leaves holdings and disables local exits.':qty?'Holdings remain; local exits are inactive.':'Start deliberately; the bot waits for a completed-candle signal.');
  setText('model-state',c.model_filter?'Experimental model filter enabled':'Model filter off');
  const events=state.events||[];$('activity-list').innerHTML=events.length?events.slice(0,4).map(e=>`<div class="activity-row"><div class="activity-text"><b>${escape(eventLabel(e))}</b><p>${escape(eventReason(e))}</p></div><span class="activity-time">${escape(clock(e.timestamp))}</span></div>`).join(''):'<div class="empty-state">No decisions yet. Signals, requests, and confirmed fills will appear here.</div>';
  renderTrades();setText('engine-log',state.engine_log||'No engine output yet.');setText('research-log',state.research_log||'No research job yet.');setText('research-progress',state.research_running?`${state.research_kind||'Research'} running · results appear after completion`:state.research_exit_code?'Research failed · inspect Advanced output':state.research_exit_code===0?'Research completed · inspect source and results':'');
  const decision=events.find(e=>e.kind==='signal'||e.kind==='error');setText('strategy-rule',`${c.fast_ema}-period / ${c.slow_ema}-period EMA on completed ${c.interval_minutes}-minute trading candles. Bullish crossovers propose buys; bearish crossovers propose sells, subject to risk and model gates.`);setText('strategy-decision',decision?`Latest ${eventLabel(decision)} (${timestamp(decision.timestamp)}): ${eventReason(decision)}`:'No signal decision recorded in the latest events.');
  populateSettings();updateControls();updateFreshness();syncChartView();renderMarketChart();renderResearch();renderCharts();
}
/* Chart views use only returned time/close points, with real time spacing and gaps. */
function chart(canvas,points,key='close',secondary=null,intervalSeconds=0){
  if(!canvas?.clientWidth)return;
  const ratio=window.devicePixelRatio||1,width=canvas.clientWidth,height=canvas.clientHeight;
  canvas.width=Math.round(width*ratio);canvas.height=Math.round(height*ratio);
  const ctx=canvas.getContext('2d');ctx.scale(ratio,ratio);if(!points.length)return;
  const left=4,right=78,top=12,bottom=30,plotW=width-left-right,plotH=height-top-bottom;
  const values=[...points.map(p=>numeric(p[key])),...(secondary||[]).map(p=>numeric(p[key]))];
  let low=Math.min(...values),high=Math.max(...values),range=high-low||Math.max(Math.abs(low)*.001,1e-12);low-=range*.1;high+=range*.1;
  const y=v=>top+(high-v)/(high-low)*plotH,start=points[0].time,end=points.at(-1).time;
  const x=(p,i,list)=>intervalSeconds?(end===start?left+plotW/2:left+(p.time-start)/(end-start)*plotW):left+i/Math.max(1,list.length-1)*plotW;
  ctx.font='12px -apple-system, sans-serif';ctx.textAlign='left';
  for(let i=0;i<4;i++){const value=low+(high-low)*i/3,yy=y(value);ctx.strokeStyle='#43584b';ctx.lineWidth=.7;ctx.setLineDash([3,5]);ctx.beginPath();ctx.moveTo(left,yy);ctx.lineTo(width-right,yy);ctx.stroke();ctx.fillStyle='#a8b8ad';ctx.fillText(value.toLocaleString('en-US',Math.abs(value)<1?{maximumSignificantDigits:4}:{maximumFractionDigits:0}),width-right+8,yy+4);}
  ctx.setLineDash([]);
  function line(list,color){ctx.beginPath();list.forEach((p,i)=>{const gap=intervalSeconds&&i&&p.time-list[i-1].time>intervalSeconds*2500;if(i&&!gap)ctx.lineTo(x(p,i,list),y(numeric(p[key])));else ctx.moveTo(x(p,i,list),y(numeric(p[key])));});ctx.strokeStyle=color;ctx.lineWidth=2;ctx.stroke();if(list.length===1||intervalSeconds&&list.some((p,i)=>i&&p.time-list[i-1].time>intervalSeconds*2500)){ctx.fillStyle=color;list.forEach((p,i)=>{ctx.beginPath();ctx.arc(x(p,i,list),y(numeric(p[key])),2.5,0,Math.PI*2);ctx.fill();});}}
  if(secondary?.length)line(secondary,'#a8b8ad');line(points,'#b9ed91');
  if(canvas.id==='price-chart'&&inspectedTime!==null){const index=points.findIndex(p=>p.time===inspectedTime);if(index>=0){const p=points[index],xx=x(p,index,points),yy=y(numeric(p[key]));ctx.setLineDash([4,4]);ctx.strokeStyle='#edf2eb';ctx.beginPath();ctx.moveTo(xx,top);ctx.lineTo(xx,height-bottom);ctx.moveTo(left,yy);ctx.lineTo(width-right,yy);ctx.stroke();ctx.setLineDash([]);ctx.fillStyle='#edf2eb';ctx.beginPath();ctx.arc(xx,yy,4,0,Math.PI*2);ctx.fill();}}
  ctx.fillStyle='#a8b8ad';for(let i=0;i<(points.length===1?1:3);i++){const index=Math.round(i/2*(points.length-1)),p=points[index];ctx.textAlign=points.length===1?'center':i===2?'right':i===0?'left':'center';ctx.fillText(intervalSeconds<60&&intervalSeconds?new Date(p.time).toLocaleTimeString([],{minute:'2-digit',second:'2-digit'}):intervalSeconds>=86400?new Date(p.time).toLocaleDateString([],{month:'short',day:'numeric'}):clock(p.time),x(p,index,points),height-5);}
}
function renderCharts(){if(currentView==='overview')chart($('price-chart'),chartView?.points||[],'close',null,Number($('chart-interval').value));const report=state?.reports?.training;if(currentView==='strategy'&&$('comparison-chart')&&report)chart($('comparison-chart'),report.model_test.curve||[],'equity',report.baseline_test.curve||[]);}
function chartKey(){return state&&state.mode===$('mode').value?`${state.mode}:${state.config.symbol}:${$('chart-interval').value}`:'';}
function syncChartView(){const key=chartKey();if(key===chartContext)return;chartContext=key;chartView=null;chartError='';inspectedTime=null;clearTimeout(chartTimer);chartRequest?.abort();chartRequest=null;refreshChart();}
function renderMarketChart(){if(!state)return;const seconds=Number($('chart-interval').value),short=seconds<60,demo=state.mode==='demo';setText('interval-label',`Trading signals: ${state.config.interval_minutes} minutes · chart view only`);setText('quote',chartView?.quote?price(chartView.quote):'—');document.querySelectorAll('[data-interval]').forEach(button=>button.setAttribute('aria-pressed',String(Number(button.dataset.interval)===seconds)));
  if(mobileLayout.matches&&chartError&&chartError!==chartAlertKey)$('chart-meta').open=true;
  chartAlertKey=chartError;
  setText('chart-label',chartError?'Chart unavailable · Last known':!chartView?'Loading chart…':demo?(chartView.preview?'Synthetic preview':'Synthetic demo'):state.mode==='testnet'?'Bybit testnet chart':'Public Bybit spot chart');
  setText('chart-legend',short?'Sampled price · not exchange candles':'Candle closing price');setText('chart-detail',chartError||(short?(demo?'Synthetic samples arrive at engine ticks.':'Samples collect while this chart is open. Gaps remain empty.'):'Historical closes; the current candle can still change.')+' Chart intervals change the view only.');
  const points=chartView?.points||[];$('chart-empty').hidden=!!points.length;setText('chart-empty',chartError||(!chartView?'Loading chart…':demo&&short?'Start Demo to collect synthetic samples.':'Collecting samples; no points yet.'));
  setText('last-updated',chartView?.observed_at?`${chartError?'Last known':'Chart checked'} ${timestamp(chartView.observed_at)}`:'Waiting for chart');
  const point=points.find(p=>p.time===inspectedTime)||points.at(-1);setText('chart-readout',point?`${inspectedTime!==null?'Inspecting':'Latest'} ${price(point.close)} · ${timestamp(point.time)}${chartError||!connected?' · Last known':''}`:'No price available');$('chart-reset').disabled=!points.length;
}
async function refreshChart(){if(!state||chartRequest||!connected||currentView!=='overview'||document.hidden)return;clearTimeout(chartTimer);const key=chartKey();if(!key)return;const seconds=Number($('chart-interval').value),mode=state.mode,request=new AbortController();chartRequest=request;const timeout=setTimeout(()=>request.abort(),10000);
  try{const response=await fetch(`/api/chart?mode=${encodeURIComponent(mode)}&seconds=${seconds}`,{signal:request.signal,cache:'no-store'});const data=await response.json();if(!response.ok)throw new Error(data.error||'Chart unavailable');if(key!==chartKey()||data.symbol!==state.config.symbol)return;
    data.points=(data.points||[]).filter(p=>Number.isFinite(Number(p.time))&&Number.isFinite(Number(p.close))&&Number(p.close)>0);
    if(data.kind==='demo-samples'){const buckets=new Map((chartView?.points||[]).map(p=>[p.time,p]));for(const p of data.points){const time=Math.floor(p.time/(seconds*1000))*seconds*1000;buckets.set(time,{time,close:p.close});}data.points=[...buckets.values()].sort((a,b)=>a.time-b.time).slice(-120);}
    chartView=data;chartError='';
  }catch(error){if(key===chartKey()&&chartRequest===request)chartError=error.name==='AbortError'?'Chart update timed out':error.message;}
  finally{clearTimeout(timeout);if(chartRequest===request){chartRequest=null;renderMarketChart();renderCharts();if(currentView==='overview'&&!document.hidden&&connected)chartTimer=setTimeout(refreshChart,chartError?5000:seconds<60?1000:5000);}}
}
function inspectAt(clientX){const points=chartView?.points||[];if(!points.length)return;const rect=$('price-chart').getBoundingClientRect(),fraction=Math.max(0,Math.min(1,(clientX-rect.left-4)/(rect.width-82))),time=points[0].time+fraction*(points.at(-1).time-points[0].time);const p=points.reduce((a,b)=>Math.abs(b.time-time)<Math.abs(a.time-time)?b:a);inspectedTime=p.time;renderMarketChart();renderCharts();}
let pointerStart=null;
$('price-chart').addEventListener('pointerdown',event=>{pointerStart={x:event.clientX,y:event.clientY,id:event.pointerId,horizontal:false};if(event.pointerType==='mouse')inspectAt(event.clientX);});
$('price-chart').addEventListener('pointermove',event=>{if(!pointerStart||pointerStart.id!==event.pointerId)return;const dx=Math.abs(event.clientX-pointerStart.x),dy=Math.abs(event.clientY-pointerStart.y);if(!pointerStart.horizontal&&dy>dx&&dy>8){pointerStart=null;return;}if(dx>8&&dx>dy){pointerStart.horizontal=true;inspectAt(event.clientX);}if(event.pointerType==='mouse')inspectAt(event.clientX);});
$('price-chart').addEventListener('pointerup',event=>{if(pointerStart&&pointerStart.id===event.pointerId)inspectAt(event.clientX);pointerStart=null;});
$('price-chart').addEventListener('pointercancel',()=>pointerStart=null);
$('price-chart').addEventListener('keydown',event=>{const points=chartView?.points||[];if(!points.length)return;let index=points.findIndex(p=>p.time===inspectedTime);if(index<0)index=points.length-1;if(event.key==='ArrowLeft')index=Math.max(0,index-1);else if(event.key==='ArrowRight')index=Math.min(points.length-1,index+1);else if(event.key==='Home')index=0;else if(event.key==='End')index=points.length-1;else if(event.key==='Escape')index=-1;else return;event.preventDefault();inspectedTime=index<0?null:points[index].time;renderMarketChart();renderCharts();});
$('chart-reset').addEventListener('click',()=>{inspectedTime=null;renderMarketChart();renderCharts();});
function resultRows(baseline,model){const rows=[['Net P&L · USDT','net_pnl',money],['Return','return_pct',pct],['Maximum drawdown','max_drawdown_pct',pct],['Completed trades','trades',v=>String(v)],['Win rate','win_rate_pct',pct],['Profit factor','profit_factor',v=>v===null?'—':numeric(v).toFixed(2)]];return rows.map(([name,key,format])=>`<tr><td>${name}</td><td>${escape(format(baseline[key]))}</td>${model?`<td>${escape(format(model[key]))}</td>`:''}</tr>`).join('');}
let reportKey='';
function renderResearch(){const training=state.reports?.training,backtest=state.reports?.backtest,key=JSON.stringify(state.reports);if(key===reportKey)return;reportKey=key;if(training){if(training.config_matches===false){$('research-results').innerHTML='<div class="eligibility">Configuration changed. Retrain to evaluate the current settings.</div>';return;}
  $('research-results').innerHTML=`<div class="eligibility">${training.eligible_live?'Passed the software screening rule. Profitability remains unproven.':'Experimental model · not eligible for live use.'} Source: ${escape(training.source.source)}.</div><div class="research-summary"><article class="panel"><span class="eyebrow">UNTOUCHED TEST PERIOD</span><h2>Baseline vs. entry filter</h2><table class="comparison-table"><thead><tr><th>Metric</th><th>EMA</th><th>Filtered</th></tr></thead><tbody>${resultRows(training.baseline_test,training.model_test)}</tbody></table><p>Same allocation and modeled costs. Candle replay assumes ideal protective execution; real fills can differ.</p></article><details class="panel"><summary>Advanced training statistics</summary><div class="risk-item"><span>Training entry signals</span><b>${escape(training.training_samples)}</b></div><div class="risk-item"><span>Probability threshold</span><b>${escape(training.threshold)}</b></div><div class="risk-item"><span>Gap between periods</span><b>${escape(training.split.embargo_candles)} candles</b></div><div class="risk-item"><span>Brier score · lower is better</span><b>${training.brier_score===null?'—':numeric(training.brier_score).toFixed(3)}</b></div><p>Threshold chosen on validation data. Later test data evaluates the result. A matching model is required to enable the filter.</p></details></div><article class="panel log-panel"><div class="panel-heading"><h2>Simulated test equity</h2><span class="muted">Green: filtered · Gray: baseline</span></div><div class="research-chart"><canvas id="comparison-chart" role="img" aria-label="Simulated baseline and model equity comparison"></canvas></div></article>`;
}else if(backtest){$('research-results').innerHTML=backtest.config_matches===false?'<div class="eligibility">Configuration changed. Run replay again.</div>':`<article class="panel"><span class="eyebrow">SIMULATED BASELINE</span><h2>${escape(backtest.source.source)}</h2><table class="comparison-table"><thead><tr><th>Metric</th><th>Result</th></tr></thead><tbody>${resultRows(backtest.baseline)}</tbody></table><p>Full-allocation buy-and-hold return: ${pct(backtest.baseline.buy_hold_return_pct)}. Its exposure differs from the bot.</p></article>`;}}
let pairMode='paper',pairRequest=0;
function fillPairs(data){const select=$('pair-select'),selected=select.value||state.config.symbol;select.replaceChildren();const ranked=document.createElement('optgroup');ranked.label=data.verified?'Trending · 24h USDT turnover':'Candidates · ranking unavailable';const seen=new Set();for(const pair of data.pairs||[]){seen.add(pair.symbol);ranked.append(new Option(data.verified?`${pair.symbol} · ${numeric(pair.change_percent).toFixed(2)}% · ${new Intl.NumberFormat('en-US',{notation:'compact',maximumFractionDigits:1}).format(numeric(pair.turnover_usdt))} USDT/24h`:pair.symbol,pair.symbol));}select.append(ranked);const others=document.createElement('optgroup');others.label='Other candidates · checked on save';for(const symbol of [...(data.candidates||[]),state.config.symbol])if(!seen.has(symbol)){others.append(new Option(symbol,symbol));seen.add(symbol);}if(others.children.length)select.append(others);if(seen.has(selected))select.value=selected;setText('pair-source',data.verified?`${data.venue} · ${timestamp(data.fetched_at*1000)} · top 25 active pairs`:`Live ranking unavailable: ${data.error||'refresh to load markets'}. Candidate symbols are not current trends.`);}
async function loadPairs(force=false){const request=++pairRequest;$('refresh-pairs').disabled=true;setText('pair-source','Loading public markets…');try{const response=await fetch(force?'/api/markets':`/api/markets?mode=${encodeURIComponent(pairMode)}`,force?{method:'POST',headers:{'Content-Type':'application/json','X-Session-Token':session},body:JSON.stringify({mode:pairMode})}:{});const data=await response.json();if(!response.ok)throw new Error(data.error||'Markets unavailable');if(request===pairRequest&&$('pair-dialog').open)fillPairs(data);}catch(error){if(request===pairRequest)setText('pair-source',`Ranking unavailable: ${error.message}. Non-demo pair changes require venue validation.`);}finally{if(request===pairRequest)$('refresh-pairs').disabled=false;}}
$('pair-button').addEventListener('click',()=>{if(!fresh()||actionBusy||requested)return;pairMode=state.mode;setText('pair-error','');fillPairs({pairs:[{symbol:state.config.symbol}],verified:false,error:'not loaded'});$('pair-dialog').showModal();loadPairs();});
$('close-pairs').addEventListener('click',()=>{if(actionBusy)return;$('pair-dialog').close();++pairRequest;});
$('refresh-pairs').addEventListener('click',()=>{if(fresh())loadPairs(true);});
$('pair-form').addEventListener('submit',async event=>{event.preventDefault();if($('save-pair').disabled||actionBusy)return;$('save-pair').disabled=true;setText('save-pair','Saving…');setText('pair-error','');try{await action('pair',{symbol:$('pair-select').value,mode:pairMode});$('pair-dialog').close();++pairRequest;}catch(error){setText('pair-error',error.message);}finally{$('save-pair').disabled=false;setText('save-pair','Use selected pair');}});
/* Routes, forms, and consequence-aware controls. Every POST is user initiated. */
document.querySelectorAll('[data-view]').forEach(button=>button.addEventListener('click',()=>navigate(button.dataset.view)));
document.querySelector('.skip-link').addEventListener('click',event=>{event.preventDefault();$('main-content').focus();});
window.addEventListener('hashchange',handleRoute);
$('view-journal').addEventListener('click',()=>navigate('trades'));
$('view-running').addEventListener('click',()=>changeMode(state.active_mode));
$('mode').addEventListener('change',()=>changeMode($('mode').value));
$('chart-interval').addEventListener('change',()=>{safeStorage('basis-chart-interval',$('chart-interval').value);syncChartView();renderMarketChart();renderCharts();});
document.querySelectorAll('[data-interval]').forEach(button=>button.addEventListener('click',()=>{$('chart-interval').value=button.dataset.interval;$('chart-interval').dispatchEvent(new Event('change'));}));
document.querySelectorAll('[data-filter]').forEach(button=>button.addEventListener('click',()=>{tradeFilter=button.dataset.filter;document.querySelectorAll('[data-filter]').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));renderTrades();}));
$('start-button').addEventListener('click',async()=>{if(!fresh()||state.running)return;const mode=state.mode,pair=state.config.symbol,start=acknowledgement=>{if(state.mode!==mode||state.config.symbol!==pair)throw new Error('View changed. Review the selected mode and pair.');return action('start',{mode,acknowledgement});};if(mode==='live')ask(`Start Live · ${pair}?`,'Real Bybit orders use real money. Local exits require the engine, computer and network to stay online. Existing live gates still apply.','LIVE',start);else try{await start('');}catch(error){toast(error.message);}});
$('stop-button').addEventListener('click',()=>{const mode=state.mode,pair=state.config.symbol;ask(`Stop ${modeNames[mode]} · ${pair}?`,'Holdings remain. Stopping disables local monitoring and protective exits. Sell bot holdings is a separate request in Trades.','',()=>action('stop',{mode}));});
$('pause-button').addEventListener('click',async()=>{const mode=state?.mode,path=state?.entries_paused?'resume':'pause';try{await action(path,{mode});}catch(error){toast(error.message);}});
$('flatten-button').addEventListener('click',()=>{const mode=state.mode,pair=state.config.symbol;ask(`Sell ${modeNames[mode]} holdings · ${pair}?`,'The running bot will request sells of tracked holdings and pause new buys. Minimums, rejected orders and partial fills can leave holdings or dust. Follow confirmed fills.',mode==='live'?'SELL':'',acknowledgement=>action('flatten',{mode,acknowledgement}));});
for(const id of ['confirm-cancel','confirm-close'])$(id).addEventListener('click',closeConfirm);
$('confirm-dialog').addEventListener('cancel',event=>{if($('confirm-continue').disabled)event.preventDefault();else pendingConfirmation=null;});
$('confirm-dialog').addEventListener('close',()=>{if(confirmationOpener?.isConnected&&!confirmationOpener.disabled)confirmationOpener.focus({preventScroll:true});confirmationOpener=null;});
for(const dialog of document.querySelectorAll('dialog'))dialog.addEventListener('keydown',event=>{
  if(event.key!=='Tab')return;
  const controls=[...dialog.querySelectorAll('button,input,select,a[href],[tabindex]')].filter(el=>!el.disabled&&el.tabIndex>=0&&el.getClientRects().length);
  if(!controls.length)return;
  const first=controls[0],last=controls.at(-1);
  if(event.shiftKey&&(document.activeElement===first||!dialog.contains(document.activeElement))){event.preventDefault();last.focus();}
  else if(!event.shiftKey&&(document.activeElement===last||!dialog.contains(document.activeElement))){event.preventDefault();first.focus();}
});
$('confirm-form').addEventListener('submit',async event=>{event.preventDefault();const pending=pendingConfirmation;if(!pending||$('confirm-continue').disabled)return;if(pending.word&&$('confirm-input').value!==pending.word){setText('confirm-error',`Type ${pending.word} exactly.`);$('confirm-input').setAttribute('aria-invalid','true');$('confirm-input').focus();return;}$('confirm-input').removeAttribute('aria-invalid');setText('confirm-error','');for(const id of ['confirm-continue','confirm-cancel','confirm-close'])$(id).disabled=true;try{await pending.actionFn($('confirm-input').value);$('confirm-dialog').close();pendingConfirmation=null;}catch(error){setText('confirm-error',error.message);}finally{for(const id of ['confirm-continue','confirm-cancel','confirm-close'])$(id).disabled=false;}});
$('settings-form').addEventListener('input',()=>{settingsDirty=true;setText('settings-error','');for(const input of $('settings-form').querySelectorAll('input'))input.removeAttribute('aria-invalid');updateControls();});
$('reset-settings').addEventListener('click',()=>ask('Discard unsaved settings?','Restore the current server values.','',async()=>{settingsDirty=false;populateSettings(true);updateControls();}));
$('settings-form').addEventListener('submit',event=>{event.preventDefault();if($('save-settings').disabled||!event.target.reportValidity())return;const form=event.target,body={};for(const key of ['budget_usdt','max_order_usdt','risk_fraction','stop_loss_fraction','take_profit_fraction','daily_loss_fraction']){const value=form.elements.namedItem(key).value;body[key]=key.endsWith('_fraction')?String(numeric(value)/100):value;}body.model_filter=form.elements.namedItem('model_filter').checked;ask(`Save settings · ${state.config.symbol}?`,'Saving archives flat journals and resets allocation accounting. All modes must be flat and all engines/research stopped. This does not start or stop a bot.','',async()=>{try{await action('config',body);if(!requested){settingsDirty=false;populateSettings(true);updateControls();}}catch(error){setText('settings-error',error.message);for(const input of form.querySelectorAll('input'))if(error.message.toLowerCase().includes(input.name))input.setAttribute('aria-invalid','true');throw error;}});});
window.addEventListener('beforeunload',event=>{if(settingsDirty){event.preventDefault();event.returnValue='';}});
for(const [id,kind]of [['backtest-button','backtest'],['train-button','train']])$(id).addEventListener('click',async()=>{try{await action('research',{kind,source:$('research-source').value});}catch(error){toast(error.message);}});
$('export-journal').addEventListener('click',()=>{if(!state)return;const events=state.events||[],keys=['timestamp','mode','symbol','kind','side','signal','reason','message','qty','filled_qty','value','equity'];const cell=v=>{const value=String(v??'');return `"${(/^[=+\-@\t\r]/.test(value)?"'":'')+value.replaceAll('"','""')}"`;};const csv=[keys.join(','),...events.map(e=>keys.map(k=>cell(k==='mode'?state.mode:k==='symbol'?e.symbol||state.config.symbol:e[k])).join(','))].join('\r\n');const url=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'})),link=document.createElement('a');link.href=url;link.download=`basis-${state.mode}-latest-${events.length}-events.csv`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);toast(`Exported ${events.length} latest events${connected?'':' · Last known'}.`);});
$('retry-button').addEventListener('click',async()=>{if(sessionFailed){location.reload();return;}await refresh();});
window.addEventListener('resize',renderCharts);
// Safari's keyboard and pinch zoom can resize only the visual viewport.
function syncVisualViewport(){
  const viewport=window.visualViewport,root=document.documentElement.style;
  root.setProperty('--visual-height',`${viewport?.height||window.innerHeight}px`);
  root.setProperty('--visual-width',`${viewport?.width||window.innerWidth}px`);
  root.setProperty('--visual-top',`${viewport?.offsetTop||0}px`);
  root.setProperty('--visual-left',`${viewport?.offsetLeft||0}px`);
}
window.visualViewport?.addEventListener('resize',syncVisualViewport);
window.visualViewport?.addEventListener('scroll',syncVisualViewport);
window.addEventListener('resize',syncVisualViewport);
syncVisualViewport();
function reconcile(){if(document.hidden){connected=false;clearTimeout(statusTimer);clearTimeout(chartTimer);chartRequest?.abort();updateControls();return;}connected=false;updateControls();refresh().then(()=>{updateFreshness();refreshChart();});}
document.addEventListener('visibilitychange',reconcile);window.addEventListener('pageshow',reconcile);window.addEventListener('online',reconcile);window.addEventListener('offline',()=>loseConnection('Browser is offline.'));
window.addEventListener('pagehide',()=>{connected=false;clearTimeout(statusTimer);clearTimeout(chartTimer);chartRequest?.abort();});
setInterval(()=>{if(!document.hidden){updateFreshness();updateControls();}},1000);
const requestedMode=new URL(location.href).searchParams.get('mode'),savedMode=safeStorage('basis-viewing-mode');$('mode').value=modes.includes(requestedMode)?requestedMode:modes.includes(savedMode)?savedMode:'paper';
const savedInterval=safeStorage('basis-chart-interval');if([...$('chart-interval').options].some(option=>option.value===savedInterval))$('chart-interval').value=savedInterval;
syncMobileLayout();
handleRoute();refresh();

