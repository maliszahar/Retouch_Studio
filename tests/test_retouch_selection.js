// До появи справжньої маски людини панель не має запускати ретуш.
const assert=require('assert'),fs=require('fs'),vm=require('vm'),path=require('path');
const src=fs.readFileSync(path.join(__dirname,'../Retouch_Studio/local_engine/main.js'),'utf8');
const a=src.indexOf('async function retouchSkinTest()'),b=src.indexOf('/* ---------- До / Після:',a);
assert(a>=0 && b>a);
let messages=[];
vm.runInNewContext(`${src.slice(a,b)}\nretouchSkinTest()`,{diag:()=>{},toast:t=>messages.push(t)});
assert(messages.some(t=>t.includes('тимчасово недоступна')));
assert(!src.includes('faceOverlay') && !src.includes('flashFaceOutline'));
console.log('OK: ретуш призупинена, обводки облич не малюються');
