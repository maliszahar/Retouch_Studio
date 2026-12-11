const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const noop = () => {};
const drawing = new Proxy({}, {get:(target, key)=>target[key] ?? noop, set:(target,key,value)=>(target[key]=value,true)});
drawing.createRadialGradient=()=>({addColorStop:noop});
const elements = {};
function el(id) {
  return elements[id] ||= {
    value: id === 'catalogFilter' ? 'all' : '1', children: [], handlers: {}, hidden:id==='hangarDialog',
    textContent: '', innerHTML: '', style: {}, classList: {add:noop,remove:noop,toggle:noop},
    getContext:()=>drawing, contains(target){return target===this || this.children.includes(target)}, addEventListener(type, fn){this.handlers[type]=fn},
    getBoundingClientRect:()=>({left:100,right:500,top:100,bottom:500,width:400,height:400}),
    querySelector:()=>el(id+'child'), appendChild(x){this.children.push(x)}, replaceChildren(){this.children=[]},
    showModal:noop, setAttribute(k,v){this[k]=v}, getAttribute(k){return this[k]}, click(){if(this.onclick)this.onclick()}, setPointerCapture:noop, close(){this.closed=true}
  };
}
let counter=0;
const storage={data:{},getItem(k){return this.data[k]||null},setItem(k,v){this.data[k]=v}};
const documentHandlers={};
const context={localStorage:storage,document:{addEventListener(type,fn){(documentHandlers[type]??=[]).push(fn)},getElementById:el,createElement:()=>el('generated'+(++counter)),querySelector:(query)=>el(query===' .never'?'unused':query),querySelectorAll:()=>[]}, Image:function(){this.complete=true;this.naturalWidth=256;this.naturalHeight=140},window:{addEventListener:noop,matchMedia:()=>({matches:false})},requestAnimationFrame:noop,console};
const source=fs.readFileSync(path.join(__dirname,'../game.js'),'utf8');
vm.createContext(context);
vm.runInContext(source+'\nanimationTime=1; draw();',context);
assert.equal(el('droneCatalog').children.length,30);
assert.equal(vm.runInContext('activeMap',context),'donetsk');
vm.runInContext("activeMap='valley';setWorld()",context);
let wide=vm.runInContext('canvasFit(1200,500,2)',context);
assert(Math.abs(wide.width/wide.height-1100/650)<1e-10,'wide viewport preserves aspect ratio');
assert.equal(wide.height,500);assert.equal(wide.pixelsHigh,1000);
let narrow=vm.runInContext('canvasFit(400,800,3)',context);
assert.equal(narrow.width,400);assert(Math.abs(narrow.width/narrow.height-1100/650)<1e-10);
assert.equal(narrow.pixelsWide,1000,'device pixel ratio is capped at 2.5');
assert.equal(vm.runInContext('canvasFit(0,0,1)',context),null,'hidden or zero-size viewport ignored');
const gameCanvas=el('game');
gameCanvas.parentElement={getBoundingClientRect:()=>({width:500,height:200})};context.window.devicePixelRatio=2;
vm.runInContext('fitCanvas()',context);
assert(Math.abs(parseFloat(gameCanvas.style.width)/parseFloat(gameCanvas.style.height)-1100/650)<1e-10,'canvas display does not stretch');
assert.equal(gameCanvas.height,400,'high-DPI backing buffer follows displayed dimensions');
let renderTransform=null;drawing.setTransform=(...args)=>{renderTransform=args};
vm.runInContext('draw()',context);
assert.deepEqual(renderTransform,[gameCanvas.width/1100,0,0,gameCanvas.height/650,0,0],'drawing uses high-DPI coordinates');


// Same world-unit scale on ordinary and regional maps, with bounded camera panning.
vm.runInContext("activeMap='valley';setWorld();globalThis.valleyView=W/zoom;activeMap='donetsk';setWorld();globalThis.regionView=W/zoom",context);
assert.equal(context.valleyView,context.regionView);assert(context.regionView<1100);
vm.runInContext("playMode='solo';camX=0;camY=0;cameraHeld.add('ArrowRight');cameraKeys(.2);cameraHeld.clear()",context);assert(vm.runInContext('camX',context)>0);
vm.runInContext("panCamera(1e6,1e6)",context);assert(vm.runInContext('camX<=W-W/zoom && camY<=H-H/zoom',context));
// Legacy interaction tests use fixed 1100×650 event coordinates.
vm.runInContext("activeMap='valley';const realSetWorld=setWorld;setWorld=function(){realSetWorld();zoom=1;camX=0;camY=0}",context);
assert(el('lanMount').children.includes(el('.lan-bar')),'LAN controls moved to menu');
assert(el('hudResources').children.includes(el('.resources')),'resources moved into battlefield');
assert(!el('.canvas-wrap').children.includes(el('.quickbar')),'commands do not cover battlefield');
el('lanGame').onclick();assert.equal(el('menuLanPanel').hidden,false);assert.equal(el('menuButtons').hidden,true);
el('lanBack').onclick();assert.equal(el('menuLanPanel').hidden,true);assert.equal(el('menuButtons').hidden,false);
assert.equal(vm.runInContext('playMode',context), 'menu');
el('newGame').onclick();
assert(storage.data['drone-command-save-v1'],'new game saves to browser storage');
vm.runInContext('credits=321; saveSolo();',context);
el('continueGame').onclick();vm.runInContext('zoom=1;camX=0;camY=0',context);
assert.equal(vm.runInContext('credits',context),321,'continue restores saved credits');
el('soloMap').value='donetsk';el('soloMap').onchange();el('newGame').onclick();
assert.equal(vm.runInContext('activeMap',context),'donetsk');
assert.equal(vm.runInContext('bases[0].x',context),900,'new game uses Donetsk');
vm.runInContext('saveSolo()',context);el('continueGame').onclick();vm.runInContext('zoom=1;camX=0;camY=0',context);
assert.equal(vm.runInContext('activeMap',context),'donetsk');
vm.runInContext("activeMap='valley';init();zoom=1;camX=0;camY=0",context);
el('graphicsQuality').value='low';el('graphicsQuality').onchange();
assert.equal(vm.runInContext('canvasFit(400,800,3).pixelsWide',context),400,'low-quality pixel cap');
vm.runInContext('animationTime=2;draw()',context);el('graphicsQuality').value='high';el('graphicsQuality').onchange();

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
vm.runInContext(`units=[makeUnit('ally','recon',100,100,2),makeUnit('ally','recon',200,100,2),makeUnit('ally','recon',300,100,3),makeUnit('enemy','recon',400,100,2)];selectSame(units[0]);`,context);
assert.equal(vm.runInContext('selected.length',context),2,'same type and variant selected');
vm.runInContext('zoom=1;camX=0;camY=0;selected=[];',context);
const canvas=el('game'),event={clientX:100+100/1100*400,clientY:100+100/650*400,button:0,pointerType:'mouse',pointerId:1,preventDefault:noop};
canvas.handlers.pointerdown(event);canvas.handlers.pointerup(event);
assert.equal(vm.runInContext('selected.length',context),1,'single click selects one');
assert.equal(el('hangarDialog').hidden,false);assert.equal(el('droneDetail').hidden,false);assert.equal(el('droneDetailImage').getAttribute('src'),'concepts/recon-02.jpg');assert(el('droneDetailStats').textContent.includes('Міцність'));assert.equal(vm.runInContext('panelView',context),'drone');assert.equal(vm.runInContext('[zoom,camX,camY].join()',context),'1,0,0','drone panel leaves camera unchanged');
canvas.handlers.dblclick(event);
assert.equal(vm.runInContext('selected.length',context),2,'double click selects matching models');

