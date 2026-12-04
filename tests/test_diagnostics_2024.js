/* State/UI contracts, not a real Photoshop/UXP test. */
const assert=require('assert');
const fs=require('fs');
const {WorkflowState}=require('../Retouch_Studio/local_engine/workflow_state.js');
const {diagnosticReadout}=require('../Retouch_Studio/local_engine/workflow_panel.js');
const diagnostic={views:[{key:'changed',overlay:'map',legend:'test'}],note:'snapshot'};
function ready(){
  const s=new WorkflowState('doc');s.setGeneral({mask:'general'});s.confirmGeneral();
  s.addVariant('SAM31',{people:[{mask:'one',head:{x:.1}},{mask:'two',head:{x:.7}}],diagnostics:diagnostic});
  return s;
}
{
  const s=ready();assert.strictEqual(s.variant().diagnostics,diagnostic);
  const masks=s.people().map(p=>p.mask);
  s.diagnosticKey='changed';s.select(1);assert.strictEqual(s.diagnosticKey,'');
  assert.deepStrictEqual(s.people().map(p=>p.mask),masks);
  s.diagnosticKey='changed';s.editPerson({mask:'edited'});
  assert.strictEqual(s.variant().diagnostics,null,'Never show a stale diagnostic after manual editing');
  assert.strictEqual(s.diagnosticKey,'');
}
for(const mutate of [s=>s.addPerson({mask:'new'}),s=>s.removePerson()]){
 const s=ready();s.diagnosticKey='changed';mutate(s);
 assert.strictEqual(s.variant().diagnostics,null);assert.strictEqual(s.diagnosticKey,'');
}
{const s=ready();s.diagnosticKey='changed';s.reset();assert.strictEqual(s.diagnosticKey,'');assert.strictEqual(s.variant(),undefined);}
const html=fs.readFileSync('Retouch_Studio/local_engine/index.html','utf8');
const panel=fs.readFileSync('Retouch_Studio/local_engine/workflow_panel.js','utf8');
assert(html.includes('id="workflowDiagnosticStage"'));
assert(panel.includes('diagnostics:true, box_experiment:true'));
assert(panel.includes('sam31.phase_boxes'));
assert(html.includes('не замінюючи основних масок'));
assert(panel.includes('diagnosticView || (s.reviewVisible'));
// Layer creation still uses person mask, never the diagnostic overlay.
assert(panel.includes('await api.cutout(s, person,'));
assert(!panel.includes('api.cutout(s, diagnostic'));
const main=fs.readFileSync('Retouch_Studio/local_engine/main.js','utf8');
assert(main.includes('const COMPATIBLE_ENGINE_BUILDS = ["2.0.26", "2.0.25"];'));
console.log('2.0.24: diagnostic state, edit invalidation, reset, UI wiring and mask-only cutout contracts OK');
// Exercise the actual panel select() fast path: clicking the SAME number must
// leave diagnostics and restore the person's mask, not silently return early.
{
 const vm=require('vm'),s=ready();s.select(0);s.diagnosticKey='changed';let renders=0;
 const ctx={busy:false,pendingJob:null,state:()=>s,log(){},notify(){},saveSettings(){},
   render(){renders++;},syncSlidersForPerson(){}};
 vm.createContext(ctx);
 vm.runInContext(panel.slice(panel.indexOf('  function select(i)'),panel.indexOf('  function bind(id,')),ctx);
 assert.strictEqual(ctx.select(0),true);assert.strictEqual(s.diagnosticKey,'');assert.strictEqual(renders,1);
 assert.strictEqual(ctx.select(0),true);assert.strictEqual(renders,1,'Normal repeat selection remains deduplicated');
}
// Execute actual selector rendering with a small DOM mock, including clearing
// the old overlay selection after editing and after selecting a person.
{
 const vm=require('vm'),s=ready();s.diagnosticKey='changed';
 const nodes=new Map();const $=id=>{if(!nodes.has(id))nodes.set(id,{textContent:'',style:{},children:[],appendChild(n){this.children.push(n);}});return nodes.get(id);};
 const ctx={hasVariant:true,s,$,people:s.people(),diagnosticReadout,show:(id,on)=>{$(id).style.display=on?'block':'none';},
   document:{createElement:()=>({})}};
 vm.createContext(ctx);
 const begin=panel.indexOf('    const diagnostic =');const end=panel.indexOf('    const review =',begin);
 const source=panel.slice(begin,end);
 vm.runInContext('{'+source+'}',ctx);
 assert.strictEqual($('workflowDiagnosticStage').value,'changed');
 assert.strictEqual($('workflowDiagnosticStage').children.length,2);
 assert($('workflowDiagnosticLegend').textContent.includes('snapshot'));
 s.select(0);vm.runInContext('{'+source+'}',ctx);assert.strictEqual($('workflowDiagnosticStage').value,'');
 s.editPerson({mask:'edited'});vm.runInContext('{'+source+'}',ctx);
 assert.strictEqual($('workflowDiagnostics').style.display,'none');
}
