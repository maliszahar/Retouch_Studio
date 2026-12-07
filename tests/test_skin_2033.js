/* Skin preview through real panel events and mocked HTTP, not Photoshop. */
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
   retouch:overrides.retouch,cutout:async(...args)=>cutouts.push(args),snapshot:()=>({sliders:{}}),restore:()=>{}});
 return {panel,$,calls,notices,logs,cutouts,setDoc:d=>current=d,setOpen:x=>opened=x,
   counts:()=>({captures,starts,uploads})};
}
(async()=>{
 let result={...mask,kind:'skin',mask:'SKIN',overlay:'CYAN',skin_info:{edited:false,method:'sapiens2_fullframe_v1',model:'sapiens2_1b',model_name:'Sapiens2 SEG 1B'}};
 const h=harness({request:async url=>url.endsWith('/poll')?{state:'done',result}:undefined});
 const s=h.panel.getState();s.jpeg='abc';s.setGeneral(mask);s.confirmGeneral();
 s.addVariant('SAM31',{people:[person,{...person,mask:'BOY',head:{x:.7,y:.4,w:.1,h:.1}}]});s.select(0);
 s.person().profile='woman';s.person().settings={sliders:{}};s.person().confirmed=true;
 const before=JSON.stringify(s.people());h.panel.render();
 assert.equal(h.$('workflowSkinToggle').style.display,'none');
 h.$('workflowSkin').click();await settle();
 let request=h.calls.find(c=>c.url.endsWith('/start')).data;
 assert.equal(request.op,'skin');assert.equal(request.skin_model,'sapiens2_1b');assert.equal(request.mask,'PERSON');assert(!('people_masks' in request));
 assert.equal(h.counts().starts,1,'one click starts one automatic worker job, not manual substeps');
 assert(h.logs.some(n=>n.includes('Sapiens2 SEG 1B')));
 assert(h.logs.some(n=>n.includes('процес завершено')));
 assert(h.notices.some(n=>n.includes('Sapiens2 завершила аналіз')));
 assert.equal(h.$('workflowOverlay').src,'data:image/png;base64,CYAN');
 assert.equal(s.person().mask,'PERSON');assert.equal(s.people()[1].skin,undefined);
 assert.equal(s.person().profile,'woman');assert(s.person().confirmed);
 assert(h.$('workflowSkinInfo').textContent.includes('НЕ ретушується'));
 assert(h.$('workflowSkinInfo').textContent.includes('ще не захищені'));
 h.$('cutoutLayerButton').click();await settle();assert.equal(h.cutouts[0][1].mask,'PERSON');
 h.$('workflowSkinToggle').click();await settle();assert.equal(h.$('workflowOverlay').src,'data:image/png;base64,GREEN');
 h.$('workflowSkinToggle').click();await settle();assert.equal(h.$('workflowOverlay').src,'data:image/png;base64,CYAN');
 // Clicking the already selected marker must also return to the person, not early-return.
 h.$('workflowMarkers').children[0].click();await settle();assert.equal(s.skinVisible,false);
 h.$('workflowSkinToggle').click();await settle();
 result={...result,mask:'SKIN_FIXED',overlay:'CYAN_FIXED',cancelled:false,skin_info:{edited:true}};
 h.$('workflowSkinEdit').click();await settle();
 request=h.calls.filter(c=>c.url.endsWith('/start')).at(-1).data;
 assert.equal(request.op,'skin_edit');assert.equal(request.mask,'SKIN');assert.equal(request.limit,'PERSON');
 assert(!('people_masks' in request));assert.equal(s.skinForSelected().mask,'SKIN_FIXED');
 h.$('workflowMarkers').children[1].click();await settle();
 assert.equal(s.selected,1);assert.equal(s.skinVisible,false);assert.equal(s.skinForSelected(),null);
 assert.equal(h.$('workflowSkinEdit').style.display,'none');
 h.$('workflowMarkers').children[0].click();await settle();assert.equal(s.skinForSelected().mask,'SKIN_FIXED');
 h.$('workflowSkinModel').value='sapiens2_04b';
 result={...result,skin_info:{model:'sapiens2_04b',model_name:'Sapiens2 SEG 0.4B'}};
 h.$('workflowSkin').click();await settle();
 request=h.calls.filter(c=>c.url.endsWith('/start')).at(-1).data;
 assert.equal(request.skin_model,'sapiens2_04b');assert.equal(request.mask,'PERSON');
 assert(h.$('workflowSkinInfo').textContent.includes('Sapiens2 SEG 0.4B'));
 const stored=s.person().skin;
 result={cancelled:true};h.$('workflowSkinEdit').click();await settle();assert.strictEqual(s.person().skin,stored);
 // Geometry/profile/markers/raw mask untouched by generating and editing skin.
 delete s.person().skin;assert.equal(JSON.stringify(s.people()),before);s.person().skin=stored;
 // Failure is not a destructive replacement.
 result={...mask,kind:'skin',width:7};h.$('workflowSkin').click();await settle();assert.strictEqual(s.person().skin,stored);
 assert(h.notices.some(n=>n.includes('Некоректний результат')));
 h.$('workflowSkinToggle').click();await settle();
 h.$('workflowDiagnosticStage').events.change[0]({target:{value:'boxes'}});assert.equal(s.skinVisible,false);
 // A pending request cannot attach to another person's mask.
 const gate=deferred();
 const h2=harness({request:async url=>url.endsWith('/poll')?(await gate.promise,{state:'done',result:{...mask,kind:'skin'}}):undefined});
 const s2=h2.panel.getState();s2.jpeg='abc';s2.setGeneral(mask);s2.confirmGeneral();s2.addVariant('SAM31',{people:[person]});s2.select(0);
 h2.$('workflowSkin').click();await settle();assert(h2.$('workflowSkin').disabled);assert(h2.$('workflowSkinModel').disabled);
 s2.person().mask='NEW_PERSON';gate.resolve();await settle();assert.equal(s2.skinForSelected(),null);
 assert(h2.notices.some(n=>n.includes('застарілу шкіру')));
 // 2.0.36: single-person button goes straight to skin, NEVER calls SAM.
 const h3=harness({request:async url=>url.endsWith('/poll')?{state:'done',result:{...mask,kind:'skin',mask:'SINGLE_SKIN'}}:undefined,retouch:async({session,run,validate})=>{
   validate();assert.equal(session.person().mask,'GENERAL');
   assert(h3.$('retouchMode').disabled);await run('retouch_finish',{mode:'soft'});return {changed:1};
 }});
 const s3=h3.panel.getState();s3.jpeg='abc';s3.setGeneral({...mask,head:person.head});h3.panel.render();
 assert.equal(h3.$('workflowSingle').style.display,'block');
 h3.$('workflowSingle').click();await settle();
 assert.equal(s3.people().length,1);assert.equal(s3.person().mask,'GENERAL');assert.equal(s3.model,'SINGLE');
 assert.deepStrictEqual(h3.calls.filter(c=>c.url.endsWith('/start')).map(c=>c.data.op),['skin']);assert.equal(h3.$('workflowSkin').style.display,'block');
 assert.equal(s3.skinForSelected().mask,'SINGLE_SKIN');
 assert.equal(h3.$('workflowSeparate').style.display,'none');
 s3.person().profile='woman';s3.person().confirmed=true;
 s3.acceptSkin({...mask,kind:'skin'}, {id:s3.person().id,mask:s3.person().mask});
 await h3.panel.retouchSelected();
 assert(h3.calls.some(c=>c.data.op==='retouch_finish'));assert.equal(s3.skinVisible,false);assert.equal(s3.visible,false);
 assert.equal(h3.$('retouchMode').disabled,false);
 console.log('2.0.33 panel: original person cutout, cyan preview/toggle, existing skin lasso, Cancel/failure/stale isolation OK');
})().catch(e=>{console.error(e);process.exitCode=1;});
