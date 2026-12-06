"use strict";
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = path.resolve(__dirname,'..');
const core = require('../tools/photoshop_comparison/comparison_core.js');
function report() {
  const roi=[20,30,220,230];
  return {tool:'Retouch Photo Test',version:'1.4.1',status:'success',photos_used:true,
    selection_confirmed:true,all_child_exits_confirmed:true,roi,stages:[
      {stage:'preflight',status:'success',child_exit_confirmed:true,photo_size:[500,600],approved_roi:roi},
      {stage:'soften',status:'success',child_exit_confirmed:true,roi,checks:{
        zero_strength_bitwise:true,outside_effect_bitwise_35:true,outside_effect_bitwise_70:true,
        outside_mother_roi_bitwise:true,below_roi_bitwise:true}}]};
}
function header(width,height,depth=8,color=2) {
  const b=Buffer.alloc(33);Buffer.from([137,80,78,71,13,10,26,10]).copy(b);
  b.writeUInt32BE(13,8);b.write('IHDR',12);b.writeUInt32BE(width,16);b.writeUInt32BE(height,20);
  b[24]=depth;b[25]=color;return b;
}
assert.deepStrictEqual(core.parseJSON('\ufeff {"text":"Тест \\u0410 \\n \\" \\\\","v":[-1,2e-3,true,false,null]}'),
  {text:'Тест А \n " \\',v:[-1,0.002,true,false,null]});
for(const text of ['{"x":1,"x":2}','{"__proto__":{}}','{"constructor":0}','[1,]','01','true x','"bad\ntext"','{"a":NaN}','1e999','"\\uQQQQ"','"\\q"','{x:1}','[', '['.repeat(70)+'0'+']'.repeat(70)]) {
  assert.throws(()=>core.parseJSON(text));
}
assert.throws(()=>core.parseJSON(' '.repeat(262145)));
const plan=core.plan(JSON.stringify(report()));
assert.deepStrictEqual(plan.files.map(x=>[x.name,x.width,x.height]),[
  ['FULL_70.png',500,600],['BEFORE.png',200,200],['MOTHER_35.png',200,200],['MOTHER_70.png',200,200]]);
for(const change of [r=>r.status='error',r=>r.all_child_exits_confirmed=false,r=>r.selection_confirmed=false,
  r=>r.stages[1].child_exit_confirmed=false,r=>r.stages[1].checks.outside_effect_bitwise_70=false,
  r=>r.roi=[-1,30,220,230],r=>r.stages[0].approved_roi=[0,0,200,200],r=>r.stages[1].roi=[20,30,221,230],
  r=>r.stages[0].photo_size=[100000,100000],r=>r.version='1.4.1;evil()',r=>r.stages[1].stage='parse']) {
  const r=report();change(r);assert.throws(()=>core.plan(JSON.stringify(r)));
}
assert.deepStrictEqual(core.pngInfo(header(200,300).toString('binary')),{width:200,height:300});
for(const b of [Buffer.alloc(33),header(20,30,16),header(20,30,8,0),header(20,30,8,6),Buffer.alloc(3)]) {
  assert.throws(()=>core.pngInfo(b.toString('binary')));
}
assert.throws(()=>core.checkDimensions({name:'before',width:200,height:300},{width:200,height:301}));

