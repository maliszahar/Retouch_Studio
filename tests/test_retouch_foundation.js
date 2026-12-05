"use strict";
// Synthetic UXP contracts only. Does not claim real Photoshop/native16 QA.
const assert = require("assert");
const {createRetouchState} = require("../Retouch_Studio/local_engine/retouch_state.js");
const {createRetouchImaging} = require("../Retouch_Studio/local_engine/retouch_imaging.js");
const makeBasis = (extra={}) => ({documentId:1,sourceRevision:"original-A",personId:7,
  personMask:"person-7-mask",skinMask:"person-7-skin",protectionRevision:"parse-1",
  neighboursRevision:"neighbour-masks-1",roiRevision:"face-roi-1",modelRevision:"abpn-checkpoint-sha",
  colorProfile:"sRGB IEC61966-2.1",...extra});
function stateTests() {
  const s=createRetouchState(), a=makeBasis(), b=makeBasis({personId:12,personMask:"person-12-mask"});
  let disposed=0;
  const result=()=>({kind:"native_face_result",dispose(){disposed++;}});
  s.setStrength(a,.21);s.setStrength(b,.79);
  assert.equal(s.strength(a),.21);assert.equal(s.strength(b),.79);
  const t=s.begin(a), r=result();s.accept(t,a,r);
  assert.strictEqual(s.cached(a),r);
  s.setStrength(a,0);assert.strictEqual(s.cached(a),r); // no inference invalidation
  for (const key of Object.keys(a)) {
    const changed={...a,[key]:typeof a[key]==="number" ? a[key]+1 : a[key]+"changed"};
    assert.strictEqual(s.cached(changed),null,key);
    const ticket=s.begin(a);
    assert.throws(()=>s.accept(ticket,changed,result()),/Застарілу/,key);
  }
  const old=s.begin(a), latest=s.begin(a);
  assert.throws(()=>s.accept(old,a,result()),/Застарілу/);
  const beforeReplace=disposed;
  s.accept(latest,a,result());assert.equal(disposed,beforeReplace+1);
  const ta=s.begin(a),tb=s.begin(b);
  s.accept(ta,a,result());s.accept(tb,b,result()); // neighbour does not cancel work
  const cancelled=s.begin(a);s.cancel(a);assert.throws(()=>s.accept(cancelled,a,result()),/Застарілу/);
  const stale=s.begin(a);s.reset();assert.throws(()=>s.accept(stale,a,result()),/Застарілу/);
  assert.equal(s.cached(a),null);
  const otherDoc=makeBasis({documentId:2});
  s.accept(s.begin(a),a,result());s.accept(s.begin(otherDoc),otherDoc,result());
  const pending=s.begin(b);s.closeDocument(1);
  assert.equal(s.cached(a),null);assert(s.cached(otherDoc));
  assert.throws(()=>s.accept(pending,b,result()),/Застарілу/);
  s.removePerson(2,7);assert.equal(s.cached(otherDoc),null);
  for(const value of [NaN,Infinity,-.1,1.01,"0.5",null,true]) assert.throws(()=>s.setStrength(a,value));
  for(const key of Object.keys(a)) assert.throws(()=>s.begin({...a,[key]:null}));
  assert.throws(()=>s.begin(makeBasis({personId:0})));
}
function fixture({depth=16,width=515,height=3,components=3}={}) {
  const Type=depth===16 ? Uint16Array : Uint8Array;
  const max=depth===16 ? 65535 : 255;
  const doc={id:44,width,height,layers:[{id:1}],rev:"source-1"};
  let active=doc, disposed=0, writes=[], creates=0, deletes=0, modes=0;
  const pixels=new Type(width*height*components);
  for(let i=0;i<width*height;i++){
    pixels[i*components]=(i*111+10001)%max;
    pixels[i*components+1]=(i*113+30003)%max;
    pixels[i*components+2]=(i*117+60007)%max;
    if(components===4)pixels[i*components+3]=max;
  }
  const imaging={
    async getPixels(opts){
      assert.equal(opts.componentSize,-1);assert.equal(opts.applyAlpha,false);
      const b=opts.sourceBounds,w=b.right-b.left,h=b.bottom-b.top;
      const data=new Type(w*h*components);
      for(let row=0;row<h;row++){
        const start=((b.top+row)*width+b.left)*components;
        data.set(pixels.subarray(start,start+w*components),row*w*components);
      }
      return {sourceBounds:{...b},imageData:{width:w,height:h,components,componentSize:depth,
        colorProfile:"sRGB IEC61966-2.1",async getData(options){assert.deepEqual(options,{chunky:true,fullRange:true});return data;},
        dispose(){disposed++;}}};
    },
    async createImageDataFromBuffer(data,options){
      assert(data instanceof Type);assert.equal(options.fullRange,true);assert.equal(options.components,4);
      assert.equal(options.colorProfile,"sRGB IEC61966-2.1");
      return {data:data.slice(),options,dispose(){disposed++;}};
    },
    async putPixels(opts){writes.push(opts);}
  };
  const deps={imaging,currentDocument:()=>active,revision:d=>d.rev,isRGBDocument:()=>true,normalBlendMode:"normal",
    modal:async fn=>{modes++;return fn();},
    async createLayer(d,name){
      creates++;const layer={id:100+creates,name,visible:true,async delete(){deletes++;d.layers=d.layers.filter(l=>l!==layer);}};
      d.layers.push(layer);d.rev="own-layer-created";return layer;
    }};
  return {deps,doc,pixels,imaging,Type,max,setActive:d=>{active=d;},
    stats:()=>({disposed,writes,creates,deletes,modes})};
}
async function imagingTests(){
  for(const depth of [8,16]){
    const f=fixture({depth}),api=createRetouchImaging(f.deps),s=await api.capture();
    const roi={left:1,top:0,right:514,bottom:3};
    const native=s.readROI(roi),first=native.slice();
    assert.equal(native[0],f.pixels[3]);assert(native instanceof f.Type);
    native.fill(0);assert.deepEqual(s.readROI(roi),first);
    assert.equal(s.componentSize,depth);assert.equal(s.sourceRevision,"source-1");
    assert.equal(f.stats().disposed,2); // two capture tiles
    const rgb=first.slice(),alpha=new Uint8Array(513*3).fill(255);
    alpha[0]=0;alpha[1]=33;
    let checks=0;
    const request={source:s,roi,renderedRGB:rgb,effectAlpha:alpha,personId:7,amount:.35,validateCurrent(){checks++;}};
    assert.equal(await api.writeNewLayer({...request,amount:0}),null);
    assert.equal(f.stats().creates,0);
    const layer=await api.writeNewLayer(request);
    assert.equal(layer.opacity,100);assert.equal(layer.blendMode,"normal");assert.equal(layer.visible,true);
    assert(layer.name.includes("7"));assert.equal(f.stats().creates,1);assert.equal(f.stats().writes.length,2);
    const [firstWrite,lastWrite]=f.stats().writes;
    assert.equal(firstWrite.documentID,44);assert.equal(firstWrite.layerID,101);
    assert.deepEqual(firstWrite.targetBounds,{left:1,top:0});assert.deepEqual(lastWrite.targetBounds,{left:513,top:0});
    const rgba=firstWrite.imageData.data;
    assert.equal(rgba[3],0);assert.equal(rgba[7],f.max); // do NOT apply soft alpha twice
    assert.equal(rgba[4],first[3]);
    assert.equal(f.stats().disposed,4);
    assert(checks>=4);assert.deepEqual(s.readROI(roi),first); // source did not become output
    // A changed document cannot reuse a fresh result without revalidation.
    await assert.rejects(api.writeNewLayer(request),/Документ змінився після/);
    s.dispose();assert.throws(()=>s.readROI(roi),/звільнено/);
    await assert.rejects(api.writeNewLayer(request),/Немає живого native/);
  }
  {
    const f=fixture(),api=createRetouchImaging(f.deps),s=await api.capture();
    f.doc.rev="external-edit";
    await assert.rejects(api.writeNewLayer({source:s,roi:{left:0,top:0,right:1,bottom:1},renderedRGB:new Uint16Array(3),
      effectAlpha:new Uint8Array([255]),personId:1,amount:1,validateCurrent(){}}),/Документ змінився після/);
    assert.equal(f.stats().creates,0);
  }
  {
    const f=fixture(),api=createRetouchImaging(f.deps),s=await api.capture();
    f.imaging.putPixels=async()=>{throw Error("write-failed");};
    await assert.rejects(api.writeNewLayer({source:s,roi:{left:0,top:0,right:1,bottom:1},renderedRGB:new Uint16Array(3),
      effectAlpha:new Uint8Array([255]),personId:1,amount:1,validateCurrent(){}}),/write-failed/);
    assert.equal(f.stats().deletes,1);assert.equal(f.doc.layers.length,1);assert.equal(f.stats().disposed,3);
  }
  {
    const f=fixture();f.deps.createLayer=async()=>f.doc.layers[0];
    const api=createRetouchImaging(f.deps),s=await api.capture();
    await assert.rejects(api.writeNewLayer({source:s,roi:{left:0,top:0,right:1,bottom:1},renderedRGB:new Uint16Array(3),
      effectAlpha:new Uint8Array([255]),personId:1,amount:1,validateCurrent(){}}),/новий шар/);
    assert.equal(f.stats().writes.length,0);assert.equal(f.stats().deletes,0);
  }
  {
    const f=fixture();f.deps.isRGBDocument=()=>false;
    await assert.rejects(createRetouchImaging(f.deps).capture(),/лише RGB/);
    assert.equal(f.stats().modes,0);
  }
  {
    const f=fixture({components:4});f.pixels[3]=32000;
    await assert.rejects(createRetouchImaging(f.deps).capture(),/Прозорий/);
    assert.equal(f.stats().disposed,1);
  }
  {
    const f=fixture();const get=f.imaging.getPixels;
    f.imaging.getPixels=async opts=>{const r=await get(opts);r.sourceBounds.left++;return r;};
    await assert.rejects(createRetouchImaging(f.deps).capture(),/Зміщені/);
    assert.equal(f.stats().disposed,1);
  }
  {
    const f=fixture();const get=f.imaging.getPixels;
    f.imaging.getPixels=async opts=>{const r=await get(opts);r.imageData.componentSize=32;return r;};
    await assert.rejects(createRetouchImaging(f.deps).capture(),/глибину/);
    assert.equal(f.stats().disposed,1);
  }
  {
    const f=fixture();const get=f.imaging.getPixels;
    f.imaging.getPixels=async opts=>{const r=await get(opts);f.doc.rev="edited";return r;};
    await assert.rejects(createRetouchImaging(f.deps).capture(),/Оригінал змінився/);
  }
  {
    const f=fixture(),api=createRetouchImaging(f.deps),s=await api.capture();
    f.setActive({...f.doc,id:45});
    await assert.rejects(api.writeNewLayer({source:s,roi:{left:0,top:0,right:1,bottom:1},renderedRGB:new Uint16Array(3),
      effectAlpha:new Uint8Array([255]),personId:1,amount:1,validateCurrent(){}}),/Документ\/розмір/);
    assert.equal(f.stats().creates,0);
  }
}
(async()=>{stateTests();await imagingTests();console.log("retouch foundation: state + mocked native8/native16 UXP contracts passed (no real models/Photoshop)");})().catch(e=>{console.error(e);process.exitCode=1;});
