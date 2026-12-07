/* 2.0.16 timing helper: deterministic clock + privacy + failure/aggregate checks. */
const assert = require('assert');
let now = 100;
Object.defineProperty(global, 'performance', {value:{now:()=>now}, configurable:true});
const {createTrace} = require('../Retouch_Studio/local_engine/perf_trace.js');
(async () => {
  const logs=[];const trace=createTrace(line=>logs.push(line),'synthetic');
  await trace.measure('photoshop.fake',async()=>{now+=12;},{width:100,jpeg:'PRIVATE'});
  await assert.rejects(trace.measure('worker.failure',async()=>{now+=7;throw Error('PRIVATE');}));
  trace.record(undefined,1);
  trace.record('bad',NaN);
  trace.http('poll','response_parse',3,10);trace.http('poll','response_parse',2,20);
  trace.finish(false);
  const rows=logs.map(line=>JSON.parse(line.slice('[RS_PERF] '.length)));
  assert(rows.every(r=>r.v===require('../Retouch_Studio/local_engine/manifest.json').version),'timing version must match the installed panel');
  assert.strictEqual(rows.find(r=>r.stage==='photoshop.fake').ms,12);
  assert.strictEqual(rows.find(r=>r.stage==='worker.failure').failed,true);
  assert.deepStrictEqual(rows.filter(r=>r.stage==='http.poll.response_parse').map(r=>[r.ms,r.count,r.chars]),[[5,2,30]]);
  assert.strictEqual(rows.filter(r=>!r.stage).length,0);
  assert(!logs.join('\n').includes('PRIVATE'));
  assert.strictEqual(new Set(rows.map(r=>r.trace)).size,1);
  assert.strictEqual(rows.find(r=>r.stage==='operation_total').ms,19);
  // Logger failure must never break masks/UI.
  await createTrace(()=>{throw Error('logger unavailable');},'synthetic').measure('test',async()=>true);
  // Execute the actual capture callback from main.js with mocked Photoshop.
  const fs = require('fs'), vm = require('vm');
  const source = fs.readFileSync(require('path').join(__dirname,'../Retouch_Studio/local_engine/main.js'),'utf8');
  const start = source.indexOf('capture:async (docId, trace) => {');
  const end = source.indexOf('\n});\n$("findFacesButton")',start);
  assert(start>0 && end>start);
  const image={width:10,height:20,dispose(){now+=1;}};
  const context={perfClock:()=>now,ensureModal:async fn=>{now+=3;return fn();},
    getDocument:()=>({id:7,width:10,height:20}),
    imaging:{getPixels:async()=>{now+=5;return {imageData:image};},
      encodeImageData:async()=>{now+=7;return 'PRIVATE_PIXELS';}}};
  const capture=vm.runInNewContext('('+source.slice(start+'capture:'.length,end)+')',context);
  const captureLines=[], captureTrace=createTrace(line=>captureLines.push(line),'synthetic_capture');
  const captured=await capture(7,captureTrace);
  assert.strictEqual(captured.jpeg,'PRIVATE_PIXELS');
  const captureRows=captureLines.map(line=>JSON.parse(line.slice(10)));
  assert.strictEqual(captureRows.find(r=>r.stage==='photoshop.modal_wait').ms,3);
  assert.strictEqual(captureRows.find(r=>r.stage==='photoshop.getPixels').ms,5);
  assert.strictEqual(captureRows.find(r=>r.stage==='photoshop.encodeImageData').ms,7);
  assert.strictEqual(captureRows.find(r=>r.stage==='photoshop.capture_including_modal').ms,16);
  assert(!captureLines.join('\n').includes('PRIVATE_PIXELS'));
  console.log('2.0.16: numeric timing records, monotonic spans, failures, HTTP aggregates and no payload logging OK');
})().catch(e=>{console.error(e);process.exit(1);});
