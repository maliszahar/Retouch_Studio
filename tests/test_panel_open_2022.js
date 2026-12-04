/* Run actual main.js boot/timer/lifecycle handlers; not Windows Photoshop. */
const assert=require('assert');
const fs=require('fs');
const vm=require('vm');
const main=fs.readFileSync('Retouch_Studio/local_engine/main.js','utf8');
const version=JSON.parse(fs.readFileSync('Retouch_Studio/local_engine/manifest.json','utf8')).version;
(async()=>{
  const elements=new Map();const callbacks={};const windowCallbacks={};
  const $=id=>{if(!elements.has(id))elements.set(id,{style:{},classList:{remove(){}},addEventListener:(event,fn)=>{callbacks[id+':'+event]=fn;}});return elements.get(id);};
  const launcher={style:{}};
  let time=0,doc=null,opens=0,launches=0,previews=0,probes=0,syncs=0;
  let timer;
  const context={$,BUILD_VERSION:version,BOOT_TIME:0,panelWasHidden:false,autoOpenInFlight:false,
    panelDomReady:false,uxpPanelHooksRegistered:false,panelLifecycle:{ready(){}},
    engineActivation:{hide(){}},activatePanelEngine:()=>{launches++;},
    diag(){},errorText:e=>e.message,
    document:{visibilityState:'visible',body:{classList:{remove(){}}},
      querySelector:()=>launcher,addEventListener:(event,fn)=>{callbacks['doc:'+event]=fn;}},
    window:{addEventListener:(event,fn)=>{windowCallbacks[event]=fn;}},
    Date:{now:()=>time},isWorkspaceOpen:()=>$('workspace').style.display==='block',
    openWorkspace:async()=>{opens++;$('workspace').style.display='block';},
    getDocument:()=>doc,currentDocument:null,peoplePanel:{sync(){syncs++;}},
    previewDocId:null,previewImage:null,runPreviewWithLog:()=>{previews++;},checkLocalEngine:()=>{probes++;},
    setInterval:fn=>{timer=fn;}};
  vm.createContext(context);
  vm.runInContext(main.slice(main.indexOf('async function openWorkspaceOnce('),main.indexOf('function bootPanel()')),context);
  vm.runInContext(main.slice(main.indexOf('function bootPanel()'),main.indexOf('if (document.readyState ===')),context);
  // Even a host-restored visible DOM with an old open style starts at the launcher.
  $('workspace').style.display='block';context.bootPanel();
  assert.strictEqual($('workspace').style.display,'none');assert.strictEqual(launcher.style.display,'flex');
  assert.strictEqual(opens,0);assert.strictEqual(launches,0,'Boot must not dispatch a Windows protocol');
  vm.runInContext(main.slice(main.indexOf('setInterval(() => {\n  currentDocument'),main.indexOf('window.addEventListener("resize"')),context);
  for(let i=0;i<100;i++){
    time+=4000;doc=i%3?{id:i}:null;timer();
  }
  assert.strictEqual(opens,0,'Photo arrival/change and 400s of polling cannot open the workspace');
  assert.strictEqual(previews,0,'A closed workspace does not capture photos');
  assert.strictEqual(probes,100);assert.strictEqual(syncs,100,'Background health and workflow bookkeeping survive');
  vm.runInContext(main.slice(main.indexOf('/* Перехід панелі hidden'),main.indexOf('/* Клік будь-де по картці')),context);
  assert(!windowCallbacks.focus&&!callbacks['doc:focusin'],'No focus-based opening handlers');
  callbacks['doc:visibilitychange']();assert.strictEqual(opens,0,'Late initial host-visible event is not a click');
  // During startup even a restore hide/show pair is ignored.
  time=1000;context.document.visibilityState='hidden';callbacks['doc:visibilitychange']();
  context.document.visibilityState='visible';callbacks['doc:visibilitychange']();assert.strictEqual(opens,0);
  // Reopening a previously hidden panel after startup is the host's RS icon signal.
  time=10000;context.document.visibilityState='hidden';callbacks['doc:visibilitychange']();
  context.document.visibilityState='visible';callbacks['doc:visibilitychange']();await new Promise(setImmediate);
  assert.strictEqual(opens,1);assert.strictEqual(launches,1);
  callbacks['doc:visibilitychange']();await new Promise(setImmediate);assert.strictEqual(opens,1,'Duplicate visible notifications do not reopen');
  // A closed workspace never reappears after the former 20-second timeout.
  $('workspace').style.display='none';
  for(let i=0;i<100;i++){time+=4000;timer();}
  assert.strictEqual(opens,1);assert.strictEqual(launches,1);
  // Both button click and its bubble to the mini-card are deduplicated by the real opener.
  vm.runInContext(main.split('\n').find(line=>line.startsWith('$("openWorkspace").addEventListener')),context);
  vm.runInContext(main.slice(main.indexOf('/* Клік будь-де по картці'),main.indexOf('/* 2.0.3: окремий модуль процесу')),context);
  callbacks['openWorkspace:click']();callbacks['miniCard:click']({target:{closest:()=>null}});
  await new Promise(setImmediate);assert.strictEqual(opens,2,'Bubbled click cannot reset masks/open twice');
  $('workspace').style.display='block';doc={id:999};timer();assert(previews>0,'Open workspace still follows document changes');
  assert(!main.includes('lastWorkspaceCloseAt'));assert(!main.includes('lastAutoOpenDocId'));
  const html=fs.readFileSync('Retouch_Studio/local_engine/index.html','utf8');
  assert(html.includes('<div id="workspace" style="display:none">'));
  assert(!html.includes('САМ при вході Windows'));
  console.log('2.0.22: no boot/photo/focus/timed reopening, initial restore guard, RS visibility reopen, explicit button/card dedup and open-only previews OK');
})().catch(error=>{console.error(error);process.exitCode=1;});
