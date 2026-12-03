/* Цільовий тест 2.0.9: дитина перед мамою й вибір у UXP-подібному DOM. */
const assert = require("assert");
const {WorkflowState, personMarkerPositions, markerTouchesMasks} = require("../Retouch_Studio/local_engine/workflow_state.js");
const {createPeoplePanel} = require("../Retouch_Studio/local_engine/workflow_panel.js");
function coverage(rectangles) {
  return {cols:100, rows:100, width:100, height:100,
    cells:Array.from({length:100}, (_, y) => Array.from({length:100}, (_, x) =>
      rectangles.some(r => x >= r.x && x < r.x+r.w && y >= r.y && y < r.y+r.h) ? "1" : "0").join(""))};
}
const mom = {x:35,y:18,w:30,h:72}, child = {x:47,y:53,w:16,h:42};
const people = [
  {mask:"MOM",overlay:"OVERLAY_MOM",width:100,height:100,head:{x:.42,y:.18,w:.16,h:.15}, maskCoverage:coverage([mom])},
  {mask:"CHILD",overlay:"OVERLAY_CHILD",width:100,height:100,head:{x:.50,y:.53,w:.13,h:.12}, maskCoverage:coverage([child])},
];
const general = {mask:"ALL",overlay:"OVERLAY_ALL",width:100,height:100,maskCoverage:coverage([mom,child])};
const photo = {left:0,top:0,width:500,height:500}, viewport = {w:500,h:500};
const positions = personMarkerPositions(people,photo,viewport,28,[general]);
assert(positions.every(Boolean), "Обидва номери мають знайти вільне місце");
for (const [i,r] of positions.entries()) {
  assert(r.y+r.h+6 <= people[i].head.y*photo.height, "Коло лишається над головою");
  assert(!markerTouchesMasks(r,people.concat(general),photo), "Жодна маска не торкається кола");
}
assert(Math.abs(positions[1].x - (people[1].head.x+people[1].head.w/2)*500+14) > 28,
  "Номер дитини потрібно відсунути з живота мами");
// Після зуму/панорами перевіряються нові екранні координати й та сама маска.
for (const zoom of [0.7,1.5,3]) {
  const p = {left:-50,top:-20,width:500*zoom,height:500*zoom};
  for (const r of personMarkerPositions(people,p,viewport,28,[general]).filter(Boolean)) {
    assert(!markerTouchesMasks(r,people.concat(general),p));
    assert(r.x+p.left >= 0 && r.y+p.top >= 0);
  }
}
// Збережена вручну позиція на масці не повинна залишатися там після перерахунку.
const manualPeople = people.map(p => ({...p}));
manualPeople[1].marker={x:.55,y:.48};
const manual = personMarkerPositions(manualPeople,photo,viewport,28,[general]);
assert(!markerTouchesMasks(manual[1],people.concat(general),photo));

class Element {
  constructor(tag = "div") { this.tag=tag;this.id="";this.style={};this.children=[];this.events={};this.attrs={};
    this.classList={toggle:()=>{},contains:()=>false}; }
  appendChild(el) {el.parentNode=this;this.children.push(el);return el;}
  removeChild(el) {this.children=this.children.filter(e=>e!==el);el.parentNode=null;return el;}
  // Навмисно немає replaceChild — код перемикання не має залежати від нього.
  getAttribute(k) {return this.attrs[k] || null;}
  setAttribute(k,v) {this.attrs[k]=v;}
  removeAttribute(k) {delete this.attrs[k];}
  addEventListener(k,fn) {(this.events[k] ||= []).push(fn);}
  trigger(k) {for (const fn of this.events[k] || []) fn({key:"Enter",stopPropagation(){},preventDefault(){}});}
}
const root = new Element();
function find(el,id) {if(el.id===id)return el;for(const c of el.children){const r=find(c,id);if(r)return r;}}
const $ = id => {let el=find(root,id);if(!el){el=new Element();el.id=id;root.appendChild(el);}return el;};
["workflowOverlay","workflowMarkers"].forEach($);
global.document={createElement:tag=>new Element(tag),querySelectorAll:()=>[]};
const logs=[];
const panel=createPeoplePanel({$,doc:()=>({id:1}),clear:el=>{for(const c of [...el.children])el.removeChild(c);},
  notify:()=>{},log:message=>logs.push(message),rect:()=>photo,viewport:()=>viewport,
  ready:async()=>{},capture:async()=>({}),endpoint:()=>"",snapshot:()=>({sliders:{}}),restore:async()=>{},timeout:p=>p});
const state=panel.getState();
state.setGeneral(general);state.confirmGeneral();state.addVariant("M",{people});panel.render();
const firstOverlay=$("workflowOverlay");assert(firstOverlay.src.endsWith("OVERLAY_MOM"));
const secondMarker=$("workflowMarkers").children[1];
secondMarker.trigger("pointerdown");
assert.strictEqual(state.selected,0,"Down does not select or redraw the marker");
assert.strictEqual($("workflowMarkers").children[1],secondMarker);
secondMarker.trigger("click");
assert.strictEqual(state.selected,1);
assert($("workflowOverlay").src.endsWith("OVERLAY_CHILD"));
assert.strictEqual(firstOverlay.style.display,"none");
assert.notStrictEqual(firstOverlay,$("workflowOverlay"));
assert.strictEqual($("workflowMarkers").children.length,2);
// Запасний координатний шлях, коли UXP не віддає click самому елементу.
const p=personMarkerPositions(state.people(),photo,viewport,28,[general])[0];
assert(panel.pickMarker({x:p.x+14,y:p.y+14}));
assert.strictEqual(state.selected,0);
assert($("workflowOverlay").src.endsWith("OVERLAY_MOM"));
state.visible=false;panel.render();
$("workflowPeople").children[1].trigger("click");
assert.strictEqual(state.selected,1);
assert.strictEqual(state.visible,true);
assert.strictEqual($("workflowOverlay").style.display,"block");
assert($("workflowOverlay").src.endsWith("OVERLAY_CHILD"));
assert(logs.some(line=>line.includes("ВИБРАНО ЛЮДИНУ 2")));
console.log("2.0.9: circles avoid all masks, zoom/manual positions, pointerdown, coordinate fallback and overlay switching OK");
