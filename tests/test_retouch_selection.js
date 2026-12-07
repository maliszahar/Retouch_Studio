// Retouch now delegates ONLY to the mask/session-bound native controller.
const assert=require('assert'),fs=require('fs'),vm=require('vm'),path=require('path');
const src=fs.readFileSync(path.join(__dirname,'../Retouch_Studio/local_engine/main.js'),'utf8');
const a=src.indexOf('async function retouchSkinTest()'),b=src.indexOf('/* ---------- До / Після:',a);
assert(a>=0 && b>a);
(async()=>{
 let calls=0;
 const context={peoplePanel:{retouchSelected:async()=>{calls++;}}};
 await vm.runInNewContext(`${src.slice(a,b)}\nretouchSkinTest()`,context);
 assert.equal(calls,1);
 context.peoplePanel=null;await vm.runInNewContext(`${src.slice(a,b)}\nretouchSkinTest()`,context);assert.equal(calls,1);
 assert(!src.includes('faceOverlay') && !src.includes('flashFaceOutline'));
 assert(src.includes('nativeRetouch.apply({...options'));
 console.log('OK: retouch delegates to guarded native person+skin controller; no face-outline/rectangle-only legacy path');
})().catch(e=>{console.error(e);process.exit(1);});
