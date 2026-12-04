const assert=require('assert');
const {WorkflowState}=require('../Retouch_Studio/local_engine/workflow_state.js');
function ready(){
 const s=new WorkflowState('click-doc');s.setGeneral({mask:'general'});s.confirmGeneral();
 s.addVariant('SAM31',{people:['mother','boy'].map((mask,i)=>({mask,overlay:mask,width:100,height:100,
   sam31_id:i,head:{x:.2+i*.4,y:.1,w:.1,h:.1},maskCoverage:{name:mask}})),
   review:{old:true},diagnostics:{views:[]}});
 s.select(0);s.person().profile='woman';s.person().settings={sliders:{smooth:27}};
 s.person().marker={x:.1,y:0};s.setClickMode('add');return s;
}
const reply=(names,changed=10)=>({masks:names.map(mask=>mask?{mask,overlay:'green-'+mask,width:100,height:100,empty:false,maskCoverage:{name:mask}}:null),click:{changed_pixels:changed,tolerance:12},review:{new:true}});
{
 const s=ready(),p=s.person(),saved={head:p.head,marker:p.marker,settings:p.settings,rawMask:p.rawMask,id:p.id};
 const g=s.beginClick([.5,.5]);g.revision=1;
 assert(s.acceptClick(g,1,reply(['added','transferred'])));
 assert.deepStrictEqual(s.people().map(p=>p.mask),['added','transferred']);assert.equal(s.clickHistory.length,1);
 g.revision=2;
 assert(!s.acceptClick(g,1,reply(['STALE','STALE'])));
 assert(s.acceptClick(g,2,reply(['less',null])));
 assert.deepStrictEqual(s.people().map(p=>p.mask),['less','boy'],'null means pre-click mask, not last revision');
 assert.equal(s.clickHistory.length,1);
 for(const k of Object.keys(saved))assert.strictEqual(p[k],saved[k],k);
 p.settings={sliders:{smooth:45}};p.profile='man';
 s.undoClick();assert.deepStrictEqual(s.people().map(p=>p.mask),['mother','boy']);
 assert.equal(p.settings.sliders.smooth,45);assert.equal(p.profile,'man');assert(s.variant().review.old);
 assert.throws(()=>s.undoClick(),/Немає/);
}
{
 const s=ready(),g=s.beginClick([.5,.5]);
 s.acceptClick(g,0,reply(['added','transferred']));g.revision++;
 s.acceptClick(g,1,reply([null,null],0));
 assert.deepStrictEqual(s.people().map(p=>p.mask),['mother','boy']);assert.equal(s.clickHistory.length,0);
 assert(s.variant().review.old);
}
{
 const s=ready(),g=s.beginClick([.5,.5]);s.setClickMode('');
 assert(!s.acceptClick(g,0,reply(['late',null])));
 s.setClickMode('add');const next=s.beginClick([.5,.5]);s.person().mask='external';
 assert.throws(()=>s.acceptClick(next,0,reply(['late',null])),/Маски вже/);
}
{
 const s=ready();
 for(let i=0;i<12;i++){const g=s.beginClick([.5,.5]);assert(s.acceptClick(g,0,reply(['a'+i,null])));}
 assert.equal(s.clickHistory.length,10);
 for(let i=0;i<10;i++)s.undoClick();assert.equal(s.person().mask,'a1');
}
{
 const s=ready(),g=s.beginClick([.5,.5]);s.select(1);
 assert(!s.acceptClick(g,0,reply(['late',null])));
}
console.log('2.0.28: click revisions, pre-click slider rollback, transfer, metadata, latest-only guards and 10-level undo OK');
