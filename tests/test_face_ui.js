// Перевірка вибору без Photoshop; автоматичні здогади про людину не використовуємо.
const assert=require('assert'), fs=require('fs'), vm=require('vm'), path=require('path');
const src=fs.readFileSync(path.join(__dirname,'../Retouch_Studio/local_engine/main.js'),'utf8');
function cut(a,b){const start=src.indexOf(a),end=src.indexOf(b,start);assert(start>=0&&end>start);return src.slice(start,end)}
const snippets=cut('function currentFaceIndex()', 'function bytesToBase64') + cut('function updateSubjectInfo()', '$("previewMaskButton").addEventListener');
const test=`
class Element {constructor(){this.style={};this.children=[];this.events={};this.value='unknown';} appendChild(e){this.children.push(e)} addEventListener(n,cb){this.events[n]=cb} setAttribute(){}}
const els={faceChips:new Element(),subjectInfo:new Element(),subjectGroup:new Element(),subjectSelect:new Element(),stepsPill:new Element()};
const document={createElement:()=>new Element()}; const $=id=>els[id];
let peoplePanel=null; let detectedFaces=[{x:.1,y:.2,w:.1,h:.2,subject:'man'}, {x:.5,y:.2,w:.1,h:.2,subject:'man'}], selectedFaces=new Set(), subjectOverrides={}, retouchBusy=false;
const SUBJECT_UK={man:'чоловік',woman:'жінка',child:'дитина'};
let diag=()=>{},toast=()=>{},layoutPhoto=()=>{},lastPhotoRect={left:0,top:0,width:400,height:400};
function frameSize(){return {w:400,h:400}} function hardClearChildren(el){el.children=[]}
${snippets}
updateSubjectInfo(); showFaceMarkers(); assert.equal(els.subjectGroup.style.display,'none'); assert.equal(els.faceChips.children.length,2);
const pos=faceChipPositions(detectedFaces,lastPhotoRect,frameSize(),26); assert(pos[0].y+26 <= 80 && pos[1].y+26 <= 80);
const side=faceChipPositions([{x:.5,y:0,w:.2,h:.2}],lastPhotoRect,frameSize(),26)[0]; assert(side && (side.x+26<=200 || side.x>=280));
toggleFaceSelect(0); assert.equal(currentFaceIndex(),0); assert.equal(els.subjectSelect.value,'unknown');
els.subjectSelect.events.change({target:{value:'woman'}}); toggleFaceSelect(1); assert.equal(els.subjectSelect.value,'unknown');
els.subjectSelect.events.change({target:{value:'child'}}); toggleFaceSelect(0); assert.equal(els.subjectSelect.value,'woman');
toggleFaceSelect(1); assert.equal(els.subjectSelect.value,'child');
console.log('OK: цифри поза обличчями та незалежні ручні профілі без автоматичних здогадів');`;
vm.runInNewContext(test,{assert,console,Set,Math});