vm.runInContext(`setGuard({x:250,y:250});`,context);
assert.equal(vm.runInContext('units[0].guard.x',context),250);
assert.equal(vm.runInContext('units[1].guard.y',context),250);
assert.equal(vm.runInContext('units[2].guard',context),null);
vm.runInContext(`battleRule='ffa';baseCount=2;init();botStates.enemy.credits=5;elapsed=10;botStates.enemy.nextSpawn=0;botStates.enemy.nextPlan=100;aiStep();`,context);
assert.equal(vm.runInContext("units.filter(u=>u.team==='enemy').length",context),2,'AI cannot build without credits');
vm.runInContext(`hangars.push({team:'enemy',x:800,y:300,hp:400,max:400});botStates.enemy.credits=200;botStates.enemy.nextSpawn=0;aiStep();`,context);
assert.equal(vm.runInContext("units.filter(u=>u.team==='enemy').length",context),3);
assert(vm.runInContext('botStates.enemy.credits>=0&&botStates.enemy.credits<200',context),'AI pays for the drone');
// Building panels overlay the field: opening them never changes camera scale or position.
vm.runInContext(`net=null;battleSlots=null;activeMap='valley';baseCount=2;init();playMode='solo';zoom=1.5;camX=0;camY=200;hangars=[{team:'ally',x:300,y:300,hp:400,max:400,construction_id:'panel-h'}]`,context);
const panel=el('hangarDialog');let cameraBefore=vm.runInContext('[zoom,camX,camY].join() ',context);
const clickWorld=(x,y)=>({clientX:100+(x-vm.runInContext('camX',context))*vm.runInContext('zoom',context)/1100*400,clientY:100+(y-vm.runInContext('camY',context))*vm.runInContext('zoom',context)/650*400,button:0,pointerType:'mouse',pointerId:4,preventDefault:noop});
canvas.handlers.pointerdown(clickWorld(300,300));assert.equal(panel.hidden,false);assert.equal(el('hangarContent').hidden,false);assert.equal(el('baseControls').hidden,true);assert.equal(vm.runInContext('productionHangarId',context),'panel-h');assert.equal(vm.runInContext('[zoom,camX,camY].join()',context),cameraBefore);
documentHandlers.pointerdown[0]({target:panel});assert.equal(panel.hidden,false,'click inside leaves panel open');documentHandlers.pointerdown[0]({target:canvas});assert.equal(panel.hidden,true,'click outside closes panel');
canvas.handlers.pointerdown(clickWorld(150,490));assert.equal(panel.hidden,false);assert.equal(el('baseControls').hidden,false);assert.equal(el('hangarContent').hidden,true);assert.equal(vm.runInContext('[zoom,camX,camY].join()',context),cameraBefore);documentHandlers.pointerdown[0]({target:canvas});assert.equal(panel.hidden,true);
vm.runInContext(`net={team:'enemy',mode:'ffa'};bases=[{team:'enemy',x:350,y:300,hp:1000,max:1000}];hangars=[{team:'enemy',x:500,y:300,hp:400,max:400,construction_id:'lan-panel'}]`,context);
canvas.handlers.pointerdown(clickWorld(500,300));assert.equal(panel.hidden,false);assert.equal(vm.runInContext('productionHangarId',context),'lan-panel');assert.equal(vm.runInContext('[zoom,camX,camY].join()',context),cameraBefore);documentHandlers.pointerdown[0]({target:canvas});
canvas.handlers.pointerdown(clickWorld(350,300));assert.equal(panel.hidden,false);assert.equal(el('baseControls').hidden,false);documentHandlers.pointerdown[0]({target:canvas});vm.runInContext('net=null;zoom=1;camX=0;camY=0',context);
console.log('UI catalog, animated drawing and hangar dismiss: OK');
// Battle planner and country alliances.
el('battleGame').onclick();assert.equal(el('battlePanel').hidden,false);
assert.equal(el('previewSlots').children.length,8);
el('battleMap').value='donetsk';el('battleMap').onchange();assert.equal(el('previewSlots').children.length,8);
el('previewSlots').children[2].onclick();el('slotRole').value='poland';el('slotRole').onchange();
el('previewSlots').children[7].onclick();el('slotRole').value='russia';el('slotRole').onchange();

el('battleStart').onclick();
assert.equal(vm.runInContext('bases.length',context),4);
assert(vm.runInContext("alliedTeams('ally','third')&&!alliedTeams('ally','enemy')&&alliedTeams('enemy','eighth')",context));
assert.equal(vm.runInContext('Object.keys(botStates).length',context),3);
assert.equal(vm.runInContext('activeMap',context),'donetsk');
vm.runInContext(`units=[makeUnit('ally','scout',300,300),makeUnit('third','scout',310,300)];Object.values(botStates).forEach(b=>{b.nextPlan=1000;b.nextSpawn=1000});update(.05);`,context);
assert.equal(vm.runInContext('units[1].hp',context),100,'allies do not attack each other');
vm.runInContext(`init();bases.find(b=>b.team==='enemy').hp=0;units=units.filter(u=>u.team!=='enemy');update(.01)`,context);assert.equal(vm.runInContext('gameOver',context),false);
vm.runInContext(`bases.find(b=>b.team==='eighth').hp=0;units=units.filter(u=>u.team!=='eighth');update(.01)`,context);assert.equal(vm.runInContext('gameOver',context),true);
el('battleGame').onclick();el('battleMap').value='donetsk';el('battleMap').onchange();el('previewSlots').children[7].onclick();el('slotRole').value='poland';el('slotRole').onchange();el('battleStart').onclick();
vm.runInContext('credits=450;saveSolo()',context);el('continueGame').onclick();vm.runInContext('zoom=1;camX=0;camY=0',context);
assert.equal(vm.runInContext('bases.length',context),3);assert.equal(vm.runInContext('battleSlots[7]',context),'poland');assert.equal(vm.runInContext('credits',context),450);
el('battleGame').onclick();el('previewSlots').children[1].onclick();el('slotRole').value='empty';el('slotRole').onchange();el('battleStart').onclick();assert(el('battleNotice').textContent.includes('противника'));
el('battleMap').value='donetsk';el('battleMap').onchange();for(let i=2;i<8;i++){el('previewSlots').children[i].onclick();el('slotRole').value=i%2?'russia':'poland';el('slotRole').onchange()}el('battleStart').onclick();assert.equal(vm.runInContext('bases.length',context),8);vm.runInContext('update(.1);draw();credits=777;saveSolo();credits=0;bases=[]',context);el('continueGame').onclick();vm.runInContext('zoom=1;camX=0;camY=0',context);assert.equal(vm.runInContext('bases.length',context),8);assert.equal(vm.runInContext('credits',context),777);
console.log('Battle planner, alliances, victory and save: OK');
// Large worlds, regional briefing, movable player and reusable schemes.
el('battleGame').onclick();el('battleMap').value='donetsk';el('battleMap').onchange();
el('previewSlots').children[6].onclick();el('slotRole').value='ukraine';el('slotRole').onchange();
el('previewSlots').children[0].onclick();el('slotRole').value='usa';el('slotRole').onchange();
el('previewSlots').children[3].onclick();el('slotRole').value='belarus';el('slotRole').onchange();
el('battleDifficulty').value='hard';el('saveScheme').onclick();el('battleMap').value='valley';el('battleMap').onchange();el('loadScheme').onclick();
assert.equal(el('battleMap').value,'donetsk');assert.equal(el('battleDifficulty').value,'hard');
assert.equal(vm.runInContext('setupSlots[6]',context),'ukraine');el('battleStart').onclick();
assert.equal(vm.runInContext('W',context),2200);assert.equal(vm.runInContext('H',context),1300);
vm.runInContext('selected=[units[0]];setGuard({x:1800,y:1000})',context);assert.equal(vm.runInContext('selected[0].guard.x',context),1800);assert.equal(vm.runInContext('selected[0].guard.y',context),1000);
assert.equal(vm.runInContext('playerSlot',context),6);assert.equal(vm.runInContext("bases[0].team",context),'ally');
assert.equal(vm.runInContext('bases[0].x',context),1100);assert(vm.runInContext("alliedTeams('ally',teamAtSlot(0)) && !alliedTeams('ally',teamAtSlot(3))",context));
assert.equal(el('briefing').hidden,false);assert(el('briefingName').textContent.includes('Донецька'));el('skipBriefing').onclick();assert.equal(vm.runInContext('briefingActive',context),false);
vm.runInContext('credits=543;saveSolo();bases=[];credits=0',context);el('continueGame').onclick();vm.runInContext('zoom=1;camX=0;camY=0',context);assert.equal(vm.runInContext('credits',context),543);vm.runInContext('selected=[units[0]];setGuard({x:1800,y:1000})',context);assert.equal(vm.runInContext('selected[0].guard.x',context),1800);assert.equal(vm.runInContext('selected[0].guard.y',context),1000);
assert.equal(vm.runInContext('playerSlot',context),6);assert.equal(vm.runInContext('battleDifficulty',context),'hard');
vm.runInContext("elapsed=5;lastIncome=0;for(const team of Object.keys(botStates))hangars.push({team,x:1000,y:500,hp:400,max:400});const before=botStates[teamAtSlot(3)].credits;update(0);globalThis.income=botStates[teamAtSlot(3)].credits-before",context);assert.equal(context.income,40);
el('newGame').onclick();assert.equal(vm.runInContext('W',context),2200);
console.log('Region, large field, player position, difficulty and scheme: OK');

