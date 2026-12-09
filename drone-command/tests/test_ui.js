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
    showModal:noop, close(){this.closed=true}
  };
}
let counter=0;
const storage={data:{},getItem(k){return this.data[k]||null},setItem(k,v){this.data[k]=v}};
const context={localStorage:storage,document:{getElementById:el,createElement:()=>el('generated'+(++counter)),querySelector:()=>el('production'),querySelectorAll:()=>[]}, Image:function(){this.complete=true;this.naturalWidth=256;this.naturalHeight=140},window:{addEventListener:noop,matchMedia:()=>({matches:false})},requestAnimationFrame:noop,console};
const source=fs.readFileSync(path.join(__dirname,'../game.js'),'utf8');
vm.createContext(context);
vm.runInContext(source+'\nanimationTime=1; draw();',context);
assert.equal(el('droneCatalog').children.length,30);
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
let modal=el('hangarDialog');
modal.handlers.click({currentTarget:modal,target:modal,clientX:200,clientY:200});
assert(!modal.closed, 'inside click must not close the hangar');
modal.handlers.click({currentTarget:modal,target:modal,clientX:50,clientY:200});
assert(modal.closed, 'outside click closes the hangar');
console.log('UI catalog, animated drawing and hangar dismiss: OK');
