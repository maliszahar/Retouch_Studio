// Перевірка вибору й потоку шарів без Photoshop; реальний UXP тестується окремо.
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const src = fs.readFileSync(path.join(__dirname, '../Retouch_Studio/local_engine/main.js'), 'utf8');
const cut = (a, b) => src.slice(src.indexOf(a), src.indexOf(b, src.indexOf(a)));
const functions = cut('function currentFaceIndex()', 'function renderFaceChips()') +
  cut('async function retouchSkinTest()', '/* ---------- До / Після:');
const script = `
let detectedFaces = [{x:.05,y:.15,w:.15,h:.2,subject:'man'}, {x:.65,y:.15,w:.15,h:.2,subject:'woman'}];
let selectedFaces = new Set([0]), detectedDocId = 1, subjectOverrides = {0:'man',1:'child'};
let retouchBusy = false, processedFaceKeys = new Set(), localEngineReady = true;
let effectLayersDocId = null, effectLayersFaceKey = null, effectLayerIdMap = {}, effectLayerAmount = {};
let lastRetouchLayers = [], compareHidden = false, lastSkinRef = null, personToken = null;
const SUBJECT_UK = {man:'чоловік',woman:'жінка',child:'дитина'};
const EFFECT_DEFS = [{id:'smoothing',out:'smoothingOut',name:'Retouch · Згладжування'}];
const BUILD_VERSION = 'test';
let posts = [], deleted = [], messages = [], nextLayer = 0;
const doc = {id:1, mode:'RGB', componentDepth:8};
const elements = {neckOn:{checked:true},faceOn:{checked:true},subjectSelect:{value:'auto'},applyButton:{textContent:'Ретуш',disabled:false},canvasMessage:{},resolutionInfo:{}};
function $(id) {return elements[id] || null;}
function getDocument(){return doc;} function diag(){} function toast(t){messages.push(t);} function updateSubjectInfo(){}
function openLogDrawer(){} function probeEngine(){} function updateStepsPill(){} function renderFaceChips(){}
function errorText(e){return e.message;} function readRetouchParams(){return {smoothing:35};}
function sliderVal(){return 35;} function ensureModal(fn){return fn();} function withTimeout(p){return p;}
function bytesToBase64(){return 'test';} function gatherPaintedZones(){return [];}
async function createPixelLayer(){return {id:++nextLayer};} async function deleteLayer(d,id){deleted.push(id);}
async function postRetouch(payload){posts.push(JSON.parse(payload)); return {layers:[{id:'smoothing',bytes:new Uint8Array(4),width:1,height:1}],subject:'woman'};}
async function refreshAllOpacities(){} async function refreshRetouchPreview(){}
const imaging = {getPixels: async()=>({imageData:{width:400,height:400,getData:async()=>new Uint8Array(400*400*3),dispose(){}}}),
  createImageDataFromBuffer: async()=>({dispose(){}}), putPixels:async()=>{}};
${functions}
(async()=>{
  assert.equal(faceProfileLabel(0),'чоловік'); assert.equal(faceProfileLabel(1),'дитина');
  await retouchSkinTest(); assert.equal(posts.length,1); assert.equal(posts[0].subject,'man'); assert.deepEqual(lastRetouchLayers,[1]);
  await retouchSkinTest(); assert.equal(posts.length,1); // повторне накладання заблоковано
  selectedFaces = new Set([1]); await retouchSkinTest();
  assert.equal(posts.length,2); assert.equal(posts[1].subject,'child'); assert.deepEqual(lastRetouchLayers,[1,2]); assert.deepEqual(deleted,[]);
  assert.equal(effectLayersFaceKey,selectedFaceKey(1,1));
  selectedFaces = new Set([0]); detectedFaces[1] = {x:.2,y:.15,w:.15,h:.2}; processedFaceKeys.clear();
  await retouchSkinTest(); assert.equal(posts.length,2); assert(messages.some(x=>x.includes('надто близько')));
  selectedFaces = new Set(); await retouchSkinTest(); assert.equal(posts.length,2);
  console.log('OK: профілі окремо, одна людина, попередні шари, захист від повтору і близьких облич');
})().catch(e=>{console.error(e); process.exitCode=1;});
`;
vm.runInNewContext(script, {assert, console, process, setInterval, clearInterval, Uint8Array, Set, Math, Date});
