/* 2.0.10: native click без bubbling/координат, mouse-only UXP та захоплення подій. */
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");
const {createPeoplePanel} = require("../Retouch_Studio/local_engine/workflow_panel.js");
class Element {
  constructor(tag="div") {this.tag=tag;this.children=[];this.attrs={};this.events={};this.style={};this.id="";
    this.classList={toggle(){},contains(){return false;}};}
  appendChild(el){el.parentNode=this;this.children.push(el);return el;}
  removeChild(el){this.children=this.children.filter(c=>c!==el);el.parentNode=null;}
  setAttribute(k,v){this.attrs[k]=v;}
  getAttribute(k){return this.attrs[k] ?? null;}
  removeAttribute(k){delete this.attrs[k];}
  addEventListener(type,fn){(this.events[type] ||= []).push(fn);}
  // Native-віджет навмисно НЕ піднімає подію до батьківського div.
  trigger(type, extra={}) {const e={target:this,preventDefault(){this.prevented=true;},stopPropagation(){this.stopped=true;},...extra};
    for(const fn of this.events[type] || []) fn(e);return e;}
}
const root=new Element();
function find(el,id){if(el.id===id)return el;for(const c of el.children){const found=find(c,id);if(found)return found;}}
const $=id=>{let el=find(root,id);if(!el){el=new Element();el.id=id;root.appendChild(el);}return el;};
global.document={createElement:tag=>new Element(tag),querySelectorAll:()=>[]};
["workflowMarkers","workflowOverlay"].forEach($);
const messages=[], logs=[];
let snapshotFails=false;
const photo={left:20,top:20,width:400,height:450}, viewport={w:500,h:500};
const grid={cols:1,rows:1,width:2,height:2,cells:["0"]};
const panel=createPeoplePanel({$,doc:()=>({id:7}),clear:el=>{for(const c of [...el.children])el.removeChild(c);},
  notify:msg=>messages.push(msg),log:msg=>logs.push(msg),rect:()=>photo,viewport:()=>viewport,
  ready:async()=>{},capture:async()=>({}),endpoint:()=>"",timeout:p=>p,
  snapshot:()=>{if(snapshotFails)throw new Error("slider unavailable");return {sliders:{}};},restore:async()=>{}});
const state=panel.getState();
state.setGeneral({mask:"ALL",overlay:"ALL",maskCoverage:grid});state.confirmGeneral();
state.addVariant("M",{people:[0.2,0.65].map((x,i)=>({mask:`MASK_${i}`,overlay:`OVERLAY_${i}`,width:2,height:2,
  head:{x,y:.35,w:.1,h:.1},maskCoverage:grid}))});
panel.render();
// 2.0.13: пряма кнопка; down не змінює стан/DOM, click вибирає.
function native(index){return $("workflowMarkers").children[index];}
assert.strictEqual(native(1).tag,"div");
assert.strictEqual(native(1).getAttribute("role"),"button");
assert.strictEqual(native(1).textContent,"2");
assert.strictEqual(native(1).children.length,0);
assert.strictEqual(native(1).style.backgroundColor,"transparent");
assert.strictEqual($("workflowMarkers").style.width,undefined);
const before=native(1), initial=state.selected;
for(const type of ["pointerdown","mousedown"]){
  const e=before.trigger(type);
  assert(e.stopped && !e.prevented);
  assert.strictEqual(state.selected,initial);
  assert.strictEqual(native(1),before,"Down must not recreate native button");
}
const clicked=before.trigger("click",{type:"click"});
assert(clicked.stopped && !clicked.prevented);
assert.strictEqual(state.selected,1);assert.strictEqual(state.person().mask,"MASK_1");
assert($("workflowOverlay").src.endsWith("OVERLAY_1"));
assert($("workflowSelectionDebug").textContent.includes("вибір виконано"));
native(0).trigger("click",{type:"click"});
assert.strictEqual(state.selected,0);
assert(messages.includes("Обрано людину 1") && messages.includes("Обрано людину 2"));
state.person().profile="woman";snapshotFails=true;
native(1).trigger("click",{type:"click"});
assert.strictEqual(state.selected,1,"Snapshot failure must not block selection");
assert(logs.some(s=>s.includes("slider unavailable")));