const html=fs.readFileSync(path.join(__dirname,'../index.html'),'utf8');for(const id of ['briefing','briefingRegion','briefingName','regionMarker','skipBriefing','saveScheme','loadScheme','battleDifficulty']) assert(html.includes('id="'+id+'"'),'missing UI element '+id);

// Drone health bars are compact and visible only after damage.
let rects=[];drawing.fillRect=(...args)=>rects.push(args);
vm.runInContext(`net=null;battleSlots=null;activeMap='valley';baseCount=2;init();units=[makeUnit('ally','scout',300,300)];draw()`,context);
assert.equal(rects.filter(r=>r[1]===-31&&r[3]===2).length,0,'healthy drone has no health bar');
rects=[];vm.runInContext('units[0].hp=units[0].max/2;draw()',context);
let bars=rects.filter(r=>r[1]===-31&&r[3]===2);assert.equal(bars.length,2);assert(Math.abs(bars[0][2]-44/3)<1e-8);assert(Math.abs(bars[1][2]-22/3)<1e-8);
console.log('Damaged-only compact drone health bar: OK');
// Three distinct resource images repeat deterministically for local and LAN points.
const imagesDrawn=[];drawing.drawImage=(...args)=>imagesDrawn.push(args[0].src);
vm.runInContext(`net=null;battleSlots=null;activeMap='valley';baseCount=2;playerSlot=0;init();points=[{x:100,y:100,owner:null},{x:200,y:100,owner:'ally'},{x:300,y:100,owner:'enemy'},{x:400,y:100,owner:null}];draw()`,context);
for(const name of ['gas-topdown','oil-topdown','coal-topdown'])assert(imagesDrawn.some(src=>src&&src.includes('resources/'+name)),name+' is rendered');
assert.equal(imagesDrawn.filter(src=>src&&src.includes('resources/gas-topdown')).length,2,'resource types repeat by point index');
assert.equal(vm.runInContext("terrainPath('valley')",context),'assets/terrain-topdown.jpg');assert.equal(vm.runInContext("terrainPath('desert')",context),'assets/terrain-desert-topdown.jpg');assert.equal(vm.runInContext("terrainPath('winter')",context),'assets/terrain-winter-topdown.jpg');assert.equal(vm.runInContext("terrainPath('donetsk')",context),'assets/terrain-donetsk.png');assert.equal(vm.runInContext("terrainImages.grand===terrainImages.valley",context),true,'shared art is loaded once');
let roofArgs;drawing.drawImage=(...args)=>{roofArgs=args};vm.runInContext('drawRoof({naturalWidth:400,naturalHeight:200},120,70)',context);assert.equal(roofArgs[3],120);assert.equal(roofArgs[4],60,'roof art preserves original proportions');
console.log('Gas, oil and coal point art: OK');
// Local resource upgrade, damage shutdown, repair, ownership and persistence.
vm.runInContext(`battleSlots=null;playerSlot=0;activeMap='valley';baseCount=2;init();playMode='solo';points[0].owner='ally';credits=1000;selectedPoint=0;updateResourcePanel();`,context);
assert.equal(el('resourceControls').hidden,false);el('resourceUpgrade').onclick();
assert.equal(vm.runInContext('points[0].level',context),2);assert.equal(vm.runInContext('credits',context),800);
vm.runInContext('units=[];updatePoints(10)',context);assert.equal(vm.runInContext('credits',context),850);
vm.runInContext('points[0].hp=0;updatePoints(10)',context);assert.equal(vm.runInContext('credits',context),850,'disabled point has no income');
el('resourceRepair').onclick();assert.equal(vm.runInContext('points[0].hp',context),150);assert.equal(vm.runInContext('credits',context),750);
vm.runInContext("points[0].owner='enemy';updateResourcePanel()",context);assert.equal(el('resourceControls').hidden,true,'enemy point cannot be managed');
vm.runInContext("points[0].owner='ally';points[0].hp=77;points[0].level=3;saveSolo();points=[]",context);el('continueGame').onclick();vm.runInContext('zoom=1;camX=0;camY=0',context);assert.equal(vm.runInContext('points[0].hp',context),77);assert.equal(vm.runInContext('points[0].level',context),3);
vm.runInContext(`units=[makeUnit('enemy','scout',points[0].x+20,points[0].y)];units[0].cool=0;botStates.enemy.nextPlan=1000;botStates.enemy.nextSpawn=1000;`,context);let hpBefore=vm.runInContext('points[0].hp',context);vm.runInContext('update(.1)',context);assert(vm.runInContext('points[0].hp',context)<hpBefore,'enemy damages owned point');
vm.runInContext(`net=null;battleSlots=null;activeMap='valley';init();playMode='solo';botStates={};let defender=makeUnit('ally','scout',300,300),attacker=makeUnit('enemy','bomber',430,300);defender.cool=0;attacker.cool=0;units=[defender,attacker];globalThis.enemyBefore=attacker.hp;for(let i=0;i<30;i++)update(.1);globalThis.enemyAfter=attacker.hp;globalThis.defenderX=defender.x;attacker.hp=0;for(let i=0;i<45;i++)update(.1);globalThis.backX=defender.x`,context);assert(context.enemyAfter<context.enemyBefore,'defender returns fire');assert(context.defenderX>300,'defender approaches attacker outside range');assert(Math.abs(context.backX-300)<6,'defender returns to initial position');
console.log('Local resource management, combat and save: OK');

