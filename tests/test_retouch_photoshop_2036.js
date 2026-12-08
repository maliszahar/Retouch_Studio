"use strict";
// Mocked Photoshop contracts, not a real UXP/Photoshop execution.
const assert=require('assert');
const {createRetouchController,encode,decode}=require('../Retouch_Studio/local_engine/retouch_controller.js');
const {WorkflowState}=require('../Retouch_Studio/local_engine/workflow_state.js');
for(const n of [0,1,2,3,17,1000,400003]){
 const bytes=Uint8Array.from({length:n},(_,i)=>i%256);
 assert.equal(encode(bytes),Buffer.from(bytes).toString('base64'));
 assert.deepStrictEqual(decode(encode(bytes),n),bytes);
}
for(const [text,size] of [['x',1],['====',1],['AA?=',2],['AAA=',1],['AA==',3]])assert.throws(()=>decode(text,size));
const mask=name=>({mask:name,overlay:'GREEN',width:128,height:128,empty:false,head:{x:.4,y:.1,w:.2,h:.2}});
function fixture(depth=8){
 const s=new WorkflowState(1);s.width=s.height=128;s.sourceBounds={left:0,top:0};s.sourceHistory=10;
 const general=mask('GENERAL');s.setGeneral(general);
 s.useGeneralAsSingle();assert.strictEqual(s.person().mask,general.mask);assert.strictEqual(s.displayMask().mask,general.mask);
 assert.equal(s.phase,'select');assert(s.generalConfirmed);assert.equal(s.person().profile,'unknown');
 assert.throws(()=>s.useGeneralAsSingle());
 s.person().profile='woman';
 s.acceptSkin({...mask('SKIN'),kind:'skin'},{id:s.person().id,mask:s.person().mask});
 const accepted=s.skinForSelected();s.confirmPerson();
 assert.strictEqual(s.skinForSelected(),accepted,'real SINGLE -> skin -> profile -> confirm -> native retouch path');
 assert(s.canRetouch());
 const Type=depth===16?Uint16Array:Uint8Array,source=new Type(128*128*3).fill(depth===16?33333:130);
 const original=source.slice(),doc={id:1,width:128,height:128,rev:10,layers:[{id:1}]};
 let active=doc,serial=1,captures=0,disposed=0;const calls=[],writes=[];
 const api={currentDocument:()=>active,history:d=>d.rev,isRGBDocument:()=>true,normalBlendMode:'normal',
  modal:async fn=>fn(),createLayer:async(d,name)=>{
   d.rev++;const layer={id:++serial,name,visible:true,delete:async()=>{doc.layers=doc.layers.filter(l=>l.id!==layer.id);doc.rev++;}};
   doc.layers.unshift(layer);return layer;
  },imaging:{
   getPixels:async({sourceBounds:b})=>{captures++;return {sourceBounds:b,imageData:{width:b.right-b.left,height:b.bottom-b.top,
    components:3,componentSize:depth,colorProfile:'sRGB IEC61966-2.1',getData:async()=>source.slice(),dispose(){disposed++;}}};},
   createImageDataFromBuffer:async(pixels,options)=>({pixels,options,dispose(){disposed++;}}),
   putPixels:async opts=>{writes.push(opts);}
  }};
 const controller=createRetouchController(api);
 let gate=null,finishChanged=1;
 const run=async(op,p)=>{
  calls.push({op,p});if(gate)await gate(op,p);
  if(op==='retouch_prepare')return {roi:[0,0,128,128],ownership:'PNG',source_size:[128,128]};
  if(op==='retouch_parse')return {alpha:'A',model_alpha:'M'};
  if(op==='retouch_detect')return {holes:'H'};
  if(op==='retouch_inpaint' || op==='retouch_blend')return {target:'T'};
  if(op==='retouch_finish'){
   const pixels=source.slice();pixels[0]+=1;
   const support=new Uint8Array(128*128);support[0]=255;
   return {rendered:encode(new Uint8Array(pixels.buffer)),support:encode(support),changed:finishChanged,outside_unchanged:true};
  }
  throw Error(op);
 };
 const apply=extra=>controller.apply({session:s,mode:'soft_local',amount:.7,consent:true,run,validate(){},...extra});
 return {s,doc,source,original,controller,apply,calls,writes,counts:()=>({captures,disposed}),setGate:g=>gate=g,setChanged:n=>finishChanged=n,setDoc:d=>active=d};
}
(async()=>{
 for(const depth of [8,16]){
  const f=fixture(depth),before=JSON.stringify(f.s.person());
  const result=await f.apply();assert.equal(result.changed,1);assert(f.controller.hasResult(f.s));
  assert.deepStrictEqual(f.calls.map(c=>c.op),['retouch_prepare','retouch_parse','retouch_detect','retouch_inpaint','retouch_finish']);
  assert.deepStrictEqual(f.source,f.original);assert.equal(f.counts().captures,1);
  assert.equal(f.writes.length,1);assert.equal(f.writes[0].imageData.pixels.constructor,depth===16?Uint16Array:Uint8Array);
  assert.equal(f.writes[0].imageData.pixels[3],depth===16?65535:255);
  assert.equal(f.writes[0].imageData.pixels[7],0,'no double alpha and no outside-support pixels');
  assert.equal(f.doc.layers[0].opacity,100);const first=f.doc.layers[0];
  assert.equal(await f.controller.compare(f.s),false);assert.equal(first.visible,false);
  assert.equal(await f.controller.compare(f.s),true);
  const count=f.calls.length;await f.apply({amount:.35});
  assert.deepStrictEqual(f.calls.slice(count).map(c=>c.op),['retouch_finish'],'strength change does not load a model');
  assert.equal(f.counts().captures,1,'source snapshot not retouched composite');assert.equal(first.visible,false);
  await f.apply({mode:'abpn'});assert(f.calls.some(c=>c.op==='retouch_blend'));
  assert.equal(f.calls.at(-2).p.native,f.calls.find(c=>c.op==='retouch_parse').p.native,'model switch reads same original');
  assert.equal(JSON.stringify(f.s.person()),before,'profile/masks/settings untouched');
  const layers=f.doc.layers.length,zero=await f.apply({amount:0});assert(zero.zero);assert.equal(f.doc.layers.length,layers);
  assert.equal(f.doc.layers[0].visible,false);
  f.doc.rev++;await assert.rejects(f.apply(),/Історія/);
  f.controller.closeMissing([]);assert(!f.controller.hasResult(f.s));
 }
 for(const depth of [8,16]){
  const f=fixture(depth);await f.apply();await f.apply({mode:'abpn'});
  const owned=f.doc.layers.filter(l=>l.id!==1),count=f.doc.layers.length;
  const manual={id:999,visible:true};f.doc.layers.push(manual);
  // Explicit Cancel also works after unrelated history edits or native Undo.
  f.doc.rev++;
  await f.controller.reset(1);
  assert(owned.every(l=>l.visible===false),'all generated variants hidden');
  assert.equal(manual.visible,true,'user layer untouched');
  assert.equal(f.doc.layers.length,count+1,'no layer deleted');
  assert(!f.controller.hasResult(f.s));
  const next=fixture(depth).s;next.sourceHistory=f.doc.rev;
  await f.apply({session:next,mode:'soft'});
  assert.equal(f.counts().captures,2,'new session captures after owned layers hidden');
  assert.deepStrictEqual(f.source,f.original,'original RGB unchanged');
  await f.controller.reset(1);await f.controller.reset(1);
 }
 {
  const f=fixture();await f.apply();f.setDoc({id:2});
  await assert.rejects(f.controller.reset(1),/Документ змінився/);
  assert(f.controller.hasResult(f.s),'failed reset preserves old state');
  f.setDoc(f.doc);f.doc.layers=f.doc.layers.filter(l=>l.id===1);
  await f.controller.reset(1);assert(!f.controller.hasResult(f.s),'external Undo removed owned layer');
 }
 {
  const f=fixture();await assert.rejects(f.apply({consent:false}),/дозвольте/);assert.equal(f.calls.length,0);
  f.s.sourceHistory=9;await assert.rejects(f.apply(),/Фото змінилося/);assert.equal(f.doc.layers.length,1);
 }
 {
  const f=fixture();f.setGate(async op=>{if(op==='retouch_parse')f.s.person().mask='CHANGED';});
  await assert.rejects(f.apply(),/Застарілу/);assert.equal(f.doc.layers.length,1);
 }
 {
  const f=fixture();f.setGate(async op=>{if(op==='retouch_finish')f.doc.rev++;});
  await assert.rejects(f.apply(),/Оригінал змінився/);assert.equal(f.doc.layers.length,1);
 }
 {
  const f=fixture();f.setChanged(0);await assert.rejects(f.apply(),/видимих змін немає/);assert.equal(f.doc.layers.length,1);
 }
 {
  const f=fixture();let release;f.setGate(op=>op==='retouch_parse'?new Promise(r=>release=r):undefined);
  const pending=f.apply();for(let n=0;n<10&&!release;n++)await new Promise(r=>setImmediate(r));
  await assert.rejects(f.apply(),/уже виконується/);release();await pending;
 }
 console.log('2.0.36: single-person bypass, actual controller/native8+16 mocks, model/strength switching, original/alpha/masks/history/stale guards OK; no real Photoshop');
})().catch(error=>{console.error(error);process.exit(1);});
