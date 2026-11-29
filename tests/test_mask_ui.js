// Асинхронна маска: перемикання і запізнілі відповіді без Photoshop.
const assert=require('assert'), fs=require('fs'), vm=require('vm'), path=require('path');
const src=fs.readFileSync(path.join(__dirname,'../Retouch_Studio/local_engine/main.js'),'utf8');
const start=src.indexOf('let maskOverlayEl = null;'), end=src.indexOf('/* ---------- Відновлення рушія',start);
assert(start>=0 && end>start);
const script=`
let index=0, detectedFaces=[{x:.1,y:.1,w:.2,h:.2},{x:.5,y:.1,w:.2,h:.2}];
let localEngineReady=true, engineUrl='http://localhost:8765', images=[], pending=[];
const button={classList:{toggle(){}},setAttribute(){}};
const photo={src:'data:image/jpeg;base64,xxx',parentElement:{appendChild(img){images.push(img)}}};
const els={photoImage:photo,previewMaskButton:button,neckOn:{checked:true}};
const $=id=>els[id]; const currentFaceIndex=()=>index; const layoutPhoto=()=>{}, diag=()=>{}, toast=()=>{};
const errorText=e=>e.message;
const document={createElement:()=>({style:{},remove(){this.removed=true}})};
function fetch(url,options){return new Promise(resolve=>pending.push({resolve,body:JSON.parse(options.body)}));}
${src.slice(start,end)}
(async()=>{
  let p1=showRetouchMask(); assert(maskRequested && pending.length===1);
  hideRetouchMask(); pending[0].resolve({ok:true,json:async()=>({ok:true,png:'old'})}); await p1;
  assert(!maskRequested && images.length===0, 'пізня відповідь не повертає вимкнену маску');
  let p2=showRetouchMask(); pending[1].resolve({ok:true,json:async()=>({ok:true,png:'first'})}); await p2;
  assert(maskRequested && maskOverlayEl && images.length===1);
  index=1; let p3=showRetouchMask(); assert(images[0].removed && maskRequested);
  assert.equal(pending[2].body.faces[0].x,.5);
  pending[2].resolve({ok:true,json:async()=>({ok:true,png:'second'})}); await p3;
  assert(maskRequested && maskOverlayEl && images.length===2);
  hideRetouchMask(); assert(!maskRequested && images[1].removed);
  console.log('OK: маска лишається ввімкненою, оновлюється при виборі й не повертається після вимкнення');
})().catch(e=>{console.error(e);process.exitCode=1});
`;
vm.runInNewContext(script,{assert,console,process,Promise});