// Type-specific prices, medic repair, attack warning and site defenses.
vm.runInContext(`battleSlots=null;playerSlot=0;activeMap='valley';baseCount=2;init();playMode='solo';points.forEach(p=>p.owner='ally');credits=2000;selectedPoint=1;updateResourcePanel()`,context);
assert(el('resourceUpgrade').textContent.includes('250'));el('resourceUpgrade').onclick();assert.equal(vm.runInContext('credits',context),1750);
vm.runInContext('selectedPoint=2;updateResourcePanel()',context);assert(el('resourceUpgrade').textContent.includes('300'));el('resourceUpgrade').onclick();assert.equal(vm.runInContext('credits',context),1450);
vm.runInContext('selectedPoint=0;updateResourcePanel()',context);el('resourceFortify').onclick();el('resourceFortify').onclick();assert.equal(vm.runInContext('turrets.length',context),2);assert.equal(vm.runInContext('credits',context),1050);el('resourceFortify').onclick();assert.equal(vm.runInContext('turrets.length',context),2);
vm.runInContext(`points[0].hp=0;units=[makeUnit('ally','medic',points[0].x+40,points[0].y)];units[0].cool=0;botStates.enemy.nextPlan=1000;botStates.enemy.nextSpawn=1000;update(.01)`,context);assert(vm.runInContext('points[0].hp',context)>0,'medic restarts disabled friendly resource');
vm.runInContext(`points[0].owner='enemy';units=[];update(.01)`,context);assert.equal(vm.runInContext('turrets.length',context),0,'defenses are removed after losing the point');
vm.runInContext(`points[0].owner='ally';points[0].hp=300;elapsed=10;resourceAlerts={};hit(points[0],20)`,context);assert.equal(el('resourceAlert').hidden,false);assert(el('resourceAlert').textContent.includes('ГАЗ'));
vm.runInContext('resourceAlertUntil=0;hit(points[0],5)',context);assert.equal(vm.runInContext('resourceAlertUntil',context),0,'warning is throttled');
vm.runInContext('elapsed=19;hit(points[0],5)',context);assert.equal(vm.runInContext('resourceAlertUntil',context),24);
console.log('Resource pricing, medic repair, defense and warning: OK');
// Ukrainian HQ artwork, smoke, one-time destruction and reset.
const hqImages=[];drawing.drawImage=(...a)=>hqImages.push(a[0].src);
vm.runInContext(`net=null;battleSlots=null;playerSlot=0;activeMap='valley';baseCount=2;init();playMode='solo';animationTime=10;draw()`,context);
assert(hqImages.some(src=>src&&src.includes('assets/bases/ukraine-topdown.png')),'Ukrainian building rendered');
assert(vm.runInContext("isUkraineBase(bases.find(b=>b.team==='ally'))&&!isUkraineBase(bases.find(b=>b.team==='enemy'))",context));
vm.runInContext(`bases[0].hp=500;draw();bases[0].hp=0;units=units.filter(u=>u.team!=='ally');update(.01)`,context);
assert.equal(vm.runInContext('gameOver',context),true);assert.equal(vm.runInContext('baseDeathAt.ally',context),10);assert.equal(vm.runInContext('pendingResultAt',context),11.8);
vm.runInContext(`animationTime=10.5;recordBaseDestruction();draw()`,context);assert.equal(vm.runInContext('baseDeathAt.ally',context),10,'destruction starts only once');
vm.runInContext(`init()`,context);assert.equal(vm.runInContext('pendingResultAt',context),null);assert.equal(vm.runInContext('baseDeathAt.ally',context),undefined);
vm.runInContext(`net={team:'enemy',mode:'team'};bases.find(b=>b.team==='ally').hp=0;recordBaseDestruction()`,context);assert.equal(vm.runInContext('baseDeathAt.ally',context),10.5,'LAN sees the same team headquarters');
console.log('Ukrainian HQ artwork, destruction timing and restart: OK');
// Local construction starts with only HQ and two drones, then uses medic 05.
vm.runInContext(`net=null;battleSlots=null;playerSlot=0;activeMap='valley';baseCount=2;init();playMode='solo';credits=2000`,context);
assert.equal(vm.runInContext('hangars.length',context),0);assert.equal(vm.runInContext("units.filter(u=>u.team==='ally').length",context),2);
el('baseBuild05').onclick();assert.equal(vm.runInContext("units.filter(u=>u.team==='ally'&&u.type==='medic'&&u.variant===5).length",context),1);
vm.runInContext(`selected=[units.find(u=>u.team==='ally'&&u.type==='medic'&&u.variant===5)];updateUI()`,context);assert.equal(el('constructionControls').hidden,false);
el('placeHangar').onclick();el('rotateBuilding').onclick();assert.equal(vm.runInContext('buildAngle',context),90);
vm.runInContext('placeBuilding({x:selected[0].x+80,y:selected[0].y})',context);assert.equal(vm.runInContext('hangars.length',context),1);assert.equal(vm.runInContext('hangars[0].angle',context),90);
vm.runInContext(`points=[];botStates.enemy.nextSpawn=1000;botStates.enemy.nextPlan=1000;bases[0].hp=0;update(.01)`,context);assert.equal(vm.runInContext('gameOver',context),false,'surviving drones can rebuild');
el('placeBase').onclick();el('rotateBuilding').onclick();vm.runInContext('placeBuilding({x:selected[0].x-90,y:selected[0].y-70})',context);assert.equal(vm.runInContext('bases[0].hp',context),1000);assert.equal(vm.runInContext('bases[0].angle',context),90);
let afterRebuild=vm.runInContext('credits',context);el('placeBase').onclick();vm.runInContext('placeBuilding({x:selected[0].x-90,y:selected[0].y-70})',context);assert.equal(vm.runInContext('credits',context),afterRebuild,'one HQ per side');
vm.runInContext(`buildMode=null;saveSolo();hangars=[]`,context);el('continueGame').onclick();vm.runInContext('zoom=1;camX=0;camY=0',context);assert.equal(vm.runInContext("hangars.filter(h=>h.team==='ally').length",context),1,'hangar survives save');
vm.runInContext(`bases[0].hp=0;units=units.filter(u=>u.team!=='ally');update(.01)`,context);assert.equal(vm.runInContext('gameOver',context),true,'lose only after HQ and all drones are lost');
console.log('Local construction, rotation, rebuild, save and defeat: OK');
// Timed construction gates production and persists across local saves.
vm.runInContext(`net=null;battleSlots=null;playerSlot=0;activeMap='valley';baseCount=2;init();playMode='solo';credits=2000;botStates={}`,context);
el('baseBuild05').onclick();vm.runInContext(`selected=[units.find(u=>u.team==='ally'&&u.type==='medic'&&u.variant===5)];updateUI()`,context);
el('placeHangar').onclick();vm.runInContext('placeBuilding({x:selected[0].x+80,y:selected[0].y})',context);
assert.equal(vm.runInContext('hangars[0].build_remaining',context),15);let countBefore=vm.runInContext('units.length',context);
vm.runInContext(`$('variantSelect').value='1';build('scout');update(5)`,context);assert.equal(vm.runInContext('units.length',context),countBefore,'unfinished hangar cannot produce');assert.equal(vm.runInContext('hangars[0].build_remaining',context),10);
vm.runInContext('saveSolo();hangars=[]',context);el('continueGame').onclick();vm.runInContext('zoom=1;camX=0;camY=0',context);assert.equal(vm.runInContext('hangars[0].build_remaining',context),10);
vm.runInContext('botStates={};update(10);build("scout")',context);assert.equal(vm.runInContext('hangars[0].build_remaining',context),0);assert.equal(vm.runInContext('units.length',context),countBefore+1);
console.log('Timed local construction and resume: OK');
// Network controls send the same construction requests for non-first players.
vm.runInContext(`net=null;battleSlots=null;playerSlot=0;activeMap='valley';baseCount=2;init();gameOver=false;net={team:'enemy',mode:'ffa'};credits=1000;points=[];hangars=[];globalThis.sent=[];command=(action,data={})=>{sent.push({action,...data})};selected=[makeUnit('enemy','medic',400,400,5)];selected[0].id='builder-id';updateUI()`,context);
assert.equal(el('constructionControls').hidden,false,'LAN player can select their own builder');el('placeHangar').onclick();vm.runInContext('placeBuilding({x:500,y:400})',context);
assert.equal(context.sent[0].action,'place_structure');assert.equal(context.sent[0].builder_id,'builder-id');assert.equal(context.sent[0].kind,'hangar');el('baseBuild05').onclick();assert.equal(context.sent[1].action,'build_05');
console.log('LAN construction controls target the correct player: OK');
// Press, drag, release to rotate; construction pauses when ordered away and resumes on click.
vm.runInContext(`net=null;battleSlots=null;playerSlot=0;activeMap='valley';baseCount=2;init();playMode='solo';credits=2000;botStates={};units=[];let worker=makeUnit('ally','medic',210,540,5);units.push(worker);selected=[worker];updateUI()`,context);
vm.runInContext('buildAngle=270',context);el('placeHangar').onclick();assert.equal(vm.runInContext('buildAngle',context),0);let sx=100+300/1100*400,sy=100+540/650*400;
let press={clientX:sx,clientY:sy,button:0,pointerType:'mouse',pointerId:12,preventDefault:noop};canvas.handlers.pointerdown(press);
assert.equal(vm.runInContext('hangars.length',context),0,'placement waits for release');
canvas.handlers.pointermove({...press,clientX:sx+30});assert.equal(vm.runInContext('buildAngle',context),270);
canvas.handlers.pointerup({...press,clientX:sx+30});assert.equal(vm.runInContext('hangars.length',context),1);assert.equal(vm.runInContext('hangars[0].angle',context),270);
vm.runInContext(`for(let i=0;i<60;i++)update(.05)`,context);let remaining=vm.runInContext('hangars[0].build_remaining',context);assert(remaining<15,'builder arrives and works');
let oldX=vm.runInContext('units[0].x',context),oldY=vm.runInContext('units[0].y',context);vm.runInContext('update(.05)',context);let dx=vm.runInContext('units[0].x',context)-oldX,dy=vm.runInContext('units[0].y',context)-oldY;assert(Math.abs(vm.runInContext('units[0].facing',context)-Math.atan2(dy,dx))<1e-8,'builder faces its orbital movement');
let away={...press,clientX:100+100/1100*400,clientY:100+300/650*400,button:2};canvas.handlers.pointerdown(away);
assert.equal(vm.runInContext('units[0].build_target',context),null);remaining=vm.runInContext('hangars[0].build_remaining',context);vm.runInContext('for(let i=0;i<30;i++)update(.05)',context);assert.equal(vm.runInContext('hangars[0].build_remaining',context),remaining,'site pauses when worker leaves');
canvas.handlers.pointerdown(press);assert(vm.runInContext('!!units[0].build_target',context),'click unfinished site assigns worker');vm.runInContext('for(let i=0;i<160;i++)update(.05)',context);assert(vm.runInContext('hangars[0].build_remaining',context)<remaining,'construction resumes after worker returns');
assert(Math.abs(vm.runInContext("spriteFrontAngle({type:'scout',variant:1})",context)-Math.PI/2)<1e-8);assert(Math.abs(vm.runInContext("spriteFrontAngle({type:'medic',variant:5})",context)-Math.PI/2)<1e-8);
console.log('Drag rotation, worker orbit, pause/resume and forward facing: OK');
vm.runInContext(`net={team:'enemy',mode:'ffa'};globalThis.sent=[];command=(action,data={})=>{sent.push({action,...data})};gameOver=false;selected=[makeUnit('enemy','medic',300,300,5)];selected[0].id='own-builder';hangars=[{team:'enemy',x:350,y:350,hp:400,max:400,build_remaining:7,build_total:15,construction_id:'hangar:site'}]`,context);
assert(vm.runInContext('resumeAt({x:350,y:350})',context));assert.equal(context.sent[0].action,'resume_build');assert.equal(context.sent[0].builder_id,'own-builder');assert.equal(context.sent[0].target_id,'hangar:site');
console.log('LAN unfinished-site resume command: OK');
// Actual local combat damages unfinished sites, retains damage on completion, and clears builders when destroyed.
vm.runInContext(`net=null;battleSlots=null;activeMap='valley';baseCount=2;init();playMode='solo';botStates={};units=[];globalThis.weldWorker=makeUnit('ally','medic',355,540,5);globalThis.weldAttacker=makeUnit('enemy','heavy',300,480);weldAttacker.damage=100;weldAttacker.cool=0;units=[weldWorker,weldAttacker];hangars=[{team:'ally',x:300,y:540,hp:400,max:400,build_remaining:15,build_total:15,construction_id:'test-site',build_active:true}];weldWorker.build_target='test-site';gameOver=false`,context);
vm.runInContext('update(.1)',context);assert.equal(vm.runInContext('hangars[0].hp',context),300,'enemy damages unfinished hangar');
vm.runInContext('advanceConstruction(100)',context);assert.equal(vm.runInContext('hangars[0].build_remaining',context),0);assert.equal(vm.runInContext('hangars[0].hp',context),300,'completion does not heal damage');
vm.runInContext("hangars[0].build_remaining=10;hangars[0].hp=1;weldWorker.build_target='test-site';weldAttacker.cool=0;update(.1)",context);assert.equal(vm.runInContext('hangars.length',context),0);assert.equal(vm.runInContext('ruins.length',context),1);assert.equal(vm.runInContext('weldWorker.build_target',context),null);assert.equal(vm.runInContext("particles.filter(p=>p.kind==='explosion').length",context),1);
// Welding is conditional on an active, live weldWorker; pause and destroyed sites produce no arcs.
vm.runInContext(`units=[makeUnit('ally','medic',355,540,5)];units[0].build_target='visual';globalThis.site={x:300,y:540,team:'ally',hp:300,max:400,build_remaining:5,build_total:15,build_active:true,construction_id:'visual'}`,context);
let weldArcs=0;drawing.arc=()=>weldArcs++;vm.runInContext('drawWelding(site)',context);assert(weldArcs>0,'active builder produces welding flash');weldArcs=0;vm.runInContext('site.build_active=false;drawWelding(site)',context);assert.equal(weldArcs,0,'paused construction does not spark');vm.runInContext('site.build_active=true;site.hp=0;drawWelding(site)',context);assert.equal(weldArcs,0,'destroyed site does not spark');
vm.runInContext('site.hp=300;site.build_active=true;units[0].fuel=0;drawWelding(site)',context);assert.equal(weldArcs,0,'weldWorker without fuel does not spark');
console.log('Unfinished structure combat, destruction, welding and pause visuals: OK');
// The ghost uses the real artwork, translucent, with its +Y entrance marker rotated with it.
vm.runInContext(`net=null;battleSlots=null;playerSlot=0;activeMap='valley';baseCount=2;init();playMode='solo';credits=2000;botStates={};units=[makeUnit('ally','medic',210,540,5)];selected=[units[0]];bases[0].hp=0;updateUI()`,context);
let ghostImages=[],ghostRotations=[],ghostText=[];drawing.drawImage=(...args)=>ghostImages.push({image:args[0],alpha:drawing.globalAlpha,args});drawing.rotate=a=>ghostRotations.push(a);drawing.fillText=(...args)=>ghostText.push(args);
vm.runInContext("drawBuildingPreview({x:300,y:540},'base',270)",context);
assert(ghostImages.some(x=>x.image===vm.runInContext('ukraineHQ',context)&&x.alpha===.58),'ghost shows translucent HQ artwork');assert(ghostRotations.some(x=>Math.abs(x-1.5*Math.PI)<1e-8),'art and entrance rotate together');assert(ghostText.some(x=>x[0]==='ПЕРЕД'&&x[2]>41),'front marker at entrance below building');
ghostText=[];ghostImages=[];vm.runInContext("drawBuildingPreview({x:300,y:540},'hangar',0)",context);assert(ghostImages.some(x=>x.image===vm.runInContext('ukraineHangar',context)&&x.alpha===.58),'hangar preview uses transparent Ukrainian artwork');assert(ghostText.some(x=>x[0]==='ПЕРЕД'&&x[2]>28));
assert.equal(vm.runInContext("constructionError({x:300,y:540},'hangar')",context),null);vm.runInContext('points.push({x:300,y:540})',context);assert(vm.runInContext("!!constructionError({x:300,y:540},'hangar')",context),'blocked locations shown invalid');vm.runInContext('points.pop()',context);
// A different pointer cannot rotate or release the anchored placement; cancellation never builds.
el('placeHangar').onclick();let finger={clientX:100+300/1100*400,clientY:100+540/650*400,button:0,pointerType:'touch',pointerId:71,preventDefault:noop};canvas.handlers.pointerdown(finger);assert.equal(vm.runInContext('hangars.length',context),0);let anchor=vm.runInContext('JSON.stringify(buildAim)',context);
canvas.handlers.pointermove({...finger,pointerId:72,clientX:finger.clientX+30});assert.equal(vm.runInContext('JSON.stringify(buildAim)',context),anchor);canvas.handlers.pointerup({...finger,pointerId:72});assert.equal(vm.runInContext('hangars.length',context),0);
canvas.handlers.pointermove({...finger,clientY:finger.clientY+30});assert.equal(vm.runInContext('buildAngle',context),0,'drag toward bottom makes entrance point down');canvas.handlers.pointercancel(finger);canvas.handlers.pointerup(finger);assert.equal(vm.runInContext('hangars.length',context),0,'cancel does not build');
// LAN sends one placement on release with the angle shown in the preview, not on press.
vm.runInContext(`net={team:'enemy',mode:'ffa'};playMode='solo';gameOver=false;credits=2000;points=[];hangars=[];sent=[];selected=[makeUnit('enemy','medic',400,400,5)];selected[0].id='lan-worker';updateUI()`,context);el('placeHangar').onclick();let lanPress={clientX:100+500/1100*400,clientY:100+400/650*400,button:0,pointerType:'mouse',pointerId:80,preventDefault:noop};canvas.handlers.pointerdown(lanPress);assert.equal(context.sent.length,0);canvas.handlers.pointermove({...lanPress,clientX:lanPress.clientX+30});assert.equal(vm.runInContext('buildAngle',context),270);canvas.handlers.pointerup({...lanPress,clientX:lanPress.clientX+30});assert.equal(context.sent.length,1);assert.equal(context.sent[0].action,'place_structure');assert.equal(context.sent[0].angle,270);assert(Math.abs(context.sent[0].x-500)<1e-8);assert(Math.abs(context.sent[0].y-400)<1e-8);
console.log('Transparent accurate building ghost, entrance direction, release and pointer cancellation: OK');
// Ukrainian artwork is faction-based, not merely “my team”, and is reused by the placement ghost.
vm.runInContext(`net=null;battleSlots=null;playerSlot=0`,context);
assert(vm.runInContext("isUkraineHangar('ally')",context));assert(!vm.runInContext("isUkraineHangar('enemy')",context));
vm.runInContext(`battleSlots=['russia','ukraine','poland'];playerSlot=1`,context);
assert(vm.runInContext("isUkraineHangar('ally')",context));assert(!vm.runInContext("isUkraineHangar('enemy')",context));
vm.runInContext(`net={team:'enemy',mode:'ffa'};battleSlots=null`,context);
assert(vm.runInContext("isUkraineHangar('ally')",context),'other LAN players see Ukraine faction art');assert(!vm.runInContext("isUkraineHangar('enemy')",context),'non-Ukrainian LAN player keeps generic hangar');
ghostImages=[];vm.runInContext("drawHangarArt({team:'ally'})",context);assert(ghostImages.some(x=>x.image===vm.runInContext('ukraineHangar',context)),'built Ukrainian hangar uses asset');
ghostImages=[];ghostText=[];vm.runInContext("drawHangarArt({team:'enemy'})",context);assert.equal(ghostImages.length,0);assert(ghostText.some(x=>x[0]==='АНГАР'));
vm.runInContext("ukraineHangar.complete=false",context);ghostImages=[];ghostText=[];vm.runInContext("drawHangarArt({team:'ally'})",context);assert.equal(ghostImages.length,0);assert(ghostText.some(x=>x[0]==='АНГАР'),'fallback while art loads');vm.runInContext('ukraineHangar.complete=true',context);
console.log('Ukrainian flagged hangar by faction, LAN and fallback: OK');
// Gate animation follows successful production, smoke follows damage, and ruins persist in saves.
vm.runInContext(`net=null;battleSlots=null;playerSlot=0;activeMap='valley';baseCount=2;init();playMode='solo';credits=2000;botStates={};elapsed=100;hangars=[{team:'ally',x:300,y:500,hp:400,max:400,angle:90,construction_id:'animated'}];productionHangarId='animated';$('variantSelect').value='1';build('scout')`,context);
assert.equal(vm.runInContext('hangars[0].door_open_until',context),101.8);vm.runInContext('elapsed=100.5',context);assert.equal(vm.runInContext('hangarDoorAmount(hangars[0])',context),1);vm.runInContext('elapsed=102',context);assert.equal(vm.runInContext('hangarDoorAmount(hangars[0])',context),0);
vm.runInContext('elapsed=100.5;hangars[0].build_remaining=2',context);assert.equal(vm.runInContext('hangarDoorAmount(hangars[0])',context),0,'unfinished hangar has closed doors');vm.runInContext('hangars[0].build_remaining=0',context);
let smokeArcs=0,flagMoves=[];drawing.arc=()=>smokeArcs++;drawing.lineTo=(x,y)=>flagMoves.push([x,y]);vm.runInContext('animationTime=1;drawHangarEffects(hangars[0])',context);assert.equal(smokeArcs,0,'undamaged hangar has no smoke');let firstFlag=JSON.stringify(flagMoves);flagMoves=[];vm.runInContext('animationTime=1.4;hangars[0].hp=150;drawHangarEffects(hangars[0])',context);assert(smokeArcs>=4,'damaged hangar emits smoke');assert.notEqual(JSON.stringify(flagMoves),firstFlag,'flag and effects react to time');
vm.runInContext("net={team:'enemy',mode:'ffa',ready:true};elapsed=100;netStateAt=1;animationTime=1.2",context);assert(vm.runInContext('hangarDoorAmount(hangars[0])',context)>0,'LAN door interpolates authoritative time');vm.runInContext('net=null;ruins=[{x:300,y:500,angle:90,team:"ally"}];saveSolo();ruins=[]',context);el('continueGame').onclick();vm.runInContext('zoom=1;camX=0;camY=0',context);assert.equal(vm.runInContext('ruins.length',context),1);assert.equal(vm.runInContext('ruins[0].angle',context),90);
let debrisCount=0;drawing.fillRect=()=>debrisCount++;vm.runInContext('drawHangarRuin(ruins[0])',context);assert(debrisCount>=5,'rubble is drawn');
console.log('Hangar gate timing, flag, damage smoke, LAN state and persistent debris: OK');
// Upgrades cost credits, change durability/appearance, and cleanup can be interrupted.
vm.runInContext(`net=null;battleSlots=null;playerSlot=0;activeMap='valley';baseCount=2;init();playMode='solo';credits=2000;botStates={};hangars=[{team:'ally',x:300,y:500,hp:250,max:400,construction_id:'upgrade-me'}];productionHangarId='upgrade-me';refreshHangarUpgrade()`,context);
assert.equal(el('hangarLevelInfo').textContent,'АНГАР · РІВЕНЬ 1');el('upgradeHangar').onclick();assert.equal(vm.runInContext('hangars[0].level',context),2);assert.equal(vm.runInContext('hangars[0].max',context),550);assert.equal(vm.runInContext('hangars[0].hp',context),400);assert.equal(vm.runInContext('credits',context),1800);el('upgradeHangar').onclick();assert.equal(vm.runInContext('hangars[0].level',context),3);assert.equal(vm.runInContext('credits',context),1400);assert(el('upgradeHangar').disabled);
vm.runInContext(`units=[makeUnit('ally','medic',272,500,5)];selected=[units[0]];ruins=[{id:'clean-me',x:300,y:500,team:'ally'}];`,context);assert(vm.runInContext('cleanAt({x:300,y:500})',context));assert.equal(vm.runInContext('units[0].clear_target',context),'clean-me');vm.runInContext('cleanStep(units[0],1)',context);assert.equal(vm.runInContext('ruins[0].clean_left',context),3);vm.runInContext('units[0].clear_target=null;update(.1)',context);assert.equal(vm.runInContext('ruins[0].clean_left',context),3,'cleanup pauses on interruption');vm.runInContext('saveSolo();ruins=[]',context);el('continueGame').onclick();vm.runInContext('zoom=1;camX=0;camY=0',context);assert.equal(vm.runInContext('ruins[0].id',context),'clean-me');assert.equal(vm.runInContext('ruins[0].clean_left',context),3);vm.runInContext('assignCleanup(units[0],ruins[0]);cleanStep(units[0],3)',context);assert.equal(vm.runInContext('ruins.length',context),0);
// Fire only appears at critical health; emergency red lamps only flash shortly after a hit.
let effectWrites=[],effectFills=[];drawing.fillRect=(...a)=>effectWrites.push({style:drawing.fillStyle,args:a});drawing.fill=()=>effectFills.push(drawing.fillStyle);vm.runInContext(`net=null;elapsed=10;animationTime=1;hangars[0].hp=100;hangars[0].last_hit_at=10;drawHangarEffects(hangars[0])`,context);assert(effectFills.includes('#e35c22'),'critical damage produces fire');vm.runInContext(`animationTime=1.2;drawHangarEffects(hangars[0])`,context);assert(effectWrites.some(v=>v.style==='#ff3434'),'attack activates warning lamps');effectFills=[];vm.runInContext('hangars[0].hp=hangars[0].max;drawHangarEffects(hangars[0])',context);assert(!effectFills.includes('#e35c22'),'healthy hangar has no fire');
vm.runInContext("hangars[0].angle=270;productionHangarId=hangars[0].construction_id",context);el('straightenHangar').onclick();assert.equal(vm.runInContext('hangars[0].angle',context),0);
let heard=[];context.window.DroneAudio={playEffect:k=>heard.push(k)};vm.runInContext("playHangarDoor({team:'ally',x:300,y:500})",context);assert(heard.includes('hangar_door'));delete context.window.DroneAudio;
vm.runInContext(`net=null;activeMap='valley';battleSlots=null;init();playMode='solo';botStates={};units=[makeUnit('ally','medic',300,200,1)];units[0].speed=1000;units[0].fuel=2;applyRally(units[0],{rally:[{x:500,y:200},{x:700,y:200}]});for(let i=0;i<20;i++)update(.2);globalThis.endX=units[0].x;for(let i=0;i<10;i++)update(.2)`,context);
assert(Math.abs(context.endX-700)<=6);assert.equal(vm.runInContext('units[0].x',context),context.endX);assert.equal(vm.runInContext('units[0].rally_active',context),false);assert.equal(vm.runInContext('units[0].fuel',context),1);
console.log('Hangar upgrade, fire, alarm, cleanup and sound: OK');
// Minimap visibility is live, drone-only, and never persists a last-known enemy dot.
vm.runInContext(`net=null;battleSlots=null;activeMap='donetsk';init();units=[makeUnit('ally','scout',100,100),makeUnit('enemy','scout',200,100)];`,context);
assert.equal(vm.runInContext('minimapVisible(units[1])',context),true);
vm.runInContext('units[1].x=1000;units[1].y=1000;bases[0].x=1000;bases[0].y=1000',context);
assert.equal(vm.runInContext('minimapVisible(units[1])',context),false,'base vision does not show enemy on minimap');
vm.runInContext('units[0].x=1000;units[0].y=1000',context);assert.equal(vm.runInContext('minimapVisible(units[1])',context),true);
vm.runInContext('units[0].hp=0',context);assert.equal(vm.runInContext('minimapVisible(units[1])',context),false,'lost drone vision immediately hides enemy');
for(const id of ['battleMap','lanMap','soloMap']){const options=html.match(new RegExp('<select id="'+id+'">([\\s\\S]*?)</select>'))[1];assert.equal((options.match(/<option/g)||[]).length,1);assert(options.includes('value="donetsk"'))}
assert(html.includes('id="minimap"'));assert(html.includes('title="Охороняти:'));
const heading=html.slice(html.indexOf('<div class="panel-heading">'),html.indexOf('<div class="canvas-wrap">'));const settings=html.slice(html.indexOf('<dialog id="settingsDialog"'),html.indexOf('</dialog>',html.indexOf('<dialog id="settingsDialog"')));
assert(heading.includes('class="quickbar"')&&!heading.includes('ПОЛЕ БОЮ'));for(const id of ['soundToggle','showHelp']){assert(settings.includes('id="'+id+'"'));assert(!heading.includes('id="'+id+'"'))}assert(!html.includes('id="unitUpgrade"'));assert(html.includes('id="droneDetailUpgrade"'));
let oldRect=drawing.fillRect,oldStrokeRect=drawing.strokeRect,paintRect=0;drawing.fillRect=()=>paintRect++;drawing.strokeRect=()=>paintRect++;vm.runInContext('drawMinimap()',context);assert.equal(paintRect,0,'minimap has no rectangular background or viewport box');drawing.fillRect=oldRect;drawing.strokeRect=oldStrokeRect;

