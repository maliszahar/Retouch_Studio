/* Visible readout regression. DOM/CSS contracts, not actual Photoshop rendering. */
const assert=require('assert');
const fs=require('fs');
const vm=require('vm');
const {diagnosticReadout}=require('../Retouch_Studio/local_engine/workflow_panel.js');
const {WorkflowState}=require('../Retouch_Studio/local_engine/workflow_state.js');
const people=[{sam31_id:90},{sam31_id:30}];
const diagnostic={views:[{key:'boxes',legend:'Legacy very long duplicate text',overlay:'a'},
 {key:'contact_1',legend:'Contact legend',overlay:'b'}],note:'Snapshot note',
 box_experiment:{attempted:2,matched:1,rejected:1,failed:0,status:'complete',
 results:[{sam31_id:30,reason:'mapping'},{sam31_id:90,reason:'matched'}]}};
const text=diagnosticReadout(diagnostic,diagnostic.views[0],people);
assert(text.summary.includes('спроб 2; зіставлено 1; відхилено 1; збоїв 0'));
assert(text.summary.includes('Людина №2: неоднозначне зіставлення.'));
assert(text.summary.includes('Людина №1: зіставлено.'));
assert(!text.summary.includes('спроба 1'),'Prompt-local order must not be sold as person ID');
assert(text.summary.includes('НЕ застосовано'));
assert(!text.legend.includes('Legacy very long duplicate text'));
assert(text.legend.includes('Відсутній колір може означати'));
assert(diagnosticReadout(diagnostic,diagnostic.views[1],people).legend.includes('Contact legend'));
assert(diagnosticReadout({...diagnostic,box_experiment:{status:'skipped_single'}},null,people).summary.includes('пропущено'));
assert(diagnosticReadout({views:[],note:'old'},null,people).legend.includes('old'));
assert.deepStrictEqual(diagnosticReadout(null,null,people),{summary:'',legend:''});
const failed=JSON.parse(JSON.stringify(diagnostic));failed.box_experiment.results=[{sam31_id:90,reason:'out_of_memory'}];
assert(diagnosticReadout(failed,null,people).summary.includes('бракує пам’яті'));
assert(diagnosticReadout(failed,null,[]).summary.includes('поза фінальним списком'));
const panel=fs.readFileSync('Retouch_Studio/local_engine/workflow_panel.js','utf8');
const html=fs.readFileSync('Retouch_Studio/local_engine/index.html','utf8');
const css=fs.readFileSync('Retouch_Studio/local_engine/styles.css','utf8');
for(const id of ['workflowDiagnosticSummary','workflowDiagnosticLegend','workflowCoverage','workflowDiagnosticNotice']){
 const tag=html.match(new RegExp('<[^>]*id="'+id+'"[^>]*>'))[0];
 assert(tag.includes('workflow-readout'));assert(!tag.includes('class="hint"'));
}
assert(css.includes('.hint{display:none}'),'Do not unhide ALL legacy retouch hints');
assert(/\.workflow-readout\{display:block;position:relative;white-space:pre-wrap/.test(css));
// Exercise real render code. It must explicitly show populated readouts,
// update selected view, and clear stale text after a manual mask edit.
{
 const s=new WorkflowState('doc');s.setGeneral({mask:'general'});s.confirmGeneral();
 s.addVariant('SAM31',{people,diagnostics:diagnostic});s.diagnosticKey='boxes';
 const nodes=new Map();const $=id=>{if(!nodes.has(id))nodes.set(id,{textContent:'',style:{},children:[],appendChild(n){this.children.push(n);}});return nodes.get(id);};
 const ctx={hasVariant:true,s,$,people:s.people(),diagnosticReadout,
   show:(id,on)=>{$(id).style.display=on?'block':'none';},document:{createElement:()=>({})}};
 vm.createContext(ctx);
 const begin=panel.indexOf('    const diagnostic =');const end=panel.indexOf('    const review =',begin);
 const render=()=>vm.runInContext('{'+panel.slice(begin,end)+'}',ctx);
 render();
 assert.strictEqual($('workflowDiagnosticSummary').style.display,'block');
 assert($('workflowDiagnosticSummary').textContent.includes('Людина №1: зіставлено'));
 assert.strictEqual($('workflowDiagnosticLegend').style.display,'block');
 s.diagnosticKey='contact_1';render();assert($('workflowDiagnosticLegend').textContent.includes('Contact legend'));
 s.editPerson({mask:'edited'});render();
 assert.strictEqual($('workflowDiagnosticSummary').style.display,'none');
 assert.strictEqual($('workflowDiagnosticLegend').style.display,'none');
 assert.strictEqual($('workflowDiagnosticSummary').textContent,'');
}
assert(panel.includes('if (readout.summary) log("ПЕРЕВІРКА РАМОК: " + readout.summary)'));
console.log('2.0.26: visible non-hint readouts, final-number correspondence, reasons, explicit DOM display/reset and summary logging OK');
