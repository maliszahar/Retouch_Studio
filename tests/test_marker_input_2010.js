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
function native(index){return $("workflowMarkers").children[index].children[0];}
assert.strictEqual(native(1).tag,"span"); // 2.0.12: no native button / gray widget
assert.strictEqual($("workflowMarkers").children[1].tag,"div");
assert.strictEqual($("workflowMarkers").style.width,"500px");
assert.strictEqual($("workflowMarkers").style.height,"500px");
native(1).trigger("click"); // жодного clientX і bubbling, лише прямий native click
assert.strictEqual(state.selected,1);assert.strictEqual(state.person().mask,"MASK_1");
assert($("workflowOverlay").src.endsWith("OVERLAY_1"));
native(0).trigger("mousedown"); // pointerdown не надходить узагалі
assert.strictEqual(state.selected,0);
assert(messages.includes("Обрано людину 1") && messages.includes("Обрано людину 2"));
state.person().profile="woman";snapshotFails=true;
native(1).trigger("click");
assert.strictEqual(state.selected,1,"Збій збереження повзунків не блокує вибір");
assert(logs.some(s=>s.includes("slider unavailable")));

const main=fs.readFileSync("Retouch_Studio/local_engine/main.js","utf8");
const listeners={document:{},frame:{}};
const frame={onpointerdown:null, // UXP повідомляє про pointer-підтримку, але надсилає mouse.
  getBoundingClientRect:()=>({left:100,top:50}),
  addEventListener(type,fn){listeners.frame[type]=fn;}};
const context={frameEl:frame,peoplePanel:panel,dragging:{sx:0},isWorkspaceOpen:()=>true,
  $: $,window:{scrollX:0,scrollY:0},document:{addEventListener(type,fn,capture){assert.strictEqual(capture,true);listeners.document[type]=fn;}}};
vm.createContext(context);
const local=main.slice(main.indexOf("function localPoint(event)"),main.indexOf("function photoFraction"));
const router=main.slice(main.indexOf("function handlePersonMarkerEvent("),main.indexOf("/* Перетягування (панорама)"));
vm.runInContext(local+router,context);
assert.deepStrictEqual(Object.keys(listeners.document).sort(),["click","mousedown","pointerdown"]);
assert.deepStrictEqual(Object.keys(listeners.frame).sort(),["click","mousedown","pointerdown"]);
// Capture-шлях вибирає native target без координат, не покладаючись на локальні обробники.
const event={target:native(0),preventDefault(){this.prevented=true;},stopPropagation(){this.stopped=true;}};
listeners.document.click(event);assert.strictEqual(state.selected,0);
assert(event.prevented && event.stopped);assert.strictEqual(context.dragging,null);
// Прямий click на фото без bubbling/capture теж має вибирати цифру.
const photoHandlers = $("photoImage").events;
const visibleMarker = $("workflowMarkers").children[1];
photoHandlers.click[photoHandlers.click.length-1]({target:$("photoImage"),
  clientX:100+parseFloat(visibleMarker.style.left)+14,
  clientY:50+parseFloat(visibleMarker.style.top)+14,preventDefault(){},stopPropagation(){}});
assert.strictEqual(state.selected,1);
// Capture не реалізований: frame отримує лише mouse, координати pageX/pageY.
const wrapper=$("workflowMarkers").children[1];
const x=parseFloat(wrapper.style.left)+14, y=parseFloat(wrapper.style.top)+14;
const pageEvent={target:{},pageX:100+x,pageY:50+y,preventDefault(){},stopPropagation(){}};
listeners.frame.mousedown(pageEvent);assert.strictEqual(state.selected,1);
// Застаріла кнопка від іншого документа не перемикає поточну сесію.
const alien=new Element("button");alien.setAttribute("data-person-index","0");alien.setAttribute("data-marker-doc","999");
assert.strictEqual(panel.handleMarkerEvent({target:alien}),false);assert.strictEqual(state.selected,1);
// Події в налаштуваннях поза фреймом не обирають людину й не блокуються.
let prevented=false;
assert.strictEqual(context.handlePersonMarkerEvent({target:{},clientX:5,clientY:5,preventDefault(){prevented=true;}}),false);
assert.strictEqual(prevented,false);
console.log("2.0.10: native click, no bubbling, mouse-only events, capture fallback, page coordinates and snapshot failure OK");