console.log('Donetsk-only map selection and live drone minimap visibility: OK');

// Mouse camera controls also work during route editing without adding points.
vm.runInContext(`net=null;activeMap='donetsk';battleSlots=null;baseCount=2;init();playMode='solo';zoom=3;camX=400;camY=200;units=[];hangars=[{team:'ally',x:500,y:350,hp:400,max:400,construction_id:'pan-route'}];beginRallyAt({x:500,y:350});`,context);
let gameRect=el('game').getBoundingClientRect();
let wheelAt={clientX:gameRect.left+gameRect.width*.6,clientY:gameRect.top+gameRect.height*.5,deltaY:-1,preventDefault:noop};
let anchorBefore=vm.runInContext('pos',context)(wheelAt);canvas.handlers.wheel(wheelAt);let anchorAfter=vm.runInContext('pos',context)(wheelAt);assert(Math.abs(anchorBefore.x-anchorAfter.x)<1e-6&&Math.abs(anchorBefore.y-anchorAfter.y)<1e-6,'wheel zoom anchors world position under pointer');
let beforePan=vm.runInContext('camX',context);let mousePan=(x,button)=>({clientX:x,clientY:250,button,pointerType:'mouse',pointerId:33,preventDefault:noop});canvas.handlers.pointerdown(mousePan(300,1));canvas.handlers.pointermove(mousePan(270,1));canvas.handlers.pointerup(mousePan(270,1));assert(vm.runInContext('camX',context)>beforePan,'middle button pans even when plotting');assert.equal(vm.runInContext('rallyEdit.points.length',context),0);
let mini=el('minimap'),miniEvent=(x,y)=>({clientX:x,clientY:y,button:0,pointerType:'mouse',pointerId:34,preventDefault:noop,stopPropagation:noop});mini.handlers.pointerdown(miniEvent(300,300));assert(Math.abs(vm.runInContext('camX+W/(2*zoom)',context)-1090.5)<1e-6);assert(Math.abs(vm.runInContext('camY+H/(2*zoom)',context)-649)<1e-6);mini.handlers.pointermove(miniEvent(400,300));assert(vm.runInContext('camX+W/(2*zoom)',context)>1090.5);mini.handlers.pointerup(miniEvent(400,300));assert.equal(vm.runInContext('rallyEdit.points.length',context),0,'minimap never adds a route point');
vm.runInContext('net={team:"ally",mode:"ffa"};camX=400;camY=200',context);mini.handlers.pointerdown(miniEvent(300,300));mini.handlers.pointerup(miniEvent(300,300));assert.equal(vm.runInContext('rallyEdit.points.length',context),0,'LAN route stays intact during camera navigation');vm.runInContext('net=null;cancelRally()',context);
vm.runInContext('openBasePanel()',context);documentHandlers.pointerdown[0]({target:mini,button:0,pointerType:'mouse'});assert.equal(el('hangarDialog').hidden,false,'minimap navigation keeps panel open');documentHandlers.pointerdown[0]({target:canvas,button:1,pointerType:'mouse'});assert.equal(el('hangarDialog').hidden,false,'middle mouse camera navigation keeps panel open');documentHandlers.pointerdown[0]({target:canvas,button:0,pointerType:'mouse'});assert.equal(el('hangarDialog').hidden,true,'ordinary outside click still closes panel');
console.log('Mouse zoom, pan and minimap navigation during solo and LAN routes: OK');

