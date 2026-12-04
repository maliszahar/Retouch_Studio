/* Separate derived masks, stale guards and geometry invalidation. */
const assert=require('assert');
const {WorkflowState}=require('../Retouch_Studio/local_engine/workflow_state.js');
const mask=(name)=>({mask:name,overlay:'overlay-'+name,width:80,height:60,empty:false});
const skin=(name)=>({...mask(name),kind:'skin',skin_info:{edited:false},profile:'MUST NOT REPLACE'});
function ready(){
 const s=new WorkflowState('doc');s.setGeneral(mask('general'));s.confirmGeneral();
 s.addVariant('SAM31',{people:[{...mask('mother'),sam31_id:1},{...mask('boy'),sam31_id:2}],
  additions:[{sam31_id:1,added_pixels:2,overlay:'RED',person:mask('mother-plus')}]});
 s.select(0);return s;
}
function store(s,name){s.acceptSkin(skin(name),{id:s.person().id,mask:s.person().mask});return s.person().skin;}
{
 const s=ready(),p=s.person();p.profile='woman';p.settings={sliders:{texture:95}};p.marker={x:.2,y:0};p.confirmed=true;
 const original={...p};const first=store(s,'skin-mother');
 assert.equal(s.displayMask().mask,'mother');assert.equal(s.skinForSelected().mask,'skin-mother');
 Object.keys(original).forEach(k=>assert.strictEqual(p[k],original[k]));
 s.select(1);assert.equal(s.skinVisible,false);assert.equal(s.skinForSelected(),null);
 store(s,'skin-boy');s.select(0);assert.strictEqual(s.skinForSelected(),first);
 s.toggleSkin();assert.equal(s.skinVisible,true);s.toggleSkin();assert.equal(s.skinVisible,false);
 const basis={id:p.id,mask:p.mask};
 assert.throws(()=>s.acceptSkin(skin('bad'),{...basis,id:999}),/застарілу/);
 assert.throws(()=>s.acceptSkin(skin('bad'),{...basis,mask:'stale'}),/застарілу/);
 assert.throws(()=>s.acceptSkin({...skin('bad'),width:2},basis),/Некоректний/);
 assert.strictEqual(s.skinForSelected(),first);
 p.mask='external-change';assert.equal(s.skinForSelected(),null);
 assert.throws(()=>s.toggleSkin(),/Спершу/);
}
{
 const s=ready();store(s,'skin-mother');s.select(1);const boy=store(s,'skin-boy');s.select(0);
 s.editPerson(mask('mother-fixed'));assert.equal(s.skinForSelected(),null);assert.equal(s.skinVisible,false);
 assert.strictEqual(s.people()[1].skin,boy,'unmodified person keeps derived skin');
}
{
 const s=ready();store(s,'skin-mother');s.select(1);store(s,'skin-boy');s.select(0);
 const before=s.people().map(p=>({id:p.id,mask:p.mask}));
 s.editPeople({...mask('mother-fixed'),source_index:0,peer_masks:[null,mask('boy-fixed')]},before);
 assert(s.people().every(p=>!p.skin));assert.equal(s.skinVisible,false);
}
{
 const s=ready();store(s,'skin-mother');s.select(1);const boy=store(s,'skin-boy');s.select(0);
 s.previewAddition();assert.equal(s.skinVisible,false);assert(s.skinForSelected());
 s.applyAddition();assert.equal(s.skinForSelected(),null);assert.strictEqual(s.people()[1].skin,boy);
 store(s,'plus-skin');s.undoAddition();assert.equal(s.person().mask,'mother');assert.equal(s.skinForSelected(),null);
}
{
 const s=ready();store(s,'skin-mother');s.select(1);const boy=store(s,'skin-boy');s.select(0);
 s.removePerson();assert.strictEqual(s.skinForSelected(),boy);assert.equal(s.skinVisible,false);
 s.reset();assert.equal(s.skinVisible,false);assert.equal(s.skinForSelected(),null);
}
console.log('2.0.33 state: independent skin, ownership/settings unchanged, strict stale guards, lasso/transfer/add/undo invalidation OK');