const main=fs.readFileSync("Retouch_Studio/local_engine/main.js","utf8");
const listeners={};
const frame={getBoundingClientRect:()=>({left:100,top:50}),
  addEventListener(type,fn){listeners[type]=fn;}};
const context={frameEl:frame,peoplePanel:panel,dragging:{sx:0},isWorkspaceOpen:()=>true,
  $: $,window:{scrollX:0,scrollY:0}};
vm.createContext(context);
const local=main.slice(main.indexOf("function localPoint(event)"),main.indexOf("function photoFraction"));
const router=main.slice(main.indexOf("function handlePersonMarkerEvent("),main.indexOf("/* Перетягування (панорама)"));
vm.runInContext(local+router,context);
assert.deepStrictEqual(Object.keys(listeners),["click"],"No capture/down routes");
// Навіть прямий виклик router на down не обирає й не скасовує native-click.
assert.strictEqual(context.handlePersonMarkerEvent({type:"mousedown",target:native(0),
  preventDefault(){throw Error("Must not cancel down");}}),false);
assert.strictEqual(state.selected,1);
const event={type:"click",target:native(0),preventDefault(){this.prevented=true;},stopPropagation(){this.stopped=true;}};
listeners.click(event);assert.strictEqual(state.selected,0);
assert(!event.prevented && event.stopped);assert.strictEqual(context.dragging,null);
// Запасний hit-test на click: page-координати, не native target.
const wrapper=native(1);
const x=parseFloat(wrapper.style.left)+14, y=parseFloat(wrapper.style.top)+14;
const pageEvent={type:"click",target:{},pageX:100+x,pageY:50+y,
  preventDefault(){throw Error("Must not cancel click");},stopPropagation(){}};
listeners.click(pageEvent);assert.strictEqual(state.selected,1);
// Down на координаті кола резервує його від панорами, але не обирає.
const first=native(0), point={x:parseFloat(first.style.left)+14,y:parseFloat(first.style.top)+14};
assert(panel.isMarkerPoint(point));assert.strictEqual(state.selected,1);
const panStart=main.slice(main.indexOf('frameEl.addEventListener(DOWN_EVENT,'),main.indexOf('window.addEventListener(MOVE_EVENT,'));
context.DOWN_EVENT="mousedown";
vm.runInContext(panStart,context);
listeners.mousedown({clientX:100+point.x,clientY:50+point.y,
  preventDefault(){throw Error("Marker down must not be cancelled by pan");}});
assert.strictEqual(state.selected,1);assert.strictEqual(native(0),first);
const alien=new Element("button");alien.setAttribute("data-person-index","0");alien.setAttribute("data-marker-doc","999");
assert.strictEqual(panel.handleMarkerEvent({type:"click",target:alien}),false);
assert.strictEqual(state.selected,1);
let prevented=false;
assert.strictEqual(context.handlePersonMarkerEvent({type:"click",target:{},clientX:5,clientY:5,
  preventDefault(){prevented=true;}}),false);
assert.strictEqual(prevented,false);
// Busy: helpers return actual select=false, not a false-positive handled=true.
$("workflowSeparate").trigger("click",{type:"click"});
assert(panel.isBusy());
assert(native(0).disabled);
assert.strictEqual(panel.handleMarkerEvent({type:"click",target:native(0)}),false);
assert.strictEqual(panel.pickMarker(point),false);
assert.strictEqual(state.selected,1);
console.log("2.0.14: direct transparent circle, down preserves DOM/default, click-only selection, diagnostics and truthful busy result OK");