// Desktop edge scrolling supports all directions and keeps route aim under the pointer.
vm.runInContext(`net=null;activeMap='donetsk';battleSlots=null;baseCount=2;init();playMode='solo';gameOver=false;briefingActive=false;zoom=3;panDrag=null;placementDrag=null;rallyEdit=null;drag=null`,context);
function edgeEvent(x,y,pointerType='mouse'){return {clientX:x,clientY:y,pointerType,pointerId:71,button:0,preventDefault:noop}}
for(const [x,y,dx,dy] of [[101,300,-1,0],[499,300,1,0],[300,101,0,-1],[300,499,0,1],[101,101,-1,-1],[499,101,1,-1],[101,499,-1,1],[499,499,1,1]]){vm.runInContext('camX=700;camY=350',context);canvas.handlers.pointermove(edgeEvent(x,y));vm.runInContext('cameraEdge(.1)',context);let [cx,cy]=vm.runInContext('[camX,camY]',context);assert.equal(Math.sign(cx-700),dx);assert.equal(Math.sign(cy-350),dy);assert(Math.abs(Math.hypot(cx-700,cy-350)-55)<1e-7,'edge speed matches arrow speed including diagonal')}
vm.runInContext('camX=700;camY=350',context);canvas.handlers.pointermove(edgeEvent(300,300));vm.runInContext('cameraEdge(.1)',context);assert.equal(vm.runInContext('camX',context),700,'center never scrolls');
canvas.handlers.pointermove(edgeEvent(499,300,'touch'));vm.runInContext('cameraEdge(.1)',context);assert.equal(vm.runInContext('camX',context),700,'touch cannot trigger mouse edge scroll');
canvas.handlers.pointermove(edgeEvent(499,300));canvas.handlers.pointerleave(edgeEvent(499,300));vm.runInContext('cameraEdge(.1)',context);assert.equal(vm.runInContext('camX',context),700,'leaving the field stops scrolling');
canvas.handlers.pointermove(edgeEvent(499,300));vm.runInContext("playMode='menu';cameraEdge(.1);playMode='solo';cameraEdge(.1)",context);assert.equal(vm.runInContext('camX',context),700,'opening the menu clears edge motion');
canvas.handlers.pointermove(edgeEvent(499,300));let queryAll=context.document.querySelectorAll;context.document.querySelectorAll=()=>[{}];vm.runInContext('cameraEdge(.1)',context);context.document.querySelectorAll=queryAll;assert.equal(vm.runInContext('camX',context),700,'open dialogs stop edge scrolling');
vm.runInContext(`net={team:'ally',mode:'ffa',ready:true};rallyEdit={aim:{x:0,y:0},points:[]};`,context);canvas.handlers.pointermove(edgeEvent(499,499));let oldAim=vm.runInContext('rallyEdit.aim.x',context);vm.runInContext('cameraEdge(.1)',context);assert(vm.runInContext('rallyEdit.aim.x',context)>oldAim,'route preview follows cursor while camera moves');assert.equal(vm.runInContext('rallyEdit.points.length',context),0,'edge scrolling does not add waypoints');vm.runInContext('net=null;rallyEdit=null;edgePointer=null',context);
console.log('Mouse edge scrolling in eight directions, route editing and LAN: OK');

