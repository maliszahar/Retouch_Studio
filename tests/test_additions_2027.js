/* Explicit preview/apply/undo contracts; no actual UXP/model inference. */
const assert=require('assert');const fs=require('fs');const vm=require('vm');
const {WorkflowState}=require('../Retouch_Studio/local_engine/workflow_state.js');
function ready(){
 const s=new WorkflowState('doc');s.setGeneral({mask:'general'});s.confirmGeneral();
 const person=(mask,id,x)=>({mask,overlay:'green-'+mask,width:80,height:60,empty:false,
   maskCoverage:{name:mask},head:{x,y:.1,w:.1,h:.1},sam31_id:id,score:.9});
 s.addVariant('SAM31',{people:[person('mother',90,.1),person('boy',12,.6)],
   review:{unassigned_pixels:25},diagnostics:{views:[{key:'boxes'}]},
   additions:[{sam31_id:90,added_pixels:25,overlay:'red-addition',
    person:{...person('mother-plus',90,.9),profile:'man',settings:'MUST NOT REPLACE',marker:'MUST NOT REPLACE'},
    review:{unassigned_pixels:0,overlap_pixels:0}}]});
 s.select(0);s.person().profile='woman';s.person().settings={sliders:{smoothingOut:29}};
 s.person().marker={x:.1,y:0};s.person().confirmed=true;
 return s;
}
{
 const s=ready(),before=s.person().mask;
 assert.throws(()=>s.applyAddition(),/перегляньте/);
 s.previewAddition();assert.strictEqual(s.additionPreview,true);assert.strictEqual(s.person().mask,before);
 s.previewAddition();assert.strictEqual(s.additionPreview,false);assert.strictEqual(s.person().mask,before);
}
{
 const s=ready(),p=s.person(),other=JSON.stringify(s.people()[1]);
 const head=p.head,marker=p.marker,settings=p.settings,raw=p.rawMask,id=p.id;
 s.previewAddition();assert.strictEqual(s.applyAddition(),25);
 assert.strictEqual(p.mask,'mother-plus');assert.strictEqual(JSON.stringify(s.people()[1]),other);
 assert.strictEqual(p.head,head);assert.strictEqual(p.marker,marker);assert.strictEqual(p.settings,settings);
 assert.strictEqual(p.profile,'woman');assert.strictEqual(p.id,id);assert.strictEqual(p.rawMask,raw);
 assert.strictEqual(p.confirmed,false);assert.strictEqual(p.edited,true);
 assert.strictEqual(s.variant().diagnostics,null);assert.strictEqual(s.variant().review.unassigned_pixels,0);
 assert.strictEqual(s.additionForSelected(),null);
 p.profile='child';p.settings={sliders:{smoothingOut:18}}; // Later settings must survive undo.
 s.select(1);s.person().settings={slider:'boy value'};
 s.undoAddition();assert.strictEqual(s.selected,0);
 assert.strictEqual(p.mask,'mother');assert.strictEqual(p.profile,'child');assert.strictEqual(p.settings.sliders.smoothingOut,18);
 assert.strictEqual(s.people()[1].settings.slider,'boy value');assert.strictEqual(p.head,head);assert.strictEqual(p.marker,marker);
 assert.strictEqual(s.variant().review.unassigned_pixels,25);assert(s.variant().diagnostics);
 assert.strictEqual(p.confirmed,false);assert(s.additionForSelected());assert.strictEqual(s.variant().additionUndo,null);
}
for(const edit of [s=>s.editPerson({mask:'lasso'}),s=>s.addPerson({mask:'new'}),s=>s.removePerson()]){
 const s=ready();s.previewAddition();s.applyAddition();edit(s);
 assert.strictEqual(s.variant().additionUndo,null);assert.strictEqual(s.additionForSelected(),null);
 assert.throws(()=>s.undoAddition());
}
{
 const s=ready();s.previewAddition();s.select(1);assert.strictEqual(s.additionPreview,false);assert.throws(()=>s.applyAddition());
 s.select(0);s.previewAddition();s.people()[1].mask='later lasso';
 assert.strictEqual(s.additionForSelected(),null);assert.throws(()=>s.applyAddition());assert.strictEqual(s.people()[0].mask,'mother');
}
{
 const s=ready();s.previewAddition();s.selected=1;assert.throws(()=>s.applyAddition());
 s.selected=0;s.applyAddition();s.people()[1].mask='changed';assert.throws(()=>s.undoAddition());
 assert.strictEqual(s.people()[1].mask,'changed');assert.strictEqual(s.people()[0].mask,'mother-plus');
 s.reset();assert.strictEqual(s.additionPreview,false);assert.strictEqual(s.variant(),undefined);
}
const panel=fs.readFileSync('Retouch_Studio/local_engine/workflow_panel.js','utf8');
{
 const s=ready();let renders=0;s.previewAddition();
 const ctx={state:()=>s,busy:false,pendingJob:null,log(){},notify(){},saveSettings(){},render(){renders++;},syncSlidersForPerson(){}};
 vm.createContext(ctx);vm.runInContext(panel.slice(panel.indexOf('  function select(i)'),panel.indexOf('  function bind(id,')),ctx);
 assert(ctx.select(0));assert.strictEqual(s.additionPreview,false);assert.strictEqual(renders,1);
}
{
 const s=ready(),nodes=new Map();const $=id=>{if(!nodes.has(id))nodes.set(id,{style:{},textContent:'',classList:{toggle(){}}});return nodes.get(id);};
 const ctx={s,p:s.person(),hasVariant:true,phase:'select',$,show:(id,on)=>{$(id).style.display=on?'block':'none';}};
 vm.createContext(ctx);
 const begin=panel.indexOf('    const addition =');const end=panel.indexOf('    // Повернення до перевірки кількості',begin);
 const render=()=>vm.runInContext('{'+panel.slice(begin,end)+'}',ctx);
 render();assert.strictEqual($('workflowPreviewAddition').style.display,'block');assert.strictEqual($('workflowApplyAddition').style.display,'none');
 s.previewAddition();render();assert.strictEqual($('workflowApplyAddition').style.display,'block');
 assert($('workflowApplyAddition').textContent.includes('№1'));assert($('workflowAdditionInfo').textContent.includes('25 пікс. оригіналу'));
 s.applyAddition();render();assert.strictEqual($('workflowUndoAddition').style.display,'block');assert.strictEqual($('workflowApplyAddition').style.display,'none');
 s.undoAddition();render();assert.strictEqual($('workflowUndoAddition').style.display,'none');
}
assert(panel.includes('addition_proposals:true'));
assert(panel.includes('await api.cutout(s, person,'));
assert(panel.includes('(previewAddition ? addition : null) || diagnosticView'));
console.log('2.0.27: preview-only display, explicit apply, identity/stale guards, additive undo, settings/markers/raw masks and DOM controls OK');
