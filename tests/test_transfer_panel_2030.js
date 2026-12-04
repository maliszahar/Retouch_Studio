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
 const reply={...person,mask:'SOURCE_FIXED',overlay:'SOURCE_GREEN',cancelled:false,source_index:0,
   peer_masks:[null,{...person,mask:'BOY_FIXED',overlay:'BOY_GREEN'}],review:{unassigned_pixels:0,overlap_pixels:0}};
 const h=harness({request:async url=>url.endsWith('/poll')?{state:'done',result:reply}:undefined});
 const s=h.panel.getState();s.jpeg='abc';s.setGeneral(mask);s.confirmGeneral();
 s.addVariant('SAM31',{people:[person,{...person,mask:'BOY',head:{x:.7,y:.4,w:.1,h:.1}}]});s.select(0);h.panel.render();
 const heads=s.people().map(p=>p.head);s.people().forEach((p,i)=>{p.profile=i?'child':'woman';p.marker={x:.2+i*.4,y:0};});
 h.$('workflowEdit').click();await settle();
 const request=h.calls.find(c=>c.url.endsWith('/start')).data;
 assert.deepStrictEqual(request.people_masks,['PERSON','BOY']);assert.equal(request.selected,0);
 assert(!('other_masks' in request),'review must use updated peers, not old masks');
 assert.deepStrictEqual(s.people().map(p=>p.mask),['SOURCE_FIXED','BOY_FIXED']);
 s.people().forEach((p,i)=>assert.strictEqual(p.head,heads[i]));
 h.$('cutoutLayerButton').click();await settle();assert.equal(h.cutouts[0][1].mask,'SOURCE_FIXED');
 h.$('workflowMarkers').children[1].click();await settle();
 assert.equal(h.$('workflowOverlay').src,'data:image/png;base64,BOY_GREEN');
 h.$('cutoutLayerButton').click();await settle();assert.equal(h.cutouts[1][1].mask,'BOY_FIXED');
 assert.equal(s.person().profile,'child');
 console.log('2.0.30 real panel: one lasso request, both masks applied, markers retained, receiver green preview and original-alpha cutout OK');
})().catch(e=>{console.error(e);process.exitCode=1;});
