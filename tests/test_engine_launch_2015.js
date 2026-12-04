/* Real Windows/UXP is not exercised: deterministic state + actual UI/probe source contracts. */
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const {EngineConnection} = require('../Retouch_Studio/local_engine/engine_connection.js');
const main = fs.readFileSync('Retouch_Studio/local_engine/main.js','utf8');
const version=JSON.parse(fs.readFileSync('Retouch_Studio/local_engine/manifest.json','utf8')).version;
const health={ok:true,ready:true,engineBuild:version};
const deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
(async()=>{
 let now=0,calls=0;
 let c=new EngineConnection(()=>now);
 assert.strictEqual(c.view().state,'checking');assert(!c.view().showStart);
 await c.launch(()=>{calls++;});assert.strictEqual(calls,0,'No launch before checking');
 c.observe(null,false);assert(c.view().showStart&&c.view().canStart);
 const gate=deferred();
 const pending=c.launch(url=>{assert.strictEqual(url,'retouchstudio://start');calls++;return gate.promise;});
 await c.launch(()=>{calls++;});assert.strictEqual(calls,1,'Double click must not start another process');
 assert(c.view().launching&&!c.view().canStart);
 gate.resolve('');await pending;
 c.observe(null,false);now=149999;assert(c.view().launching);
 now=150000;assert.strictEqual(c.view().state,'offline');assert(c.view().error.includes('150'));
 assert(c.view().canStart,'A timed-out launch is retryable, never eternal starting');
 await c.launch(async()=>{calls++;return '';});
 c.observe({...health,ready:false},true);assert.strictEqual(c.view().state,'starting');assert(!c.view().showStart);
 now+=150000;assert.strictEqual(c.view().state,'stalled');assert(!c.view().showStart);
 c.observe(health,true);assert.strictEqual(c.view().state,'ready');assert(!c.view().showStart);
 await c.launch(()=>{calls++;});assert.strictEqual(calls,2,'Never launch an already reachable engine');
 // Closing the black window: no phantom launch; button returns on next failed probe.
 c.observe(null,false);assert.strictEqual(c.view().label,'Рушій вимкнено');assert(c.view().canStart);
 assert(!c.view().launching);
 for(const open of [async()=>{throw Error('no handler');},async()=>'No application associated']){
   await assert.rejects(c.launch(open));
   assert.strictEqual(c.view().state,'offline');assert(c.view().canStart);
   assert(c.view().error.includes('REGISTER_START_BUTTON.bat'));
 }
 // A late shell completion does not replace actual server readiness.
 const late=deferred();const launch=c.launch(()=>late.promise);c.observe(health,true);late.resolve('');await launch;
 assert.strictEqual(c.view().state,'ready');
 c.observe({...health,startupError:'missing numpy'},true);assert.strictEqual(c.view().state,'error');assert(!c.view().showStart);
 c.observe(health,false);assert.strictEqual(c.view().state,'mismatch');assert(!c.view().showStart);

 // Exercise the real main.js updateEngineUi and probeEngineInner, not copied implementations.
 const elements=new Map();
 const $=id=>{if(!elements.has(id))elements.set(id,{style:{},classList:{toggle(){},add(){},remove(){}}});return elements.get(id);};
 c=new EngineConnection(()=>now);
 const context={$,engineRecovery:c,localEngineReady:false,retouchBusy:false,currentDocument:null,peoplePanel:null,
   engineStartupText:'',engineStartupError:null,engineHttpReachable:false,engineFailStreak:0,engineDevice:null,
   engineBuild:null,engineUrl:null,BUILD_VERSION:version,COMPATIBLE_ENGINE_BUILDS:[version],
   ENGINE_URLS:['engine'],lastEngineState:null,buildMismatchToasted:false,lastProbeAdviceAt:0,
   setWorkspaceActivity(){},diag(){},toast(){},tryEngineUrl:async()=>({ok:false})};
 vm.createContext(context);
 vm.runInContext(main.slice(main.indexOf('function updateEngineUi()'),main.indexOf('let engineDevice =')),context);
 vm.runInContext(main.slice(main.indexOf('async function probeEngineInner('),main.indexOf('function checkLocalEngine()')),context);
 context.updateEngineUi();assert.strictEqual($('engineStartButton').style.display,'none');
 await context.probeEngineInner(false);
 for(const id of ['engineStartButton','engineRetryMini']){assert.strictEqual($(id).style.display,'block');assert(!$(id).disabled);}
 assert(!$('engineChipText').textContent.includes('Запуск'));
 context.tryEngineUrl=async()=>health;await context.probeEngineInner(false);
 for(const id of ['engineStartButton','engineRetryMini'])assert.strictEqual($(id).style.display,'none');
 context.tryEngineUrl=async()=>({ok:false});await context.probeEngineInner(false);
 assert.strictEqual($('engineStartButton').style.display,'block');assert.strictEqual($('engineChipText').textContent,'Рушій вимкнено');

 // Actual button action calls UXP shell, then verifies HTTP; success is not inferred from shell.
 let external=0,probes=0;
 const actionContext={engineRecovery:c,engineLaunchInFlight:false,withTimeout:p=>p,updateEngineUi:context.updateEngineUi,
   require:name=>{if(name==='./engine_connection.js') return {waitForEngine:async options=>{assert.strictEqual(options.connection,c);await options.probe(750);return false;}};assert.strictEqual(name,'uxp');return {shell:{openExternal:async url=>{external++;assert.strictEqual(url,'retouchstudio://start');return '';}}};},
   probeEngine:async()=>{probes++;},diag(){},toast(){},openLogDrawer(){},errorText:e=>e.message};
 vm.createContext(actionContext);
 vm.runInContext(main.slice(main.indexOf('async function startEngineFromPanel()'),main.indexOf('async function recoverEngine()')),actionContext);
 await actionContext.startEngineFromPanel();assert.strictEqual(external,1);assert.strictEqual(probes,1);
 assert.strictEqual(c.view().state,'launching');
 await actionContext.startEngineFromPanel();assert.strictEqual(external,1);

 // Health timeout must also work in UXP without AbortController, including body hangs.
 for(const fetch of [()=>new Promise(()=>{}),async()=>({text:()=>new Promise(()=>{})})]){
   const ctx={fetch,AbortController:undefined,setTimeout,clearTimeout};vm.createContext(ctx);
   vm.runInContext(main.slice(main.indexOf('function withTimeout('),main.indexOf('function smartWaitImage(')),ctx);
   vm.runInContext(main.slice(main.indexOf('async function tryEngineUrl('),main.indexOf('function updateEngineUi()')),ctx);
   const started=Date.now();const result=await ctx.tryEngineUrl('engine',10);
   assert.strictEqual(result.ok,false);assert(Date.now()-started<1000);
 }
 const manifest=JSON.parse(fs.readFileSync('Retouch_Studio/local_engine/manifest.json','utf8'));
 assert.deepStrictEqual(manifest.requiredPermissions.launchProcess,{schemes:['retouchstudio']});
 const register=fs.readFileSync('Retouch_Studio/local_engine/register_engine.ps1','utf8');
 assert(register.includes("System32\\wscript.exe"));assert(register.includes("-Encoding Unicode"));
 assert(register.includes(`'"{0}" "{1}"'`));assert(!register.includes('%1'));assert(!register.includes('WScript.Arguments'));
 const bat=fs.readFileSync('Retouch_Studio/local_engine/REGISTER_START_BUTTON.bat','utf8');
 assert(bat.includes('-File "%~dp0register_engine.ps1"'));
 const html=fs.readFileSync('Retouch_Studio/local_engine/index.html','utf8');
 assert(html.indexOf('id="engineStartButton"')>html.indexOf('class="window-controls"'));
 assert(html.indexOf('id="engineStartButton"')<html.indexOf('id="closeWindow"'));
 assert(html.indexOf('id="engineDownBar"')>html.indexOf('<aside class="settings">'));
 for(const id of ['engineStartButton','engineRetryMini'])assert(new RegExp(`id="${id}"[^>]*style="display:none"[^>]*disabled`).test(html));
 console.log('2.0.15: offline-only launch actions, real UI/probe wiring, timeout without AbortController, shell failure/dedup/recovery and registration contracts OK');
})().catch(error=>{console.error(error);process.exitCode=1;});
