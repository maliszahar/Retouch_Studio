const assert=require('assert');
const {WorkflowState}=require('../Retouch_Studio/local_engine/workflow_state.js');
function ready(){
 const s=new WorkflowState('transfer-doc');s.setGeneral({mask:'general'});s.confirmGeneral();
 s.addVariant('SAM31',{people:['mother','boy','third'].map((mask,i)=>({mask,overlay:mask,width:100,height:100,
   sam31_id:i,head:{x:.1+i*.3,y:.1,w:.1,h:.1},maskCoverage:{name:mask}})),review:{old:true},diagnostics:{views:[]}});
 s.select(0);s.people().forEach((p,i)=>{p.profile=i?'child':'woman';p.settings={sliders:{smooth:i+28}};p.marker={x:.1+i*.3,y:0};p.confirmed=true;});return s;
}
const before=s=>s.people().map(p=>({id:p.id,mask:p.mask}));
const mask=(name)=>({mask:name,overlay:'green-'+name,width:100,height:100,empty:false,maskCoverage:{name}});
const result=()=>({...mask('mother-fixed'),source_index:0,peer_masks:[null,mask('boy-fixed'),null],review:{unassigned_pixels:0}});
{
 const s=ready(),b=before(s),p=s.people(),keep=p.map(p=>({head:p.head,marker:p.marker,settings:p.settings,rawMask:p.rawMask,id:p.id,profile:p.profile}));
 s.editPeople(result(),b);assert.deepStrictEqual(s.people().map(p=>p.mask),['mother-fixed','boy-fixed','third']);
 p.forEach((p,i)=>{for(const k of Object.keys(keep[i]))assert.strictEqual(p[k],keep[i][k],k);});
 assert(!p[0].confirmed&&!p[1].confirmed&&p[2].confirmed);assert(!s.variant().diagnostics);
 assert.throws(()=>s.editPeople(result(),b),/Маски вже/);
}
{
 const s=ready(),b=before(s),r=result();r.peer_masks[1].width=99;
 assert.throws(()=>s.editPeople(r,b),/Розміри/);assert.deepStrictEqual(before(s),b,'validate ALL masks before changing any');
 r.peer_masks=[];assert.throws(()=>s.editPeople(r,b),/Неповний/);
}
{
 const s=ready(),b=before(s);s.select(1);
 assert.throws(()=>s.editPeople(result(),b),/Неповний/);
 assert.deepStrictEqual(before(s),b);
}
console.log('2.0.30: atomic source/receiver updates, complete prevalidation, stale selection/masks and preserved metadata OK');
