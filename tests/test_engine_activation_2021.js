/* Explicit panel opening triggers launch. Health polling alone never does. */
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const {EngineConnection, PanelEngineActivation} = require('../Retouch_Studio/local_engine/engine_connection.js');
const deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
(async()=>{
  let probes=0, launches=0;
  const c=new EngineConnection();
  const gate=deferred();
  const activation=new PanelEngineActivation({connection:c,probe:async()=>{probes++;await gate.promise;c.observe(null,false);},launch:async()=>{launches++;}});
  const first=activation.show();
  const focus=activation.show();
  assert.strictEqual(first,focus);assert.strictEqual(probes,1);
  gate.resolve();await first;assert.strictEqual(launches,1);
  await activation.show();assert.strictEqual(launches,1,'Focus returning from a shell dialog cannot repeat launch');
  activation.hide();await activation.show();assert.strictEqual(launches,2,'A new visible opening can recover an offline engine');

  for(const health of [null,{ready:true},{ready:false},{ready:false,startupError:'missing numpy'}]) {
    const connection=new EngineConnection();let count=0;
    const one=new PanelEngineActivation({connection,probe:async()=>connection.observe(health,true),launch:async()=>{count++;}});
    await one.show();assert.strictEqual(count,health?0:1,'Never launch any reachable server, even while initializing or in error');
  }
  {const connection=new EngineConnection();let count=0;
    const one=new PanelEngineActivation({connection,probe:async()=>connection.observe({ready:true},false),launch:async()=>{count++;}});
    await one.show();assert.strictEqual(count,0,'A version mismatch must not start a second server');}
  {const connection=new EngineConnection();const gate=deferred();let count=0;
    const one=new PanelEngineActivation({connection,probe:async()=>{await gate.promise;connection.observe(null,false);},launch:async()=>{count++;}});
    const pending=one.show();one.hide();gate.resolve();await pending;assert.strictEqual(count,0,'Closing the panel during the probe cancels auto-launch');
    await one.show();assert.strictEqual(count,1);}
  {const connection=new EngineConnection();const gate=deferred();let count=0;
    const one=new PanelEngineActivation({connection,probe:async()=>{await gate.promise;connection.observe(null,false);},launch:async()=>{count++;}});
    const old=one.show();one.hide();const next=one.show();gate.resolve();await Promise.all([old,next]);assert.strictEqual(count,1,'Only the newest visible epoch may launch');}
  {let errors=0, count=0;const connection=new EngineConnection();
    const one=new PanelEngineActivation({connection,probe:async()=>connection.observe(null,false),launch:async()=>{count++;throw Error('shell failed');},onError:()=>errors++});
    await one.show();await one.show();assert.strictEqual(count,1);assert.strictEqual(errors,1,'No unhandled rejection or automatic failure loop');
    one.hide();await one.show();assert.strictEqual(count,2);}
  {let count=0;const connection=new EngineConnection();connection.observe(null,false);await connection.launch(async()=> '');
    const one=new PanelEngineActivation({connection,probe:async()=>connection.observe(null,false),launch:async()=>{count++;}});
    await one.show();assert.strictEqual(count,0,'Do not race a manual launch already awaiting health');}

  // Execute actual main.js lifecycle callbacks with a small DOM/UXP substitute.
  const main=fs.readFileSync('Retouch_Studio/local_engine/main.js','utf8');
  const docListeners={}, windowListeners={};let external=0;
  const connection=new EngineConnection();
  const context={engineRecovery:connection,probeEngine:async()=>connection.observe(null,false),
    startEngineFromPanel:async()=>{external++;},diag(){},errorText:e=>e.message,
    document:{visibilityState:'hidden',addEventListener:(event,callback)=>{docListeners[event]=callback;}},
    window:{addEventListener:(event,callback)=>{windowListeners[event]=callback;}},
    require:()=>({PanelEngineActivation}),BOOT_TIME:Date.now()-5000,panelWasHidden:false,uxpPanelHooksRegistered:false,getDocument:()=>null,openWorkspaceOnce(){}};
  vm.createContext(context);
  vm.runInContext(main.slice(main.indexOf('const engineActivation ='),main.indexOf('let engineStartupText =')),context);
  vm.runInContext(main.slice(main.indexOf('/* Перехід панелі hidden'),main.indexOf('/* Клік будь-де по картці')),context);
  await context.activatePanelEngine();assert.strictEqual(external,0,'A hidden restored plugin must not start');
  context.document.visibilityState='visible';docListeners.visibilitychange();
  await new Promise(setImmediate);assert.strictEqual(external,0,'Initial host restore is not a user activation');
  context.document.visibilityState='hidden';docListeners.visibilitychange();
  context.document.visibilityState='visible';docListeners.visibilitychange();
  await new Promise(setImmediate);assert.strictEqual(external,1);
  assert(!windowListeners.focus&&!docListeners.focusin,'Ordinary focus no longer triggers activation');
  context.document.visibilityState='hidden';docListeners.visibilitychange();
  context.document.visibilityState='visible';docListeners.visibilitychange();
  await context.activatePanelEngine();assert.strictEqual(external,2);
  const background=main.slice(main.indexOf('function checkLocalEngine()'),main.indexOf('function setPanelState()'));
  assert(!background.includes('activatePanelEngine')&&!background.includes('startEngineFromPanel'));
  const register=fs.readFileSync('Retouch_Studio/local_engine/register_engine.ps1','utf8');
  assert(register.includes("$run.GetValue('RetouchStudioEngine', $null)"));
  assert(register.includes('Legacy Windows login autostart: OFF'));
  assert(!register.includes('$run.SetValue'));
  console.log('2.0.21: opening/hidden/focus lifecycle, late-probe cancellation, no boot/focus launch, reachable/mismatch/error guards and legacy-autostart verification OK');
})().catch(error=>{console.error(error);process.exitCode=1;});