// 3D is a presentation layer; switching to 2D never replaces game state.
let sceneCalls=0,hiddenScenes=0,lastFrame=null;context.window.DroneScene3D={render(c,frame){sceneCalls++;lastFrame=frame;return true},hide(){hiddenScenes++}};
vm.runInContext(`net=null;activeMap='donetsk';battleSlots=null;baseCount=2;init();playMode='solo';preferences.render3d=true;`,context);let idsBefore=vm.runInContext('units.map(u=>u.id).join()',context);vm.runInContext('draw()',context);assert.equal(sceneCalls,1);assert.equal(lastFrame.units.length,4);assert.equal(lastFrame.map,'donetsk');assert.equal(lastFrame.quality,vm.runInContext('renderQuality',context),'3D terrain follows selected graphics quality');
el('renderMode').value='2d';el('renderMode').onchange();vm.runInContext('draw()',context);assert.equal(hiddenScenes,1);assert.equal(sceneCalls,1);assert.equal(vm.runInContext('units.map(u=>u.id).join()',context),idsBefore,'render switch leaves gameplay untouched');
el('renderMode').value='3d';el('renderMode').onchange();vm.runInContext(`net={team:'ally',mode:'ffa',ready:true};draw()`,context);assert.equal(sceneCalls,2,'same 3D view receives LAN state');delete context.window.DroneScene3D;vm.runInContext('net=null',context);
console.log('3D view toggle retains local and LAN simulation state: OK');

