// Стан вибору і таймер рамки перевіряємо на простій імітації DOM, не на Photoshop.
const assert = require('assert'), fs = require('fs'), vm = require('vm'), path = require('path');
const src = fs.readFileSync(path.join(__dirname, '../Retouch_Studio/local_engine/main.js'), 'utf8');
function cut(a,b) {const start=src.indexOf(a), end=src.indexOf(b,start); assert(start>=0 && end>start); return src.slice(start,end);}
const snippets = cut('function currentFaceIndex()', 'function bytesToBase64') +
  cut('function updateSubjectInfo()', '$("previewMaskButton").addEventListener') +
  cut('let faceFlashTimer = null;', '// Увімкнений стан');
const test = `
class Element {
 constructor() {this.style={}; this.children=[]; this.events={}; this.classList={remove(){}}; this.value='auto';}
 appendChild(e){this.children.push(e)} addEventListener(n,cb){this.events[n]=cb} setAttribute(){}
}
const els={faceOverlay:new Element(),faceChips:new Element(),subjectInfo:new Element(),subjectGroup:new Element(),subjectSelect:new Element(),stepsPill:new Element()};
const document={createElement:()=>new Element()}; const $=id=>els[id];
let detectedFaces=[{x:.1,y:.2,w:.1,h:.2,subject:'man'}, {x:.5,y:.2,w:.1,h:.2,subject:'man'}], selectedFaces=new Set(), subjectOverrides={}, retouchBusy=false;
const SUBJECT_UK={man:'чоловік',woman:'жінка',child:'дитина'};
let callbacks=[], cancelled=new Set(), diag=()=>{}, toast=()=>{}, layoutPhoto=()=>{}, maskRequested=false, showRetouchMask=()=>{};
let lastPhotoRect={left:0,top:0,width:400,height:400}; function frameSize(){return {w:400,h:400}}
function clearOverlay(el){el.children=[]} function hardClearChildren(el){el.children=[]}
function setTimeout(fn,ms){assert.equal(ms,2000); callbacks.push(fn); return callbacks.length} function clearTimeout(id){cancelled.add(id)}
${snippets}
updateSubjectInfo(); drawFaceOverlay(detectedFaces);
assert.equal(els.subjectGroup.style.display,'none'); assert.equal(els.faceOverlay.children.length,0); assert.equal(els.faceChips.children.length,2);
const faceRects=detectedFaces.map(f=>({x:f.x*400,y:f.y*400,w:f.w*400,h:f.h*400}));
const pos=faceChipPositions(detectedFaces,lastPhotoRect,frameSize(),26);
assert(pos[0].y+26 <= faceRects[0].y && pos[1].y+26 <= faceRects[1].y);
const side=faceChipPositions([{x:.5,y:0,w:.2,h:.2}],lastPhotoRect,frameSize(),26)[0];
assert(side && (side.x+26 <= 200 || side.x >= 280), 'якщо зверху місця немає — значок має бути збоку');
toggleFaceSelect(0); assert.equal(currentFaceIndex(),0); assert.equal(els.faceOverlay.children.length,1); assert.equal(els.subjectSelect.value,'man');
toggleFaceSelect(1); assert.equal(currentFaceIndex(),1); assert.equal(els.faceOverlay.children.length,1); assert(cancelled.has(1));
els.subjectSelect.events.change({target:{value:'child'}}); assert.equal(faceProfile(1),'child');
toggleFaceSelect(0); assert.equal(faceProfile(0),'man'); toggleFaceSelect(1); assert.equal(els.subjectSelect.value,'child');
callbacks[callbacks.length-1](); assert.equal(els.faceOverlay.children.length,0); assert.equal(els.faceOverlay.style.display,'none');
console.log('OK: цифри поза обличчями, вибір, профілі й тимчасова рамка');
`;
vm.runInNewContext(test, {assert, console, Set, Math});
