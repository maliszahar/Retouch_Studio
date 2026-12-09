const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const noop = () => {};
const drawing = new Proxy({}, {get:(target, key)=>target[key] ?? noop, set:(target,key,value)=>(target[key]=value,true)});
const elements = {};
function el(id) {
  return elements[id] ||= {
    value: id === 'catalogFilter' ? 'all' : '1', children: [], handlers: {},
    textContent: '', innerHTML: '', style: {}, classList: {add:noop,remove:noop,toggle:noop},
    getContext:()=>drawing, addEventListener(type, fn){this.handlers[type]=fn},
    getBoundingClientRect:()=>({left:100,right:500,top:100,bottom:500,width:400,height:400}),
    querySelector:()=>el(id+'child'), appendChild(x){this.children.push(x)}, replaceChildren(){this.children=[]},
    showModal:noop, setAttribute:noop, close(){this.closed=true}
  };
}
let counter=0;
const storage={data:{},getItem(k){return this.data[k]||null},setItem(k,v){this.data[k]=v}};
const context={localStorage:storage,document:{addEventListener:noop,getElementById:el,createElement:()=>el('generated'+(++counter)),querySelector:(query)=>el(query===' .never'?'unused':query),querySelectorAll:()=>[]}, Image:function(){this.complete=true;this.naturalWidth=256;this.naturalHeight=140},window:{addEventListener:noop,matchMedia:()=>({matches:false})},requestAnimationFrame:noop,console};
const source=fs.readFileSync(path.join(__dirname,'../game.js'),'utf8');
vm.createContext(context);
vm.runInContext(source+'\nanimationTime=1; draw();',context);
assert.equal(el('droneCatalog').children.length,30);
assert(el('lanMount').children.includes(el('.lan-bar')),'LAN controls moved to menu');
assert(el('hudResources').children.includes(el('.resources')),'resources moved into battlefield');
assert(el('.canvas-wrap').children.includes(el('.quickbar')),'controls moved into battlefield');
el('lanGame').onclick();assert.equal(el('menuLanPanel').hidden,false);assert.equal(el('menuButtons').hidden,true);
el('lanBack').onclick();assert.equal(el('menuLanPanel').hidden,true);assert.equal(el('menuButtons').hidden,false);
assert.equal(vm.runInContext('playMode',context), 'menu');
el('newGame').onclick();
assert(storage.data['drone-command-save-v1'],'new game saves to browser storage');
vm.runInContext('credits=321; saveSolo();',context);
el('continueGame').onclick();
assert.equal(vm.runInContext('credits',context),321,'continue restores saved credits');
vm.runInContext('changeZoom(2);',context);
assert.equal(el('zoomLevel').textContent,'200%');
const mapped=vm.runInContext('pos({clientX:300,clientY:300})',context);
assert(Number.isFinite(mapped.x) && Number.isFinite(mapped.y));
vm.runInContext(`points=[{x:10,y:10,owner:null}];units=[{team:'ally',x:10,y:10,hp:10}];credits=100;updatePoints(59);`,context);
assert.equal(vm.runInContext('points[0].owner',context),null);
vm.runInContext('updatePoints(1);updatePoints(10);',context);
assert.equal(vm.runInContext('points[0].owner',context),'ally');
assert.equal(vm.runInContext('credits',context),125,'point pays every 10 seconds');
vm.runInContext(`units=[{team:'enemy',x:10,y:10,hp:10}];updatePoints(59);`,context);
assert.equal(vm.runInContext('points[0].owner',context),'ally','old owner retained during capture');
vm.runInContext('updatePoints(1);',context);
assert.equal(vm.runInContext('points[0].owner',context),'enemy');
const arcs=[];drawing.arc=(...args)=>arcs.push(args);
vm.runInContext(`points=[{x:10,y:10,owner:null,capture_team:'ally',capture_time:30,capture_paused:false}];draw();`,context);
const half=arcs.find(a=>a[2]===39 && Math.abs((a[4]-a[3])-Math.PI)<0.0001);
assert(half,'half capture draws a half-circle');
arcs.length=0;
vm.runInContext(`points=[{x:10,y:10,owner:'ally',capture_team:null,capture_time:0}];draw();`,context);
assert(arcs.some(a=>a[2]===39 && Math.abs((a[4]-a[3])-2*Math.PI)<0.0001),'owned point draws a full circle');
let modal=el('hangarDialog');
modal.handlers.click({currentTarget:modal,target:modal,clientX:200,clientY:200});
assert(!modal.closed, 'inside click must not close the hangar');
modal.handlers.click({currentTarget:modal,target:modal,clientX:50,clientY:200});
assert(modal.closed, 'outside click closes the hangar');
console.log('UI catalog, animated drawing and hangar dismiss: OK');