(async()=>{
vm.runInContext(`net=null;battleSlots=null;playerSlot=0;activeMap='valley';baseCount=2;init();playMode='solo';credits=3000;botStates={};units=[];points=[];hangars=[{team:'ally',x:300,y:500,hp:400,max:400,construction_id:'h-one'},{team:'ally',x:500,y:500,hp:400,max:400,construction_id:'h-two'}];`,context);
const evt=(x,y,button=0,pointerType='mouse')=>({clientX:100+x/1100*400,clientY:100+y/650*400,button,pointerType,pointerId:90,preventDefault:noop});
canvas.handlers.pointerdown(evt(300,500,2));assert.equal(vm.runInContext('rallyEdit.ref.id',context),'h-one');assert.equal(el('rallyControls').hidden,false);
canvas.handlers.pointermove(evt(400,400));assert(Math.abs(vm.runInContext('rallyEdit.aim.x',context)-400)<1e-7);canvas.handlers.pointerdown(evt(400,400));canvas.handlers.pointerdown(evt(500,350));assert.equal(vm.runInContext('rallyEdit.points.length',context),2);
canvas.handlers.pointerdown(evt(500,350));assert.equal(el('rallyControls').hidden,true);assert.equal(vm.runInContext('hangars[0].rally.length',context),2);assert.equal(vm.runInContext('markers.length',context),2);
vm.runInContext("productionHangarId='h-one';build('scout')",context);assert(Math.abs(vm.runInContext('units[0].order.x',context)-400)<1e-7);assert(Math.abs(vm.runInContext('units[0].waypoints[0].x',context)-500)<1e-7);
vm.runInContext('units[0].x=units[0].order.x;units[0].y=units[0].order.y;moveUnit(units[0],units[0].order,.05)',context);assert(Math.abs(vm.runInContext('units[0].order.x',context)-500)<1e-7);
vm.runInContext("productionHangarId='h-two';build('scout')",context);assert.equal(vm.runInContext('units[1].order',context),null,'second hangar has separate route');
vm.runInContext('saveSolo();hangars=[]',context);el('continueGame').onclick();vm.runInContext('zoom=1;camX=0;camY=0',context);assert.equal(vm.runInContext('hangars[0].rally.length',context),2,'routes are saved locally');
canvas.handlers.pointerdown(evt(300,500,2));for(let i=0;i<10;i++)canvas.handlers.pointerdown(evt(100+i*50,300));assert.equal(vm.runInContext('rallyEdit.points.length',context),10);el('touchRally').onclick();assert.equal(vm.runInContext('hangars[0].rally.length',context),2,'cancel does not replace route');
canvas.handlers.pointerdown(evt(300,500,2));canvas.handlers.pointerdown(evt(300,500));assert.equal(vm.runInContext('hangars[0].rally.length',context),0,'tap building to clear route');
el('touchRally').onclick();canvas.handlers.pointerdown(evt(500,500,0,'touch'));assert.equal(vm.runInContext('rallyEdit.ref.id',context),'h-two');canvas.handlers.pointerdown(evt(550,350,0,'touch'));assert.equal(vm.runInContext('rallyEdit.points.length',context),1);canvas.handlers.pointerdown(evt(550,350,0,'touch'));assert.equal(vm.runInContext('hangars[1].rally.length',context),1);
// Unfinished sites reject rally editing and production, but become available after completion.
vm.runInContext(`bases[0].build_remaining=5;hangars[0].build_remaining=4;productionHangarId='h-one';globalThis.beforeCount=units.length;credits=3000;`,context);
canvas.handlers.pointerdown(evt(300,500,2));assert.equal(vm.runInContext('rallyEdit',context),null);assert(el('rallyInfo').textContent.includes('ДОБУДУЙТЕ'));vm.runInContext('cancelRally()',context);
el('touchRally').onclick();canvas.handlers.pointerdown(evt(150,490,0,'touch'));assert.equal(vm.runInContext('rallyEdit',context),null);assert(el('rallyInfo').textContent.includes('ДОБУДУЙТЕ'));vm.runInContext('cancelRally()',context);
vm.runInContext(`build('scout')`,context);assert.equal(vm.runInContext('units.length',context),context.beforeCount);let oldCredits=vm.runInContext('credits',context);el('baseBuild05').onclick();el('buildTurret').onclick();assert.equal(vm.runInContext('credits',context),oldCredits);
vm.runInContext('hangars[0].build_remaining=0;bases[0].build_remaining=0',context);canvas.handlers.pointerdown(evt(300,500,2));assert(vm.runInContext('!!rallyEdit',context));vm.runInContext('cancelRally()',context);
vm.runInContext(`net={team:'enemy',mode:'ffa'};gameOver=false;playMode='solo';bases=[{team:'ally',x:150,y:490,hp:1000,max:1000},{team:'enemy',x:950,y:150,hp:1000,max:1000}];hangars=[];turrets=[];points=[];globalThis.rallySent=[];command=async(action,data)=>{rallySent.push({action,...data});return true}`,context);
canvas.handlers.pointerdown(evt(950,150,2));canvas.handlers.pointerdown(evt(800,200));canvas.handlers.pointerdown(evt(800,200));await Promise.resolve();assert.equal(context.rallySent[0].action,'set_rally');assert.equal(context.rallySent[0].kind,'base');assert.equal(context.rallySent[0].building_id,'enemy');assert.equal(context.rallySent[0].points.length,1);
vm.runInContext(`ruins=[{id:'lan-ruin',x:800,y:200,team:'ally'}];selected=[makeUnit('enemy','medic',750,200,5)];selected[0].id='network-cleaner';`,context);assert(vm.runInContext('cleanAt({x:800,y:200})',context));assert.equal(context.rallySent.at(-1).action,'clean_ruin');assert.equal(context.rallySent.at(-1).ruin_id,'lan-ruin');
vm.runInContext(`hangars=[{team:'enemy',x:600,y:200,hp:400,max:400,construction_id:'network-hangar'}];productionHangarId='network-hangar';credits=1000;refreshHangarUpgrade()`,context);el('upgradeHangar').onclick();await Promise.resolve();assert.equal(context.rallySent.at(-1).action,'upgrade_hangar');assert.equal(context.rallySent.at(-1).hangar_id,'network-hangar');
assert(!html.includes('id="rallyOk"')&&!html.includes('id="rallyCancel"'));console.log('Mouse, touch and LAN rally routes, limit, clearing, spawn and save: OK');
})().catch(e=>{console.error(e);process.exitCode=1});

assert(!html.includes('id="battleWeather"')&&!html.includes('id="lanWeather"')&&!html.includes('id="soloWeather"'));
assert(fs.existsSync(path.join(__dirname,'../assets/terrain-donetsk.svg')));
assert.equal(vm.runInContext("mapDefs.donetsk.image",context),'donetsk');

assert(!html.includes('<span class="key">ЛКМ</span>'));assert(html.includes('concepts/medic-05.jpg'));
