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
   resetRetouch:overrides.resetRetouch,
   cutout:async(...args)=>cutouts.push(args),snapshot:()=>({sliders:{}}),restore:()=>{}});
 return {panel,$,calls,notices,logs,cutouts,setDoc:d=>current=d,setOpen:x=>opened=x,
   counts:()=>({captures,starts,uploads})};
}
(async()=>{
 // General foreground cutout before splitting; afterward selected person wins.
 let h=harness();await h.panel.autoDetect();
 assert.strictEqual(h.$('cutoutLayerButton').disabled,false);
 h.$('cutoutLayerButton').click();await settle();
 assert.strictEqual(h.cutouts[0][1].mask,'GENERAL');
 let s=h.panel.getState();s.confirmGeneral();s.addVariant('M',{people:[person,{...person,head:{x:.7,y:.4,w:.1,h:.1},mask:'PERSON2'}]});
 h.panel.render();const nodes=h.$('workflowMarkers').children.slice();
 nodes[1].click();h.panel.render();
 assert.strictEqual(h.$('workflowMarkers').children[1],nodes[1],'Redraw must retain hit target');
 h.$('cutoutLayerButton').click();await settle();assert.strictEqual(h.cutouts[1][1].mask,'PERSON2');
 assert.throws(()=>s.updateGeneral(mask),/похідні маски/);

 // Diagnostic red/yellow is never passed to Photoshop's cutout, even while shown.
 s.variant().review={overlay:'DIAGNOSTIC',unassigned_pixels:3,overlap_pixels:0};
 h.$('workflowReview').click();await settle();
 assert.strictEqual(s.reviewVisible,true);
 h.$('cutoutLayerButton').click();await settle();
 assert.strictEqual(h.cutouts[2][1].mask,'PERSON2');
 nodes[1].click();await settle();
 assert.strictEqual(s.reviewVisible,false,'same-person click exits review mode');

 // Empty foreground still exposes correction, but cannot create a cutout.
 h=harness();h.panel.getState().setGeneral({...mask,empty:true});h.panel.render();
 assert.strictEqual(h.$('workflowEdit').style.display,'block');
 assert.strictEqual(h.$('cutoutLayerButton').disabled,true);

 // No detections in either model must not hide manual addition.
 h=harness();s=h.panel.getState();Object.assign(s,{jpeg:'abc'});s.setGeneral(mask);s.confirmGeneral();
 s.addVariant('M',{people:[]});s.addVariant('X',{people:[]});s.choose('X');h.panel.render();
 assert.strictEqual(h.$('workflowAdd').style.display,'block');
 // Actual blank-lasso action on the empty X variant; M must stay independent.
 h=harness({request:async url=>url.endsWith('/poll')?{state:'done',result:person}:undefined});
 s=h.panel.getState();s.jpeg='abc';s.setGeneral(mask);s.confirmGeneral();
 s.addVariant('M',{people:[]});s.addVariant('X',{people:[]});s.choose('X');h.panel.render();
 h.$('workflowAdd').click();await settle();
 assert.strictEqual(s.people().length,1);assert.strictEqual(s.variants.M.people.length,0);
 assert(h.calls.some(c=>c.url.endsWith('/start')&&c.data.blank===true&&c.data.limit==='GENERAL'));

 // Cache hit avoids repeated JPEG; a cache miss uploads again.
 let cached=true;
 h=harness({request:async url=>url.endsWith('/photo_status')?{complete:cached}:undefined});
 await h.panel.autoDetect();h.$('workflowEdit').click();await settle();
 assert.strictEqual(h.counts().uploads,1);cached=false;
 h.$('workflowEdit').click();await settle();assert.strictEqual(h.counts().uploads,2);

 // A permanent capture error attempts only once; explicit retry is allowed.
 h=harness({capture:()=>{throw Error('missing model');}});
 await h.panel.autoDetect();for(let i=0;i<4;i++)h.panel.sync();await settle();
 assert.strictEqual(h.counts().captures,1);await h.panel.autoDetect(true);assert.strictEqual(h.counts().captures,2);
 h.setOpen(false);await h.panel.autoDetect(true);assert.strictEqual(h.counts().captures,2);

 // A failed poll resumes the same job on manual retry, never a duplicate start.
 let failedPoll=false;
 h=harness({request:async url=>{
   if(url.endsWith('/poll')&&!failedPoll){failedPoll=true;throw Error('network unavailable');}
 }});
 await h.panel.autoDetect();assert(h.panel.isBusy());
 await h.panel.autoDetect(true);assert.strictEqual(h.counts().starts,1);
 assert.strictEqual(h.panel.getState().general.mask,'GENERAL');

 // Reset at each asynchronous boundary. Late replies never mutate the replacement session.
 for(const phase of ['ready','capture','photo_chunk','start','poll']){
   const gate=deferred(),entered=deferred();let blocked=false;
   h=harness({
     ready:phase==='ready'?()=>{entered.resolve();return gate.promise;}:undefined,
     capture:phase==='capture'?()=>{entered.resolve();return gate.promise;}:undefined,
     request:async(url)=>{
       if(!blocked && url.endsWith('/'+phase)){
         blocked=true;entered.resolve();await gate.promise;
         if(phase==='start')return {job_id:'late'};
         if(phase==='poll')return {state:'done',result:mask};
         return {complete:true};
       }
     }
   });
   const operation=h.panel.autoDetect();await entered.promise;
   const old=h.panel.getState(),reset=h.panel.resetAll();
   assert.strictEqual(h.panel.getState(),old,"keep masks until cancellation succeeds");
   gate.resolve({jpeg:'abc',width:100,height:100});
   await Promise.all([operation,reset]);await settle();
   assert.notStrictEqual(h.panel.getState(),old);
   assert.strictEqual(h.panel.getState().general,null,phase);
   assert(!h.panel.isBusy(),phase);
   assert(!h.logs.some(l=>l.includes('accept')||l.includes('null')),phase);
   if(phase==='start')assert(h.calls.some(c=>c.url.endsWith('/release')&&c.data.job_id==='late'));
   if(phase==='poll')assert(h.calls.some(c=>c.url.endsWith('/release')&&c.data.job_id==='job1'));
   h.panel.sync();await settle();assert.strictEqual(h.panel.getState().general,null,'Reset must not re-detect');
 }
 // Native reset is awaited before replacing masks, from either Cancel button.
 const resetGate=deferred();let resetDoc=null;
 h=harness({resetRetouch:async id=>{resetDoc=id;await resetGate.promise;}});
 await h.panel.autoDetect();const kept=h.panel.getState();
 const cancelling=h.panel.resetAll();await settle();
 assert.equal(resetDoc,7);assert.strictEqual(h.panel.getState(),kept);
 resetGate.resolve();assert.equal(await cancelling,true);
 assert.notStrictEqual(h.panel.getState(),kept);
 h=harness({resetRetouch:async()=>{throw Error('native modal refused');}});
 await h.panel.autoDetect();const preserved=h.panel.getState();
 assert.equal(await h.panel.resetAll(),false);
 assert.strictEqual(h.panel.getState(),preserved,'failed cancel must preserve masks');
 h.$('workflowReset').click();await settle();h.$('workflowReset').click();await settle();
 assert.strictEqual(h.panel.getState(),preserved,'second reset route uses same native guard');
 console.log('2.0.14: general/person cutout, stable marker nodes, zero detections, manual retry and reset at five await boundaries OK');
})().catch(e=>{console.error(e);process.exitCode=1;});