// Mocked Photoshop DOM contracts, NOT a real Photoshop execution.
function execute(options={}) {
  let serial=0;
  const events=[],alerts=[],files=new Map(),folder='/runs/one';
  const app={documents:[],activeDocument:null,displayDialogs:'ASK',refresh(){events.push(['refresh']);}};
  class UnitValue {constructor(value){this.value=value;} as(){return this.value;}}
  class Layer {
    constructor(doc,name,w,h,x=0,y=0){Object.assign(this,{doc,parent:doc,name,w,h,x,y,visible:true,opacity:100,blendMode:'normal',isBackgroundLayer:false});}
    get bounds(){return [this.x,this.y,this.x+this.w,this.y+this.h].map(v=>new UnitValue(v));}
    duplicate(doc){
      assert.strictEqual(app.activeDocument,this.doc,'source document must be active for duplicate');
      events.push(['copy',this.doc.id,doc.id,this.name]);
      const layer=new Layer(doc,this.name,this.w,this.h,11,17);
      layer.content=this.content;doc.layers.unshift(layer);doc.activeLayer=layer;return layer;
    }
    move(group){const arr=this.parent.layers;arr.splice(arr.indexOf(this),1);group.layers.unshift(this);this.parent=group;}
    translate(x,y){this.x+=x.value;this.y+=y.value;events.push(['position',this.x,this.y]);}
    merge(){
      assert(this.doc.comparison,'must never merge a source');
      if(options.failMerge)throw Error('injected merge failure');
      const doc=this.doc,index=doc.layers.indexOf(this);assert.strictEqual(index,0);
      const merged=new Layer(doc,'merged',doc.width,doc.height);merged.content={outside:'FULL_70.png',roi:this.content};
      doc.layers.splice(0,2,merged);doc.activeLayer=merged;events.push(['restore_before']);return merged;
    }
  }
  class Doc {
    constructor(name,w,h,comparison=false){
      Object.assign(this,{id:++serial,name,width:w,height:h,mode:'RGB',bitsPerChannel:8,colorProfileName:'sRGB',saved:true,comparison});
      this.layers=[new Layer(this,name,w,h)];this.layers[0].content=name;this.activeLayer=this.layers[0];this.layerComps=[];
      this.layerSets={add:()=>{const group={parent:this,layers:[],visible:true,name:'group'};this.layers.unshift(group);return group;}};
      this.layerComps.add=(name)=>{
        const group=this.layers.find(l=>Array.isArray(l.layers));
        this.layerComps.push({name,visible:group.visible,layers:group.layers.map(l=>({name:l.name,visible:l.visible,opacity:l.opacity}))});
      };
    }
    duplicate(name){assert.strictEqual(app.activeDocument,this);const d=new Doc(name,this.width,this.height,true);app.documents.push(d);app.activeDocument=d;events.push(['new_comparison']);return d;}
    flatten(){assert(this.comparison,'never flatten input');events.push(['flatten_new_copy']);}
    close(){events.push(['close',this.id]);app.documents.splice(app.documents.indexOf(this),1);if(app.activeDocument===this)app.activeDocument=app.documents[0]||null;}
    save(){throw Error('must not save');} saveAs(){throw Error('must not saveAs');}
  }
  const original=new Doc('user-original.psd',100,120);app.documents.push(original);app.activeDocument=original;
  const r=report();if(options.badReport)r.status='error';
  files.set(folder+'/RESULT.txt',Buffer.from(JSON.stringify(r)));
  for(const f of plan.files)files.set(folder+'/'+f.name,header(f.width,f.height));
  if(options.missing)files.delete(folder+'/MOTHER_70.png');
  if(options.badHeader)files.set(folder+'/BEFORE.png',header(201,200));
  if(options.preopenFull){const d=new Doc('FULL_70.png',500,600);d.path=folder+'/FULL_70.png';d.saved=!options.unsavedFull;app.documents.push(d);}
  function File(name){this.fsName=name;this.name=name.split('/').pop();this.parent={fsName:folder};this.encoding='';}
  Object.defineProperties(File.prototype,{exists:{get(){return files.has(this.fsName);}},length:{get(){return files.get(this.fsName)?.length||0;}}});
  File.prototype.open=function(){return this.exists;};File.prototype.close=function(){};
  File.prototype.read=function(count){const b=files.get(this.fsName);return (count?b.subarray(0,count):b).toString(this.encoding==='BINARY'?'binary':'utf8');};
  File.openDialog=()=>options.cancel?null:new File(folder+'/RESULT.txt');
  app.open=(file)=>{
    events.push(['open',file.name]);
    if(options.failOpen && file.name==='MOTHER_35.png')throw Error('injected open failure');
    let d=app.documents.find(doc=>doc.path===file.fsName);
    if(!d){const f=plan.files.find(f=>f.name===file.name);d=new Doc(file.name,f.width,f.height);d.path=file.fsName;app.documents.push(d);}
    if(options.badProfile && file.name==='MOTHER_70.png')d.colorProfileName='Adobe RGB';
    app.activeDocument=d;return d;
  };
  const context={app,File,UnitValue,alert:text=>alerts.push(text),RetouchPhotoComparisonCore:core,
    DocumentMode:{RGB:'RGB'},BitsPerChannelType:{EIGHT:8},ElementPlacement:{PLACEATBEGINNING:'begin',INSIDE:'inside'},
    BlendMode:{NORMAL:'normal'},DialogModes:{NO:'NO'},SaveOptions:{DONOTSAVECHANGES:'no_save'}};
  const source=fs.readFileSync(path.join(root,'tools/photoshop_comparison/OPEN_IN_PHOTOSHOP.jsx'),'utf8').replace(/^\ufeff/,'').replace(/^#.*$/gm,'');
  vm.runInNewContext(source,context,{timeout:1000});
  assert.strictEqual(app.displayDialogs,'ASK');
  assert.strictEqual(original.layers.length,1);assert.strictEqual(original.layers[0].name,'user-original.psd');
  return {app,events,alerts,original};
}
for(const preopenFull of [false,true]) {
  const {app,events,alerts}=execute({preopenFull});
  const doc=app.documents.find(d=>d.comparison);assert(doc);
  assert.strictEqual(app.activeDocument,doc);assert.strictEqual(doc.layerComps.length,3);
  const group=doc.layers.find(l=>Array.isArray(l.layers)),base=doc.layers.find(l=>!Array.isArray(l.layers));
  assert.strictEqual(base.name,'ДО - оригінал');assert.strictEqual(base.allLocked,true);
  assert.deepStrictEqual(base.content,{outside:'FULL_70.png',roi:'BEFORE.png'});
  assert.strictEqual(group.layers.length,2);assert(group.visible);
  assert(group.layers[0].visible);assert(!group.layers[1].visible);
  for(const layer of group.layers){assert.strictEqual(layer.opacity,100);assert.strictEqual(layer.x,20);assert.strictEqual(layer.y,30);}
  assert.strictEqual(doc.layerComps[0].visible,false);assert.strictEqual(doc.layerComps[1].visible,true);
  assert(doc.layerComps[1].layers.some(l=>l.name.includes('35%')&&l.visible));
  assert(doc.layerComps[2].layers.some(l=>l.name.includes('70%')&&l.visible));
  assert.strictEqual(app.documents.length,preopenFull?3:2);
  assert.strictEqual(events.filter(e=>e[0]==='restore_before').length,1);
  assert(alerts[0].includes('Готово'));
}
for(const opts of [{cancel:true},{badReport:true},{missing:true},{badHeader:true},{failOpen:true},{failMerge:true},{badProfile:true},{preopenFull:true,unsavedFull:true}]) {
  const {app,events,alerts,original}=execute(opts);
  assert(!app.documents.some(d=>d.comparison));assert.strictEqual(app.activeDocument,original);
  assert.strictEqual(app.documents.length,opts.preopenFull?2:1);
  if(opts.cancel||opts.badReport||opts.missing||opts.badHeader)assert(!events.some(e=>e[0]==='open'));
  if(!opts.cancel)assert(alerts[0].includes('не створено'));
}
console.log('Photoshop comparison: ES3 JSON/PNG validation + mocked new-document/layer/ROI/cleanup contracts passed (no real Photoshop)');
