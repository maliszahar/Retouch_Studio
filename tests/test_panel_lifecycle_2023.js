/* Native UXP v5 lifecycle, mocked only: not an actual Photoshop click test. */
const assert=require('assert');
const fs=require('fs');
const vm=require('vm');
const {PanelLifecycle,registerPanelLifecycle}=require('../Retouch_Studio/local_engine/panel_lifecycle.js');
const tick=()=>new Promise(setImmediate);
(async()=>{
  for(const showFirst of [true,false]){
    let opened=0,activated=0,hidden=0;
    const c=new PanelLifecycle({open:()=>{opened++;return new Promise(()=>{});},activate:()=>{activated++;return new Promise(()=>{});},hide:()=>hidden++});
    if(showFirst){assert.strictEqual(c.show(),undefined);await tick();assert.strictEqual(opened,0);c.ready();}
    else{c.ready();await tick();assert.strictEqual(opened,0);assert.strictEqual(c.show(),undefined);}
    await tick();assert.strictEqual(opened,1);assert.strictEqual(activated,1);
    c.show();c.ready();await tick();assert.strictEqual(opened,1,'Duplicate hooks/load cannot reset masks');
    c.hide();assert.strictEqual(hidden,1);c.show();await tick();assert.strictEqual(opened,2);
  }
  {let opened=0;const c=new PanelLifecycle({open:()=>opened++,activate(){},hide(){}});
   c.ready();c.show();c.hide();await tick();assert.strictEqual(opened,0,'Hide cancels deferred show');
   c.show();await tick();assert.strictEqual(opened,1);}
  {let errors=0,opened=0;const c=new PanelLifecycle({open:()=>{opened++;},activate:()=>Promise.reject(Error('no protocol')),hide(){},onError:()=>errors++});
   c.ready();c.show();await tick();assert.strictEqual(opened,1);assert.strictEqual(errors,1,'An engine failure leaves UI available');}
  assert.strictEqual(registerPanelLifecycle({},'panel',{}),false);
  assert.throws(()=>registerPanelLifecycle({setup(){throw Error('already registered');}},'panel',{}));

  const main=fs.readFileSync('Retouch_Studio/local_engine/main.js','utf8');
  const version=JSON.parse(fs.readFileSync('Retouch_Studio/local_engine/manifest.json','utf8')).version;
  for(const showBeforeBoot of [true,false]){
    const el=new Map();const $=id=>{if(!el.has(id))el.set(id,{style:{},classList:{remove(){}}});return el.get(id);};
    let setupCalls=0,opened=0,activated=0,hidden=0,hooks;
    const context={$,BUILD_VERSION:version,diag(){},errorText:e=>e.message,
      document:{visibilityState:'hidden',body:{classList:{remove(){}}},querySelector:()=>({style:{}})},
      engineActivation:{show:()=>{activated++;},hide:()=>hidden++},
      openWorkspace:async()=>{opened++;$('workspace').style.display='block';},
      require:name=>{
        if(name==='./panel_lifecycle.js')return {PanelLifecycle,registerPanelLifecycle};
        assert.strictEqual(name,'uxp');return {entrypoints:{setup:config=>{setupCalls++;hooks=config.panels.retouchStudioPanel;}}};
      }};
    vm.createContext(context);
    vm.runInContext(main.slice(main.indexOf('function activatePanelEngine('),main.indexOf('let engineStartupText =')),context);
    vm.runInContext(main.slice(main.indexOf('const {PanelLifecycle,'),main.indexOf('const SUBJECT_UK')),context);
    vm.runInContext(main.slice(main.indexOf('function isWorkspaceOpen()'),main.indexOf('if (document.readyState ===')),context);
    vm.runInContext(main.slice(main.indexOf('/* Official manifest-v5 lifecycle;')),context);
    assert.strictEqual(setupCalls,1);assert.strictEqual(opened,0);
    if(showBeforeBoot){assert.strictEqual(hooks.show({},{}),undefined);context.bootPanel();}
    else{context.bootPanel();await tick();assert.strictEqual(opened,0,'Boot alone is silent');assert.strictEqual(hooks.show({},{}),undefined);}
    await tick();assert.strictEqual(opened,1,'First native show opens directly, no 2.5s delay or second click');
    assert.strictEqual(activated,1,'Native show works even before DOM visibilityState catches up');
    context.bootPanel();assert.strictEqual($('workspace').style.display,'block','Late/repeated load must not close the shown UI');
    hooks.show({},{});await tick();assert.strictEqual(opened,1);
    hooks.hide({},{});assert.strictEqual(hidden,1);hooks.show({},{});await tick();
    assert.strictEqual(opened,1,'A native hide/show preserves an already open session rather than resetting');
    assert.strictEqual(activated,2,'Re-show can recover an offline server');
  }
  const {EngineConnection}=require('../Retouch_Studio/local_engine/engine_connection.js');
  const builds=JSON.parse(main.match(/const COMPATIBLE_ENGINE_BUILDS = (\[[^\n]+\]);/)[1]);
  for(const build of [version,'2.0.22','2.0.21','2.0.20','unknown']){
    const logs=[];const c=new EngineConnection();
    const ctx={engineRecovery:c,COMPATIBLE_ENGINE_BUILDS:builds,BUILD_VERSION:version,
      ENGINE_URLS:['engine'],engineBuild:null,engineDevice:null,engineUrl:null,
      engineHttpReachable:false,engineStartupError:null,localEngineReady:false,engineStartupText:'',
      engineFailStreak:0,lastEngineState:null,buildMismatchToasted:false,lastProbeAdviceAt:0,
      tryEngineUrl:async()=>({ok:true,base:'engine',status:200,ms:2,ready:true,engineBuild:build,engineDir:'D:\\Engine'}),
      diag:line=>logs.push(line),toast(){},updateEngineUi(){}};
    vm.createContext(ctx);
    vm.runInContext(main.slice(main.indexOf('async function probeEngineInner('),main.indexOf('function checkLocalEngine()')),ctx);
    await ctx.probeEngineInner(true);
    assert.strictEqual(ctx.localEngineReady,builds.includes(build));
    assert(logs.some(line=>line.includes('Версії:')&&line.includes(version)&&line.includes(build)));
    assert(logs.some(line=>line.includes('Папка живого рушія: D:')));
  }
  assert(!main.includes('window.addEventListener("focus"'));
  assert(!main.includes('document.addEventListener("focusin"'));
  console.log('2.0.23: native first-show before/after load, no second click, immediate hook return, hide cancellation, dedup, preserved session and boot-only silence OK');
})().catch(e=>{console.error(e);process.exitCode=1;});
