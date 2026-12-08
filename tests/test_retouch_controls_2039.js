"use strict";
// Exercise the actual UI handlers, not a copied implementation. No real UXP.
const assert=require('assert'),fs=require('fs'),vm=require('vm');
const base='../Retouch_Studio/local_engine/';
const main=fs.readFileSync(require.resolve(base+'main.js'),'utf8');
const html=fs.readFileSync(require.resolve(base+'index.html'),'utf8');
const els={},messages=[];let nativeBusy=false,panelBusy=false;
function $(id){return els[id] ||= {value:'soft_local',attrs:{},events:{},textContent:'',
 setAttribute(k,v){this.attrs[k]=v;},addEventListener(k,fn){this.events[k]=fn;}};}
const start=main.indexOf('const retouchModeButtons =');
const end=main.indexOf('for(const [id,kind]',start);
assert(start>0 && end>start);
vm.runInNewContext(main.slice(start,end),{$,toast:m=>messages.push(m),
 nativeRetouch:{isBusy:()=>nativeBusy},peoplePanel:{isBusy:()=>panelBusy},
 require:()=>require(base+'retouch_controller.js')});
for(const [id,mode] of [['retouchModeLocal','soft_local'],['retouchModeAbpn','abpn'],['retouchModeSoft','soft']]){
 assert(html.includes('id="'+id+'"'));
 $(id).events.click();assert.equal($('retouchMode').value,mode);
 assert.equal($(id).attrs['aria-pressed'],'true');assert($(id).textContent.startsWith('[Обрано]'));
 assert(messages.at(-1).includes('Застосувати вибраний режим'));
 for(const other of ['retouchModeLocal','retouchModeAbpn','retouchModeSoft'].filter(x=>x!==id))
  assert.equal($(other).attrs['aria-pressed'],'false');
}
nativeBusy=true;$('retouchModeLocal').events.click();assert.equal($('retouchMode').value,'soft');
nativeBusy=false;panelBusy=true;$('retouchModeAbpn').events.click();assert.equal($('retouchMode').value,'soft');
panelBusy=false;$('retouchMode').value='abpn';$('retouchMode').events.change();
assert.equal($('retouchModeAbpn').attrs['aria-pressed'],'true');
assert(main.includes('await nativeRetouch.reset(docId)'));
assert(main.includes('retouchedPreviewURI=null;previewIsRetouched=false;'));
const close=main.slice(main.indexOf('function closeWorkspacePanel()'),main.indexOf('/* ---------- Події'));
assert(!close.includes('resetAll()'),'closing must preserve masks and native original');
console.log('2.0.39: actual mode-button handlers, selected indicator, busy guards, explicit apply guidance and close/reset wiring OK; no real UXP');
