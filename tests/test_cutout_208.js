/* Цільові перевірки нової операції 2.0.8 з імітацією Photoshop, не GUI-тест. */
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");
const main = fs.readFileSync("Retouch_Studio/local_engine/main.js", "utf8");
const start = main.indexOf("async function createSelectedPersonLayer(");
const end = main.indexOf("/* ---------- Тестова копія документа", start);
const cutout = main.slice(start, end);

function fixture({shift = false, badHeader = false, sourceAlpha = false, failWrite = false} = {}) {
  let writes = [], disposed = 0, deleted = 0, created = 0;
  const doc = {id: 8, width: 2, height: 2};
  const buffer = new ArrayBuffer(12);
  const header = new DataView(buffer);
  header.setUint32(0, badHeader ? 3 : 2, true); header.setUint32(4, 2, true);
  new Uint8Array(buffer, 8).set([255, 0, 128, 255]);
  const pixels = sourceAlpha
    ? [10,20,30,128, 40,50,60,255, 70,80,90,128, 100,110,120,255]
    : [10,20,30, 40,50,60, 70,80,90, 100,110,120];
  const context = {
    Uint8Array, DataView, Number, Math, retouchBusy:false,
    getDocument: () => doc,
    engineUrl: "http://engine.invalid",
    fetch: async () => ({ok:true, arrayBuffer:async () => buffer}),
    withTimeout: p => p,
    ensureModal: fn => fn(),
    createPixelLayer: async () => { created++; return {id:77, delete:async () => {deleted++;}}; },
    diag: () => {}, setWorkspaceActivity: () => {},
    imaging: {
      getPixels: async () => ({sourceBounds:{left:shift ? 11 : 10, top:20}, imageData:{
        width:2, height:2, components:sourceAlpha ? 4 : 3, colorProfile:"test profile",
        getData:async () => Uint8Array.from(pixels), dispose:() => {disposed++;}
      }}),
      createImageDataFromBuffer: async (bytes, options) => ({bytes, options, dispose:() => {disposed++;}}),
      putPixels: async value => { if (failWrite) throw new Error("write failed"); writes.push(value); }
    }
  };
  vm.createContext(context); vm.runInContext(cutout, context);
  const session = {docId:8, width:2, height:2, documentWidth:2, documentHeight:2, sourceBounds:{left:10, top:20}};
  const person = {width:2, height:2, mask:"PNG mask, never overlay", overlay:"GREEN MUST NOT BE READ"};
  return {run:() => context.createSelectedPersonLayer(session, person, 1),
    result:() => ({writes, disposed, deleted, created}), person};
}

(async () => {
  const rgb = fixture(); await rgb.run();
  const value = rgb.result();
  assert.strictEqual(value.created, 1);
  assert.strictEqual(value.writes.length, 1);
  const layer = value.writes[0];
  assert.strictEqual(layer.layerID, 77);
  assert.strictEqual(layer.replace, false);
  assert.strictEqual(layer.targetBounds.left, 10);
  assert.strictEqual(layer.targetBounds.top, 20);
  assert.deepStrictEqual(Array.from(layer.imageData.bytes), [10,20,30,255, 40,50,60,0, 70,80,90,128, 100,110,120,255]);
  assert.strictEqual(layer.imageData.options.colorProfile, "test profile");
  assert.strictEqual(value.disposed, 2);

  const rgba = fixture({sourceAlpha:true}); await rgba.run();
  assert.deepStrictEqual(Array.from(rgba.result().writes[0].imageData.bytes).filter((_, i) => i % 4 === 3), [128,0,64,255]);

  const bad = fixture({badHeader:true});
  await assert.rejects(bad.run(), /інший розмір/);
  assert.strictEqual(bad.result().created, 0);

  const shifted = fixture({shift:true});
  await assert.rejects(shifted.run(), /геометрію/);
  assert.strictEqual(shifted.result().writes.length, 0);
  assert.strictEqual(shifted.result().deleted, 1);

  const failed = fixture({failWrite:true});
  await assert.rejects(failed.run(), /write failed/);
  assert.strictEqual(failed.result().deleted, 1);
  assert.strictEqual(failed.result().disposed, 2);

  // HTTP 200 сам по собі не вмикає зелений стан; потрібні ready + сумісна збірка.
  const healthStart = main.indexOf("async function probeEngineInner(");
  const healthEnd = main.indexOf("function checkLocalEngine()", healthStart);
  for (const [ready, build, expected] of [[false,"2.0.8",false], [true,"2.0.7",false], [true,"2.0.8",true]]) {
    const context = {ENGINE_URLS:["engine"], COMPATIBLE_ENGINE_BUILDS:["2.0.8"], BUILD_VERSION:"2.0.8",
      tryEngineUrl:async () => ({ok:true, ready, engineBuild:build}),
      engineBuild:null, engineDevice:null, engineFailStreak:0, lastEngineState:null,
      localEngineReady:false, buildMismatchToasted:false, engineStartupText:"",
      engineRecovery:new (require('../Retouch_Studio/local_engine/engine_connection.js').EngineConnection)(),
      updateEngineUi:() => {}, diag:() => {}, toast:() => {}};
    vm.createContext(context); vm.runInContext(main.slice(healthStart, healthEnd), context);
    await context.probeEngineInner(false);
    assert.strictEqual(context.localEngineReady, expected);
  }
  const panel = fs.readFileSync("Retouch_Studio/local_engine/workflow_panel.js", "utf8");
  assert(!panel.includes("markerTimer"));
  assert(panel.includes('b.className = "person-marker"'));
  assert(panel.includes('b = document.createElement("div")')); // 2.0.14: no native gray background
  console.log("2.0.8 targeted contracts: cutout RGB/alpha, new layer, rollback, geometry, startup readiness, permanent markers OK");
})().catch(error => { console.error(error); process.exitCode = 1; });
