/* Синтетичні тести логіки панелі 2.0.4 без Photoshop UXP. */
const assert = require("assert");
const fs = require("fs");
const path = require("path");

const ENGINE = path.join(__dirname, "../Retouch_Studio/local_engine");
const { WorkflowState, personMarkerPositions, markerHitsHead } = require(path.join(ENGINE, "workflow_state.js"));
const { createPeoplePanel, profilePreset } = require(path.join(ENGINE, "workflow_panel.js"));

// 1. Позиції цифр: над головою або збоку, ніколи на голові/обличчі.
{
  const photo = { left: 20, top: 20, width: 400, height: 500 };
  const vp = { w: 440, h: 540 };
  const people = [
    { head: { x: 0.15, y: 0.18, w: 0.16, h: 0.16 } },
    { head: { x: 0.45, y: 0.0, w: 0.35, h: 0.22 } }, // голова біля самого верху і широка
    { head: { x: 0.82, y: 0.20, w: 0.12, h: 0.14 } },
  ];
  const pos = personMarkerPositions(people, photo, vp, 26);
  assert.strictEqual(pos.length, 3);
  people.forEach((p, idx) => {
    const r = pos[idx];
    if (!r) { assert.strictEqual(p.head.y,0,"No safe space above a head at the upper edge"); return; }
    for (const other of people) {
      const b = {
        x: other.head.x * photo.width,
        y: other.head.y * photo.height,
        w: other.head.w * photo.width,
        h: other.head.h * photo.height,
      };
      const hit = r.x < b.x + b.w && r.x + r.w > b.x && r.y < b.y + b.h && r.y + r.h > b.y;
      assert(!hit, `Цифра ${idx + 1} не повинна лежати на голові`);
    }
  });
  assert.strictEqual(markerHitsHead({ x: 20 + 0.20 * 400, y: 20 + 0.22 * 500 }, people, photo, 26), true);
  assert.strictEqual(markerHitsHead({ x: 20 + 0.20 * 400, y: 20 + 0.05 * 500 }, people, photo, 26), false);
}

// 2. Етап В (одна людина) та випадок, коли автоматична кількість помилилася (додано 2-гу людину).
{
  const s = new WorkflowState(101);
  s.setGeneral({ mask: "GEN_FULL", overlay: "GEN_OV", width: 100, height: 100, empty: false });
  s.confirmGeneral();
  s.addVariant("M", {
    people: [{ mask: "M1_COARSE", overlay: "M1_OV", width: 100, height: 100, empty: false, head: { x: 0.3, y: 0.2, w: 0.2, h: 0.2 } }],
  });
  assert.strictEqual(s.displayMask().mask, "M1_COARSE");
  s.addPerson({ mask: "MANUAL_P2", overlay: "P2_OV", width: 100, height: 100, empty: false, head: { x: 0.7, y: 0.3, w: 0.15, h: 0.15 } });
  assert.strictEqual(s.people().length, 2);
  assert.strictEqual(s.people()[0].mask, "M1_COARSE");
  assert.deepStrictEqual(s.people()[1].head, { x: 0.7, y: 0.3, w: 0.15, h: 0.15 });

  const single = new WorkflowState(102);
  single.setGeneral({ mask: "GEN_VERIFIED", overlay: "GEN_OV", width: 100, height: 100, empty: false });
  single.confirmGeneral();
  single.addVariant("M", {
    people: [{ mask: "M_ONLY", overlay: "M_OV", width: 100, height: 100, empty: false, head: { x: 0.4, y: 0.2, w: 0.2, h: 0.2 } }],
  });
  single.select(0);
  single.setProfile("woman");
  single.confirmPerson();
  assert.strictEqual(single.phase, "retouch");
  assert.strictEqual(single.person().mask, "GEN_VERIFIED");
}

