/* 2.0.17 SAM state invariants; synthetic, no Photoshop or model inference. */
const assert=require('assert'),fs=require('fs'),path=require('path');
const root=path.join(__dirname,'../Retouch_Studio/local_engine');
const {WorkflowState}=require(path.join(root,'workflow_state.js'));
const general={mask:'GENERAL_MAY_CONTAIN_TWO_PEOPLE',overlay:'GENERAL_GREEN',empty:false,width:200,height:100};
const one={mask:'SAM_ONE',overlay:'SAM_ONE_GREEN',empty:false,width:200,height:100,head:{x:.2,y:.2,w:.1,h:.1}};
const s=new WorkflowState(1);
assert.strictEqual(s.model,'SAM31');
s.setGeneral(general);s.confirmGeneral();
s.addVariant('SAM31',{people:[one],review:{unassigned_pixels:100,overlap_pixels:0}});
s.select(0);s.setProfile('woman');s.person().settings={sliders:{rednessOut:22}};s.confirmPerson();
assert.strictEqual(s.person().mask,'SAM_ONE','one detection must not become general mask');
assert.strictEqual(s.variant().review.unassigned_pixels,100);
s.editPerson({...one,mask:'EDITED_BY_LASSO',review:{unassigned_pixels:70,overlap_pixels:0}});
assert.strictEqual(s.variant().review.unassigned_pixels,70);
s.addPerson({...one,mask:'MANUAL_SECOND'});
assert.strictEqual(s.people()[0].mask,'EDITED_BY_LASSO','adding a person must not restore an old raw mask');
assert.strictEqual(s.people()[0].settings.sliders.rednessOut,22);
assert.strictEqual(s.variant().review,null,'membership changes invalidate coverage counts');
s.removePerson();s.select(0);s.setProfile('woman');s.confirmPerson();
assert.strictEqual(s.person().mask,'EDITED_BY_LASSO');
assert.throws(()=>s.addVariant('SAM31',{people:[]}),/вже збережено/);
assert.throws(()=>s.updateGeneral(general),/похідні/);
const html=fs.readFileSync(path.join(root,'index.html'),'utf8');
for(const id of ['workflowSecond','workflowChooseM','workflowChooseX','workflowModels']){
  assert(!html.includes('id="'+id+'"'),'obsolete model UI '+id);
}
assert(html.includes('SAM 3.1 · розділити людей (до 4)'));
assert(html.includes('BiRefNet · загальна маска'));
const panel=fs.readFileSync(path.join(root,'workflow_panel.js'),'utf8');
assert(panel.includes('job("sam31"'));
assert(!panel.includes('job("instances"'));
assert(panel.includes('other_masks:s.people().filter'));
s.reset();assert.strictEqual(s.model,'SAM31');assert.deepStrictEqual(s.variants,{});
console.log('2.0.17: SAM mask not general, lasso/settings preserved, membership coverage invalidation and two model actions OK');
