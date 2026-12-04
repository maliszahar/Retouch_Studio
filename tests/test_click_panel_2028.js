/* Audit regressions: lifecycle races, general cutout, zero detections. Not a UXP test. */
const assert = require('assert');
const {createPeoplePanel} = require('../Retouch_Studio/local_engine/workflow_panel.js');
class Element {
  constructor(tag='div') { Object.assign(this,{tag,children:[],attrs:{},events:{},style:{},id:'',classList:{toggle(){}}}); }
  appendChild(el){el.parentNode=this;this.children.push(el);return el;}
  removeChild(el){this.children=this.children.filter(x=>x!==el);el.parentNode=null;}
  setAttribute(k,v){this.attrs[k]=v;} getAttribute(k){return this.attrs[k]??null;} removeAttribute(k){delete this.attrs[k];}
  addEventListener(t,f){(this.events[t]||=[]).push(f);}
  click(){for(const f of this.events.click||[])f({type:'click',target:this,stopPropagation(){}});}
}
const tick=()=>new Promise(r=>setImmediate(r));
const settle=async()=>{for(let i=0;i<12;i++)await tick();};
function deferred(){let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};}
const coverage={cols:1,rows:1,width:100,height:100,cells:['0']};
const mask={mask:'GENERAL',overlay:'GREEN',width:100,height:100,empty:false,maskCoverage:coverage};
const person={...mask,mask:'PERSON',head:{x:.4,y:.4,w:.1,h:.1}};
function harness(overrides={}){
 const root=new Element(),els={};
 const $=id=>els[id]|| (els[id]=root.appendChild(Object.assign(new Element(),{id})));
 global.document={createElement:t=>new Element(t),querySelectorAll:()=>[]};
 let current={id:7},opened=true, captures=0, starts=0,uploads=0; const calls=[],notices=[],logs=[],cutouts=[];
 const response=data=>({ok:true,text:async()=>JSON.stringify({ok:true,...data})});
 global.fetch=async(url,opts)=>{
   const data=JSON.parse(opts.body);calls.push({url,data});
   if(overrides.request){const special=await overrides.request(url,data);if(special)return response(special);}
   if(url.endsWith('/photo_status'))return response({complete:true});
   if(url.endsWith('/photo_chunk')){uploads++;return response({complete:true});}
   if(url.endsWith('/release'))return response({});
   if(url.endsWith('/start'))return response({job_id:'job'+(++starts)});
   if(url.endsWith('/poll'))return response({state:'done',result:mask});
   throw Error(url);
 };
 const panel=createPeoplePanel({$,doc:()=>current,documentIds:()=>current?[current.id]:[],workspaceOpen:()=>opened,
   clear:e=>{for(const c of [...e.children])e.removeChild(c);},notify:m=>notices.push(m),log:m=>logs.push(m),
   rect:()=>({left:10,top:10,width:100,height:100}),viewport:()=>({w:250,h:200}),
   capture:async()=>{captures++;return overrides.capture?overrides.capture():{jpeg:'abc',width:100,height:100};},
   ready:async()=>overrides.ready?overrides.ready():undefined,endpoint:()=>'',timeout:p=>p,
   cutout:async(...args)=>cutouts.push(args),snapshot:()=>({sliders:{}}),restore:()=>{}});
 return {panel,$,calls,notices,logs,cutouts,setDoc:d=>current=d,setOpen:x=>opened=x,
   counts:()=>({captures,starts,uploads})};
}
(async()=>{
 const hold=deferred();let polls=0;
 const changed={masks:[{...person,mask:'CLICKED'},null],click:{changed_pixels:8,tolerance:12}};
 const h=harness({request:async(url,data)=>{
   if(url.endsWith('/poll')){polls++;if(polls===1)return hold.promise;return {state:'done',result:{...changed,masks:[{...person,mask:'LATEST'},null]}};}
 }});
 const s=h.panel.getState();s.jpeg='abc';s.width=100;s.height=100;s.setGeneral(mask);s.confirmGeneral();
 s.addVariant('SAM31',{people:[person,{...person,mask:'BOY',sam31_id:2}]});s.select(0);h.panel.render();
 h.$('workflowClickAdd').click();await settle();assert.equal(s.clickMode,'add');
 assert(!h.panel.wantsClick({x:0,y:0}));assert(h.panel.wantsClick({x:60,y:60}));
 assert(h.panel.clickAt({x:60,y:60}));await settle();assert(h.panel.isBusy());
 function input(value){for(const f of h.$('workflowClickTolerance').events.input)f({target:{value}});}
 input(25);input(40);input(8);
 assert.equal(h.counts().starts,1,'one job in flight');
 hold.resolve({state:'done',result:changed});await settle();
 assert.equal(s.person().mask,'PERSON','outdated result discarded before debounce flush');
 await new Promise(r=>setTimeout(r,250));await settle();
 assert.equal(s.person().mask,'LATEST');assert.equal(s.clickHistory.length,1);
 const starts=h.calls.filter(c=>c.url.endsWith('/start')).map(c=>c.data);
 assert.equal(starts.length,2);assert.equal(starts[0].op,'click_edit');assert.equal(starts[1].tolerance,8);
 assert.deepStrictEqual(starts[1].masks,['PERSON','BOY']);
 assert.deepStrictEqual(starts[0].point,[.5,.5]);
 h.$('workflowClickUndo').click();await settle();assert.equal(s.person().mask,'PERSON');
 h.$('workflowClickOff').click();assert.equal(s.clickMode,'');assert(!h.panel.wantsClick({x:60,y:60}));
 // Off while a request is unresolved prevents a late mask from applying.
 const late=deferred();const h2=harness({request:async url=>url.endsWith('/poll')?late.promise:undefined});
 const s2=h2.panel.getState();s2.jpeg='abc';s2.setGeneral(mask);s2.confirmGeneral();s2.addVariant('SAM31',{people:[person]});
 h2.panel.render();h2.$('workflowClickAdd').click();await settle();h2.panel.clickAt({x:60,y:60});await settle();
 h2.$('workflowClickOff').click();late.resolve({state:'done',result:{...changed,masks:[{...person,mask:'LATE'}]}});await settle();
 assert.equal(s2.person().mask,'PERSON');assert.equal(s2.clickHistory.length,0);
 console.log('2.0.28 panel: real click/slider handlers, latest-only debounce, baseline payload, undo and off during request OK');
})().catch(e=>{console.error(e);process.exitCode=1;});