// 3. canRetouch: ретуш можливий, якщо обранна людина підтверджена з профілем
//    (або на фото одна людина).
{
  const s = new WorkflowState(103);
  s.setGeneral({ mask: "G", overlay: "GO", width: 10, height: 10, empty: false });
  s.confirmGeneral();
  s.addVariant("M", {
    people: [{ mask: "P1", overlay: "O1", width: 10, height: 10, empty: false, maskCoverage:{cols:1,rows:1,width:400,height:500,cells:["0"]}, head: { x: 0.1, y: 0.1, w: 0.2, h: 0.2 } },
             { mask: "P2", overlay: "O2", width: 10, height: 10, empty: false, head: { x: 0.6, y: 0.1, w: 0.2, h: 0.2 } }],
  });
  assert.strictEqual(s.canRetouch(), false);
  s.select(0);
  assert.strictEqual(s.canRetouch(), false);
  s.setProfile("woman");
  assert.strictEqual(s.canRetouch(), false); // ще не підтверджено
  s.confirmPerson();
  assert.strictEqual(s.canRetouch(), true);
}

// 4. Повний інтерактивний цикл панелі для 4 людей, RTMDet M ↔ X без змішування й без втрати правок,
//    ручні профілі з пресетами й ручною зміною повзунків, та перемикання видимості маски.
(async () => {
  class FakeClassList {
    constructor() { this.set = new Set(); }
    toggle(c, on) { if (on === undefined) on = !this.set.has(c); if (on) this.set.add(c); else this.set.delete(c); }
    contains(c) { return this.set.has(c); }
  }
  class FakeEl {
    constructor(id) {
      this.id = id;
      this.style = { display: "block" };
      this.children = [];
      this.events = {};
      this.textContent = "";
      this.value = "unknown";
      this.disabled = false;
      this.attrs = {};
      this.classList = new FakeClassList();
    }
    setAttribute(k,v) { this.attrs[k]=v; }
    removeChild(child) { this.children=this.children.filter(e=>e!==child);child.parentNode=null; }
    addEventListener(type, fn) { (this.events[type] = this.events[type] || []).push(fn); }
    trigger(type, ev = {}) { for (const fn of (this.events[type] || [])) fn({type,target:this,stopPropagation(){},...ev}); }
    appendChild(child) { this.children.push(child); child.parentNode=this; return child; }
    getAttribute(k) { return this.attrs[k] || null; }
    removeAttribute(k) { delete this.attrs[k]; }
    set parentNode(v) { this._parent = v; }
    get parentNode() { return this._parent || null; }
    replaceChild(next, old) {
      const idx = this.children.indexOf(old);
      if (idx >= 0) { this.children[idx] = next; next._parent = this; }
    }
    set src(v) { this.attrs.src = v; }
    get src() { return this.attrs.src; }
  }

  const ids = [
    "peopleWorkflow", "workflowStatus", "stepsPill", "workflowResume", "workflowReset", "workflowCancelReset",
    "workflowReview", "workflowCoverage", "workflowSeparate", "workflowEdit", "workflowConfirm", "workflowSecond", "workflowModels",
    "workflowChooseM", "workflowChooseX", "workflowPeople", "workflowAdd", "workflowRemove",
    "workflowMove", "workflowBack", "workflowOverlay", "workflowMarkers",
    "workflowAdditionInfo", "workflowPreviewAddition", "workflowApplyAddition", "workflowUndoAddition",
    "previewMaskButton", "findFacesButton", "subjectGroup", "subjectSelect", "subjectInfo",
    "presetSelect", "cutoutLayerButton",
  ];
  const els = {};
  ids.forEach(id => { els[id] = new FakeEl(id); });
  // Батьківський «фрейм» для overlay: імітує replaceChild, щоб відпрацювався
  // шлях перестворення тегу (той, що працює в реальному UXP).
  const frameEl = new FakeEl("frame");
  els.workflowOverlay.parentNode = frameEl;
  frameEl.appendChild(els.workflowOverlay);
  // Пошук поточного overlay в дереві (як getElementById після перестворення).
  const overlayEl = () => frameEl.children.find(c => c.id === "workflowOverlay");
  const sliderState = { smoothingOut: 35, textureOut: 90, molesOut: 0, rednessOut: 0 };
  const sliderInput = new FakeEl("smoothingSlider");

  global.document = {
    createElement: tag => new FakeEl(tag),
    querySelectorAll: sel => sel === ".setting-slider" ? [sliderInput] : [],
  };

  let nextJob = 1;
  const jobs = new Map();
  let failNextInstances = false;

  global.fetch = async (url, opts) => {
    const body = JSON.parse(opts.body);
    if (url.endsWith("/workflow/photo_status")) return {ok:true,text:async()=>JSON.stringify({ok:true,complete:true})};
    if (url.endsWith("/workflow/release")) return {ok:true,text:async()=>JSON.stringify({ok:true})};
    if (url.endsWith("/workflow/photo_chunk")) {
      return { ok: true, text: async () => JSON.stringify({ ok: true, complete: true }) };
    }
    if (url.endsWith("/workflow/start")) {
      const id = "job_" + (nextJob++);
      if (body.op === "foreground") {
        jobs.set(id, { state: "done", result: { mask: "BIREF", maskCoverage:{cols:1,rows:1,width:400,height:500,cells:["0"]}, overlay: "OV_BIREF", width: 400, height: 500, empty: false } });
      } else if (body.op === "sam31" && failNextInstances) {
        failNextInstances = false;
        jobs.set(id, { state: "error", error: "Модель тимчасово недоступна" });
      } else if (body.op === "sam31") {
        jobs.set(id, {
          state: "done",
          result: {
            model: "SAM31",
            additions:[{sam31_id:10,added_pixels:25,overlay:"RED_ADDITION",person:{
              mask:"M_P1_PLUS",overlay:"OV_M_1_PLUS",width:400,height:500,empty:false,
              maskCoverage:{cols:1,rows:1,width:400,height:500,cells:["0"]}},
              review:{unassigned_pixels:0,overlap_pixels:0,overlay:"REVIEW_PLUS"}}],
            review: {unassigned_pixels:3, overlap_pixels:2, restored_pixels:10, contact_attempted:2, contact_accepted:1, contact_changed_pixels:36, overlay:"DIAGNOSTIC_RED_YELLOW"},
            people: [0.1, 0.3, 0.55, 0.8].map((x, idx) => ({
              sam31_id:idx+10, mask: `M_P${idx + 1}`, overlay: `OV_M_${idx + 1}`, width: 400, height: 500, empty: false,
              maskCoverage:{cols:1,rows:1,width:400,height:500,cells:["0"]}, head: { x, y: 0.15, w: 0.12, h: 0.14 },
            })),
          },
        });
      } else if (body.op === "edit") {
        jobs.set(id, {
          state: "done",
          result: {
            cancelled: false,
            ...(body.people_masks ? {source_index:body.selected,peer_masks:body.people_masks.map(()=>null)} : {}),
            mask: body.limit ? "PERSON_FIXED" : "BIREF_FIXED",
            overlay: body.limit ? "OV_PERSON_FIXED" : "OV_BIREF_FIXED",
            width: 400, height: 500, empty: false,
            maskCoverage:{cols:1,rows:1,width:400,height:500,cells:["0"]}, head: { x: 0.1, y: 0.15, w: 0.12, h: 0.14 },
          },
        });
      }
      return { ok: true, text: async () => JSON.stringify({ ok: true, job_id: id }) };
    }
    if (url.endsWith("/workflow/poll")) {
      return { ok: true, text: async () => JSON.stringify({ ok: true, timings:[{stage:"worker.synthetic",ms:5,jpeg:"PRIVATE_PAYLOAD"}], ...jobs.get(body.job_id) }) };
    }
    throw new Error("Unexpected URL " + url);
  };

  const toasts = [];
  const timingJournal = [];
  const currentDoc = { id: 7 };
  const panel = createPeoplePanel({
    // Динамічне виглядання за id, як document.getElementById: після replaceChild
    // новий елемент з ідентифікатором workflowOverlay знаходиться в дереві.
    $: id => {
      const found = frameEl.children.find(c => c.id === id);
      if (found) return found;
      return els[id];
    },
    doc: () => currentDoc,
    clear: el => { el.children = []; },
    notify: msg => toasts.push(msg),
    log: line => timingJournal.push(line),
    rect: () => ({ left: 10, top: 10, width: 400, height: 500 }),
    viewport: () => ({ w: 420, h: 520 }),
    capture: async () => ({ jpeg: "FAKE_JPEG", width: 400, height: 500 }),
    ready: async () => {},
    endpoint: () => "http://127.0.0.1:8765",
    snapshot: () => ({ sliders: { ...sliderState }, mix: 100, zones: {} }),
    restore: snap => { Object.assign(sliderState, snap.sliders); },
    timeout: p => p,
  });

  const tick = () => new Promise(r => setTimeout(r, 15));

  // Крок А: Загальна маска BiRefNet (авто-пошук) — створює маску, але людей ще не розділено.
  panel.sync(); await tick(); await tick(); await tick(); await tick();
  assert.strictEqual(overlayEl().src, "data:image/png;base64,OV_BIREF");
  assert.strictEqual(overlayEl().style.display, "block");
  assert.strictEqual(els.findFacesButton.disabled, true);
  // Без розділення — цифри не видні.
  panel.showMarkers();
  assert.strictEqual(els.workflowMarkers.children.length, 0);

  // Крок Б: Разділити людей — RTMDet M знаходить окремих людей.
  els.workflowSeparate.trigger("click"); await tick(); await tick(); await tick(); await tick();
  // Цифри з'являються лише по зміні масштабу — викличемо showMarkers.
  panel.showMarkers();
  assert.strictEqual(els.workflowMarkers.children.length, 4);

  // Review visualization is separate from the person's mask; selection exits it.
  els.workflowReview.trigger("click"); await tick();
  assert.strictEqual(overlayEl().src,"data:image/png;base64,DIAGNOSTIC_RED_YELLOW");
  assert.strictEqual(panel.getState().person().mask,"M_P1");
  assert(els.workflowCoverage.textContent.includes("10"));
  assert(els.workflowCoverage.textContent.includes("SAM-контакт: перевірено 2, прийнято 1; змінено 36"));
  els.workflowMarkers.children[1].trigger("click");
  assert.strictEqual(overlayEl().src,"data:image/png;base64,OV_M_2");
  assert.strictEqual(panel.getState().reviewVisible,false);
  els.workflowMarkers.children[0].trigger("click");

  // Перевірка постійної видимості маски до повторного натискання кнопки.
  panel.toggleMask();
  assert.strictEqual(overlayEl().style.display, "none");
  panel.toggleMask();
  assert.strictEqual(overlayEl().style.display, "block");

  // 2.0.27: real button wiring must preview without applying, then allow
  // explicit acceptance and restore exactly the previous working mask on undo.
  const otherMask = panel.getState().people()[1].mask;
  els.workflowPreviewAddition.trigger("click"); await tick();
  assert.strictEqual(overlayEl().src,"data:image/png;base64,RED_ADDITION");
  assert.strictEqual(panel.getState().person().mask,"M_P1");
  els.workflowApplyAddition.trigger("click"); await tick();
  assert.strictEqual(overlayEl().src,"data:image/png;base64,OV_M_1_PLUS");
  assert.strictEqual(panel.getState().person().mask,"M_P1_PLUS");
  assert.strictEqual(panel.getState().people()[1].mask,otherMask);
  els.workflowUndoAddition.trigger("click"); await tick();
  assert.strictEqual(overlayEl().src,"data:image/png;base64,OV_M_1");
  assert.strictEqual(panel.getState().person().mask,"M_P1");
  assert.strictEqual(panel.getState().people()[1].mask,otherMask);

  // Виправити загальну маску у ласо (фаза auto — з'являється кнопка «Виправити маску»).
  // Після розділення displayMask повертає маску людини, а не загальну — перевіряємо overlay людини.
  els.workflowEdit.trigger("click"); await tick();
  assert.strictEqual(overlayEl().src, "data:image/png;base64,OV_PERSON_FIXED");

  // Після розділення цифри залишаються видними (не зникають за 5 секунд).
  assert.strictEqual(els.workflowMarkers.children.length, 4);

  // Клик по цифрі вибирає людину 1 (фаза select) — з'являється список людей.
  els.workflowMarkers.children[0].trigger("click");
  assert.strictEqual(els.workflowPeople.children.length, 4);
  // Виправляємо чужі пальці у ласо.
  els.workflowEdit.trigger("click"); await tick();
  assert.strictEqual(overlayEl().src, "data:image/png;base64,OV_PERSON_FIXED");

  // Без вибору профілю підтвердження людини не пропускає далі.
  els.workflowConfirm.trigger("click"); await tick();
  assert(toasts.some(t => t.includes("профіль")));

  // Обираємо «Жінка» → пресет (smoothing 35, texture 90, moles 0), потім вручну міняємо redness на 22.
  els.subjectSelect.trigger("change", { target: { value: "woman" } });
  assert.strictEqual(sliderState.smoothingOut, 35);
  assert.strictEqual(sliderState.molesOut, 0);
  sliderState.rednessOut = 22;
  sliderInput.trigger("input");
  els.workflowConfirm.trigger("click"); await tick();
  assert(els.workflowPeople.children[0].textContent.includes("✓"));

  // Переходимо до людини 3 із 4, обираємо «Дитина» (smoothing 15, texture 95).
  els.workflowMarkers.children[2].trigger("click");
  els.subjectSelect.trigger("change", { target: { value: "child" } });
  assert.strictEqual(sliderState.smoothingOut, 15);
  assert.strictEqual(sliderState.textureOut, 95);
  assert.strictEqual(sliderState.rednessOut, 0);

  // Повертаємося до людини 1 — її ручна правка redness=22 збережена!
  els.workflowMarkers.children[0].trigger("click");
  assert.strictEqual(sliderState.rednessOut, 22);

  // Removed model switches cannot launch RTMDet or destroy SAM edits/settings.
  assert.strictEqual((els.workflowSecond.events.click || []).length, 0);
  assert.strictEqual((els.workflowChooseM.events.click || []).length, 0);
  assert.strictEqual((els.workflowChooseX.events.click || []).length, 0);
  assert.strictEqual(panel.getState().model, "SAM31");
  assert.strictEqual(overlayEl().src, "data:image/png;base64,OV_PERSON_FIXED");
  assert.strictEqual(sliderState.rednessOut, 22);
  assert(els.workflowPeople.children[0].textContent.includes("✓"));

  // Скидання сеансу вимагає повторного підтвердження, не стирає з першого кліку.
  els.workflowReset.trigger("click"); await tick();
  assert.strictEqual(els.workflowCancelReset.style.display, "block");
  els.workflowCancelReset.trigger("click");
  assert.strictEqual(overlayEl().src, "data:image/png;base64,OV_PERSON_FIXED");

  // 5. Explicit Cancel waits for native cancellation before clearing masks.
  await panel.resetAll();
  assert.strictEqual(panel.getState().general, null);
  assert.strictEqual(panel.getState().people().length, 0);

  const perfRows = timingJournal.filter(line => line.startsWith("[RS_PERF] ")).map(line => JSON.parse(line.slice(10)));
  ["capture_total", "upload_photo_total", "worker.synthetic", "ui_apply_result_dom", "operation_total", "http.poll.response_parse"].forEach(stage => {
    assert(perfRows.some(row => row.stage === stage), "Missing timing " + stage);
  });
  assert(!timingJournal.filter(line => line.startsWith("[RS_PERF]")).join("\n").includes("PRIVATE_PAYLOAD"));

  // 6. Перевірка CSS/HTML інваріантів UXP і версій.
  const css = fs.readFileSync(path.join(ENGINE, "styles.css"), "utf8");
  const mainJs = fs.readFileSync(path.join(ENGINE, "main.js"), "utf8");
  const manifest = JSON.parse(fs.readFileSync(path.join(ENGINE, "manifest.json"), "utf8"));
  const cssNoComments = css.replace(/\/\*[\s\S]*?\*\//g, "");
  assert(!cssNoComments.includes(":not("), "UXP не підтримує :not()");
  assert.match(manifest.version, /^2\.0\.\d+$/);
  assert(mainJs.includes(`const BUILD_VERSION = "${manifest.version}";`));
  assert(mainJs.includes("await peoplePanel.retouchSelected()"));
  assert(mainJs.includes("createRetouchController"));
  assert(mainJs.includes("Ctrl+-") || mainJs.includes("ctrlKey")); // зум Ctrl+-/Ctrl+.

  console.log("OK: SAM31 panel route, four markers, lasso, profiles, settings, reset and removed RTMDet switches");
})().catch(err => {
  console.error(err);
  process.exit(1);
});
