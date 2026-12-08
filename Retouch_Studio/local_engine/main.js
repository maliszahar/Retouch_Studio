const { app, core, imaging } = require("photoshop");
const {clock:perfClock, createTrace:makePerfTrace} = require("./perf_trace.js");
const $ = (id) => document.getElementById(id);
const dialog = $("workspace");
const frameEl = document.querySelector(".image-frame");
require("./collapsible_ui.js").initCollapsibles(document);

/* ---------- Модальна область (вимога Photoshop UXP) ----------
   imaging.* і batchPlay-зміни дозволені ЛИШЕ всередині executeAsModal.
   Раніше UI жив у модальному діалозі — він сам давав модальність; тепер
   UI живе в панелі, тож обгортаємо самі. Функція вкладено-безпечна:
   якщо модальність уже активна (rsModalDepth > 0), просто виконуємо fn. */
let rsModalDepth = 0;
async function ensureModal(fn, commandName) {
  if (rsModalDepth > 0) return fn();
  return core.executeAsModal(async () => {
    rsModalDepth++;
    try { return await fn(); }
    finally { rsModalDepth--; }
  }, { commandName: commandName || "Retouch Studio" });
}


let currentDocument = null;
let previewImage = null;          // {width, height} джерела прев’ю
/* НОМЕР ЗБІРКИ: виден у заголовку вікна і в чіпі рушія — щоб завжди було
   видно, яка збірка встановлена (легко перевірити перед відкатом на стару). */
const BUILD_VERSION = "2.0.39";
let peoplePanel = null;
let previewDocId = null;
// Новий протокол масок потребує відповідного рушія.
// 2.0.39 requires native additions plus the isolated retouch-stage protocol.
// Do not silently send native retouch jobs to an older engine.
const COMPATIBLE_ENGINE_BUILDS = ["2.0.39"];
let originalPreviewURI = null;    // dataURI/BlobURL оригіналу (ДО ретуші)
let retouchedPreviewURI = null;   // dataURI композита з шарами ретуші (ПІСЛЯ)
let previewIsRetouched = false;   // що зараз показано у вікні плагіна
let localEngineReady = false;
let healthCheckInFlight = null;
let engineLaunchInFlight = false;
const engineRecovery = new (require("./engine_connection.js").EngineConnection)();
const engineActivation = new (require("./engine_connection.js").PanelEngineActivation)({
  connection: engineRecovery, probe: () => probeEngine(false),
  launch: () => startEngineFromPanel(),
  onError: error => diag("ЗАПУСК ПРИ ВІДКРИТТІ: " + errorText(error))
});
function activatePanelEngine(fromHost = false) {
  if (!fromHost && document.visibilityState === "hidden") return;
  return engineActivation.show();
}
let engineStartupText = "Перевіряю рушій…";
let engineHttpReachable = false;
let engineStartupError = null;
const workspaceActivities = new Map([["engine", "Перевіряю рушій…"]]);
// Опитування сервера не повинно стирати назву поточної операції з маскою.
function setWorkspaceActivity(source, text) {
  if (text) workspaceActivities.set(source, text); else workspaceActivities.delete(source);
  const label = $("workspaceActivityText");
  if (label) label.textContent = workspaceActivities.get("workflow") || workspaceActivities.get("preview") || workspaceActivities.get("engine") || "";
}
let detectedFaces = [];
let detectedDocId = null;         // у якому документі знайдено обличчя
let subjectOverrides = {};       // ручний профіль незалежно для кожної людини
let retouchBusy = false;
let processedFaceKeys = new Set(); // захист від повторного накладання в цій сесії
let selectedFaces = new Set();    // індекси вибраних рамок (порожньо = усі)
let lastRetouchLayers = [];       // шари результату — для «До / Після»
let compareHidden = false;
let lastSkinRef = null;           // еталон кольору шкіри від рушія (для зон)
let personToken = null;           // токен маски СИЛУЕТУ ЛЮДИНИ від рушія 0.10.0+ (шкіра лише всередині людини)
let personModel = null;           // яка модель дала силует (birefnet_portrait / bria-rmbg-2.0)

/* ---------- Ефекти ретуші v1.0.0-beta: кожен повзунок = свій шар ---------- */
let effectLayerIdMap = {};        // id ефекту -> id шару Photoshop (для живих повзунців)
let effectLayersFaceKey = null;  // повзунки не повинні змінювати іншу людину
let effectLayersDocId = null;     // 1.6.8 (п.2.1): карта дійсна ЛИШЕ для цього документа
let effectLayerAmount = {};       // 1.6.8 (п.2.2): сила, з якою рушій УЖЕ побудував кожен шар
const RETOUCH_DEFAULTS = { smoothing:35, wrinkles:0, blemish:0, moles:0, redness:0, dodge:0, burn:0, texture:90, sharp:0, eyes:0, eyeGlow:0, teeth:0, mattify:0, volume:0, chin:0 };   // усе в нулі, тюнинг по одному; texture=90 — захист текстури
const EFFECT_DEFS = [
  /* 1.6.8 (п.2.5): порядок = стек шарів ЗНИЗУ ВГОРУ. Ремонтні шари (Плями,
     Родинки) ВИЩЕ тонів (Згладжування/Блиск), інакше верхні малюють base
     поверх ремонту й прищі «проростають». Різкість — найвища (правило
     профі); деформація підборіддя — найнижча. */
  { id:"chin",      out:"chinOut",      blend:"normal",    name:"Retouch · Підборіддя" },
  { id:"smoothing", out:"smoothingOut", blend:"normal",    name:"Retouch · Згладжування" },
  { id:"mattify",   out:"mattifyOut",   blend:"normal",    name:"Retouch · Блиск шкіри" },
  { id:"redness",   out:"rednessOut",   blend:"normal",    name:"Retouch · Почервоніння" },
  { id:"dodge",     out:"dodgeOut",     blend:"normal",    name:"Retouch · Dodge" },
  { id:"burn",      out:"burnOut",      blend:"normal",    name:"Retouch · Burn" },
  { id:"volume",    out:"volumeOut",    blend:"normal",    name:"Retouch · Контур об'єм" },
  { id:"wrinkles",  out:"wrinklesOut",  blend:"normal",    name:"Retouch · Зморшки" },
  { id:"eyes",      out:"eyesOut",      blend:"normal",    name:"Retouch · Тіні під очами" },
  { id:"eyeGlow",   out:"eyeGlowOut",   blend:"normal",    name:"Retouch · Очі виразність" },
  { id:"teeth",     out:"teethOut",     blend:"normal",    name:"Retouch · Білі зуби" },
  { id:"blemish",   out:"blemishOut",   blend:"normal",    name:"Retouch · Плями й прищі" },
  { id:"moles",     out:"molesOut",     blend:"normal",    name:"Retouch · Родинки" },
  { id:"sharpen",   out:"sharpOut",     blend:"normal",    name:"Retouch · Різкість" },
];
const OUT_TO_DEF = {};
EFFECT_DEFS.forEach(d => { OUT_TO_DEF[d.out] = d; });
/* 1.6.8 (п.6.3): рекомендовані діапазони (з BRIEF) — для м'якого попередження. */
const EFFECT_RANGES = { eyeGlow: [20, 40], teeth: [25, 40], mattify: [30, 50], volume: [20, 35], chin: [15, 30] };

function sliderVal(outId, def) {
  const el = $(outId);
  if (!el) return def;
  /* 1.6.8 (п.2.2): джерело істини — сам <input>, <output>.value у UXP
     ненадійний (падає на деяких версіях). */
  const src = document.querySelector(`.setting-slider[data-output="${outId}"]`) || el;
  const v = parseInt(src.value, 10);
  return isNaN(v) ? def : Math.max(0, Math.min(100, v));
}
function readMix() {
  const el = $("mixSlider");
  const v = el ? parseInt(el.value, 10) : 100;
  return isNaN(v) ? 100 : Math.max(0, Math.min(100, v));
}
function readRetouchParams() {
  return {
    smoothing: sliderVal("smoothingOut", 35),
    wrinkles:  sliderVal("wrinklesOut", 0),
    blemish:   sliderVal("blemishOut", 0),
    moles:     sliderVal("molesOut", 0),
    redness:   sliderVal("rednessOut", 0),
    dodge:     sliderVal("dodgeOut", 0),
    burn:      sliderVal("burnOut", 0),
    texture:   sliderVal("textureOut", 90),
    sharp:     sliderVal("sharpOut", 0),
    eyes:      sliderVal("eyesOut", 0),
    eyeGlow:   sliderVal("eyeGlowOut", 0),
    teeth:     sliderVal("teethOut", 0),
    mattify:   sliderVal("mattifyOut", 0),
    volume:    sliderVal("volumeOut", 0),
    chin:      sliderVal("chinOut", 0),
  };
}
async function setLayerStyle(doc, layerId, opacity, blendMode) {
  await ensureModal(async () => {
    const bp = require("photoshop").action.batchPlay;
    /* 1.6.8 (п.2.2): канонічні типи (percentUnit/blendMode) — сирі число/рядок
     могло мовчки відхилятися; + documentID у цілі (п.2.1): чужий документ не
     постраждає, навіть якщо користувачка перемкнула вкладку. */
    await bp([{ _obj: "set", _target: [{ _ref: "document", _id: doc.id }, { _ref: "layer", _id: layerId }],
      to: { _obj: "layer", opacity: { _unit: "percentUnit", _value: opacity },
            mode: { _enum: "blendMode", _value: blendMode } } }], {});
  }, "Retouch Studio: сила ефекту");
}
async function deleteLayer(doc, layerId) {
  await ensureModal(async () => {
    const bp = require("photoshop").action.batchPlay;
    await bp([{ _obj: "delete", _target: [{ _ref: "document", _id: doc.id }, { _ref: "layer", _id: layerId }] }], {});
  }, "Retouch Studio: видалити порожній шар");
}
/* opacity кожному шару ефекту = повзунок × мікс. Після запису пікселів і щоразу,
   коли користувач рухає повзунком / мікс — без повторного виклику рушія. */
async function refreshAllOpacities(doc) {
  if (!doc) return;
  if (doc.id !== effectLayersDocId || selectedFaceKey(doc.id, currentFaceIndex()) !== effectLayersFaceKey) return;   // лише вибрана людина
  const mix = readMix();
  for (const def of EFFECT_DEFS) {
    const id = effectLayerIdMap[def.id];
    if (id == null) continue;
    const val = sliderVal(def.out, RETOUCH_DEFAULTS[def.id]);
    /* 1.6.8 (п.2.2): рушій уже побудував ефект на силу v0; opacity керує
       ЛІНІЙНО: поточне/еталонне × мікс. Раніше було val·mix → сила². */
    const v0 = effectLayerAmount[def.id] || val || 1;
    const opacity = def.id === "chin"
      ? mix   // геометрія не лінійна по прозорості (роздвоєння) — тільки мікс
      : Math.max(0, Math.min(100, Math.round(val / v0 * mix)));
    try { await setLayerStyle(doc, id, opacity, def.blend); }
    catch (e) { diag(`opacity ${def.id}: ${errorText(e)}`); }
  }
}
async function onSliderLive(input) {
  const outId = input.getAttribute("data-output");
  updateOutput(input);
  const def = OUT_TO_DEF[outId];
  if (!def) return;
  const id = effectLayerIdMap[def.id];
  if (id == null) return;
  const doc = getDocument();
  if (!doc) return;
  if (doc.id !== effectLayersDocId || selectedFaceKey(doc.id, currentFaceIndex()) !== effectLayersFaceKey) return;   // лише вибрана людина
  const mix = readMix();
  if (def.id === "chin") {
    toast("Підборіддя: нове значення застосується наступною ретушшю («3 · Ретуш шкіри»)");
    return;
  }
  const val = sliderVal(outId, RETOUCH_DEFAULTS[def.id]);
  const v0 = effectLayerAmount[def.id] || val || 1;   // лінійність (п.2.2)
  const opacity = Math.max(0, Math.min(100, Math.round(val / v0 * mix)));
  try {
    await setLayerStyle(doc, id, opacity, def.blend);
    scheduleRetouchPreviewRefresh();
    if (window.__rsShowLive) window.__rsShowLive(`Сила на шарі «${def.name.replace("Retouch · ", "")}»: ${opacity}% — рухай, видно одразу`);
  }
  catch (e) { diag(`live ${def.id}: ${errorText(e)}`); }
}

/* Перегляд: зум/панорама */
let zoom = 1;
let zoomValueTimer = null;           // приховування відсотка після останньої зміни масштабу
let panX = 0;
let panY = 0;
let refW = null;                  // ширина першого прев'ю — база для % зуму
let hiResBusy = false;            // йде підвантаження високої роздільності
let hiResTimer = null;
let lastPhotoRect = null;         // {left, top, width, height} у координатах рамки
let dragging = null;              // {sx, sy, panX0, panY0}

/* Маска прев’ю (візуальна; ретуш шарами — наступний етап) */
let brushMode = null;             // null | "brush" | "erase"
let brushSize = 28;
let strokes = [];                 // {mode:"brush"|"erase", dots:[{el,x,y,d}]}
let redoStack = [];
let currentStroke = null;

function getDocument() {
  try { return app.activeDocument || null; } catch (_) { return null; }
}

/* ---------- Журнал діагностики ---------- */
let diagLines = [];
let diagT0 = 0;
function resetDiag() {
  diagLines = [];
  diagT0 = (window.performance && performance.now) ? performance.now() : Date.now();
  updateDrawerText();
}
function diag(msg) {
  const now = (window.performance && performance.now) ? performance.now() : Date.now();
  const dt = Math.round(now - diagT0);
  diagLines.push(`+${String(dt).padStart(5, " ")} мс · ${msg}`);
  updateDrawerText();
}
function updateDrawerText() {
  try {
    const node = $("logDrawerText");
    node.textContent = diagLines.length ? diagLines.join("\n") : "Журнал порожній.";
    node.scrollTop = node.scrollHeight;
  } catch (_) {}
}
function openLogDrawer() { updateDrawerText(); $("logDrawer").classList.add("show"); }
function closeLogDrawer() { $("logDrawer").classList.remove("show"); }
function errorText(error) {
  let t = error && error.message ? error.message : String(error);
  /* 1.6.8 (п.4.2): типові технічні збої — простою українською. */
  const uk = [
    ["Network request failed", "Мережа недоступна — рушій не запущений? Запусти START_LOCAL_ENGINE.bat"],
    ["Failed to fetch", "З'єднання не вдалось — рушій не запущений? Запусти START_LOCAL_ENGINE.bat"],
    ["NetworkError", "Мережа недоступна — рушій не запущений?"],
    ["AbortError", "Не дочекались відповіді (таймаут)"],
    ["aborted", "Скасовано за таймаутом"],
    ["timed out", "Не відповів вчасно"],
  ];
  for (const [en, u] of uk) if (t && t.includes(en)) return u;
  return t;
}
async function copyDiagLog() {
  const text = diagLines.length ? diagLines.join("\n") : "Журнал порожній.";
  const attempts = [];
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      await navigator.clipboard.writeText(text);
      toast("Скопійовано (navigator.clipboard.writeText). Вставте в чат — Ctrl+V.");
      return;
    }
    attempts.push("navigator.clipboard.writeText відсутній");
  } catch (error) { attempts.push(`navigator.clipboard.writeText: ${errorText(error)}`); }
  try {
    if (navigator.clipboard && typeof navigator.clipboard.setText === "function") {
      await navigator.clipboard.setText(text);
      toast("Скопійовано (navigator.clipboard). Вставте в чат — Ctrl+V.");
      return;
    }
    attempts.push("navigator.clipboard.setText відсутній");
  } catch (error) { attempts.push(`navigator.clipboard: ${errorText(error)}`); }
  try {
    const uxpModule = require("uxp");
    if (uxpModule && uxpModule.clipboard && typeof uxpModule.clipboard.setText === "function") {
      await uxpModule.clipboard.setText(text);
      toast("Скопійовано (uxp.clipboard). Вставте в чат — Ctrl+V.");
      return;
    }
    attempts.push("uxp.clipboard.setText відсутній");
  } catch (error) { attempts.push(`uxp.clipboard: ${errorText(error)}`); }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "readonly");
    area.style.position = "absolute";
    area.style.left = "8px";
    area.style.bottom = "8px";
    area.style.width = "40%";
    area.style.height = "70px";
    document.body.appendChild(area);
    let copied = false;
    try {
      if (typeof area.select === "function") {
        area.select();
        copied = typeof document.execCommand === "function" ? document.execCommand("copy") : false;
      }
    } finally { area.remove(); }
    if (copied) { toast("Скопійовано (textarea). Вставте в чат — Ctrl+V."); return; }
    attempts.push("textarea.select()/execCommand не спрацював");
  } catch (error) { attempts.push(`textarea: ${errorText(error)}`); }
  try {
    const selection = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents($("logDrawerText"));
    selection.addRange(range);
    const ok = typeof document.execCommand === "function" ? document.execCommand("copy") : false;
    if (ok) { toast("Скопійовано через виділення. Вставте в чат — Ctrl+V."); return; }
    attempts.push("addRange/execCommand не спрацював");
    try { if (selection.removeAllRanges) selection.removeAllRanges(); } catch (_) {}
  } catch (error) { attempts.push(`addRange: ${errorText(error)}`); }
  diag("Автокопіювання не вдалося: " + attempts.join(" · "));
  openLogDrawer();
  toast("Буфер обміну недоступний у цьому UXP — відкриваю збереження у файл…");
  saveLogToFile();
}
async function saveLogToFile() {
  const text = diagLines.length ? diagLines.join("\n") : "Журнал порожній.";
  try {
    const uxpModule = require("uxp");
    const fileSystem = uxpModule.storage.localFileSystem;
    const file = await fileSystem.getFileForSaving("retouch-studio-log.txt", { types: ["txt"] });
    if (!file) { toast("Збереження скасовано."); return; }
    await file.write(text);
    diag(`Журнал збережено у файл: ${file.name}`);
    toast(`Журнал збережено: ${file.name}. Надішліть мені цей файл.`);
  } catch (error) {
    diag(`Збереження у файл не вдалося: ${errorText(error)}`);
    toast(`Не вдалося зберегти файл: ${errorText(error)}`);
    openLogDrawer();
  }
}

/* ---------- Локальний рушій (пошук облич) ---------- */
const ENGINE_URLS = ["http://localhost:8765", "http://127.0.0.1:8765"];   // localhost основна: у частині версій UXP 127.0.0.1 вимагає окремого дозволу
let engineUrl = null;
let lastEngineState = null;
let engineFailStreak = 0;     // поспіль невдалих перевірок (для червоної плашки)
let lastProbeAdviceAt = 0;    // коли востаннє друкувалась повна підказка-адреса
async function tryEngineUrl(base, milliseconds) {
  const controller = typeof AbortController === "function" ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), milliseconds) : null;
  const started = Date.now();
  try {
    const options = { method: "GET" };
    if (controller) options.signal = controller.signal;
    // AbortController is absent in some UXP hosts; the promise deadline still applies.
    const {response, text} = await withTimeout((async () => {
      const response = await fetch(`${base}/health`, options);
      return {response, text:await response.text()};
    })(), milliseconds, "Перевірка рушія: час очікування вичерпано");
    let data = {};
    try { data = JSON.parse(text); } catch (_) { data = {}; }
    return { base, ok: response.ok && data.ok === true && data.service === "retouch-studio-local-engine", status: response.status, ms: Date.now() - started, body: text.slice(0, 100), device: data.device || null, engineBuild: data.engine_build || null, engineDir: data.engine_dir || null, ready: data.ready === true, startupError: data.startup_error || null };
  } catch (error) {
    return { base, ok: false, ms: Date.now() - started, error: `${error && error.name ? error.name : "?"}: ${error && error.message ? error.message : String(error)}` };
  } finally {
    if (timer) clearTimeout(timer);
  }
}
function updateEngineUi() {
  const connection = engineRecovery.view();
  engineStartupText = connection.label;
  ["engineStartButton", "engineRetryMini"].forEach(id => {
    const start = $(id);
    if (!start) return;
    start.style.display = connection.showStart ? "block" : "none";
    start.disabled = !connection.canStart;
    start.textContent = connection.launching ? "Очікую рушій…" : "Запустити рушій";
    start.title = "Запуск через Windows. Потрібна одноразова реєстрація REGISTER_START_BUTTON.bat у вашій папці local_engine.";
  });
  const miniStatus = $("engineMiniStatus");
  if (miniStatus) miniStatus.textContent = connection.label;
  const hint = connection.error || engineStartupError ||
    (connection.state === "offline" ? "Рушій вимкнений. Відкриття ретуші або кнопка «Запустити рушій» запускає його приховано." :
     connection.state === "launching" ? "Запит запуску передано Windows. Очікую відповідь до 150 с — запуск ще не підтверджено." :
     connection.state === "stalled" ? "Сервер відповідає, але ще не готовий. Перевірте engine_launcher.log та engine_log.txt у папці рушія." :
     connection.state === "mismatch" ? `Панель ${BUILD_VERSION} / рушій ${engineBuild || "невідома версія"}. Потрібен рушій ${COMPATIBLE_ENGINE_BUILDS.join(", ")}; оновіть local_engine та зупиніть старий процес через STOP_LOCAL_ENGINE.bat.` :
     "Стан локального рушія: " + connection.label);
  const miniHint = $("engineMiniHint");
  if (miniHint) { miniHint.textContent = hint; miniHint.style.display = connection.showStart ? "block" : "none"; }
  const downText = $("engineDownText");
  if (downText) downText.textContent = hint;
  const button = $("findFacesButton");
  button.disabled = retouchBusy || !localEngineReady || !currentDocument || !!(peoplePanel && peoplePanel.hasSessionMask());
  button.title = localEngineReady
    ? `Рушій доступний через ${engineUrl}`
    : "Кнопка завжди тут; зараз рушій не підключено. Причину дивіться в Журналі → Перевірити рушій.";
  const apply = $("applyButton");
  if (apply && !retouchBusy) {
    /* 2.0.3: кнопка «Применить» НИКОГДА не «глуха» — завжди клікабельна.
       Якщо ретуш ще не готова (немає підтвердженої людини), клік посилає
       користувача на те, що потрібно зробити; якщо рушій недоступний —
       перевіряє/відновлює рушій. Жодного вигляду «недоступна без дії». */
    apply.disabled = false;
    const s = peoplePanel && peoplePanel.getState ? peoplePanel.getState() : null;
    const ready = localEngineReady && !!s && s.canRetouch();
    apply.textContent = localEngineReady ? "Застосувати вибрану модель" : "Перевірити рушій";
    apply.title = ready
      ? "Вибрана модель: захищене фронтальне обличчя, окремий native шар"
      : (localEngineReady
          ? "Одна людина або SAM, виділіть шкіру, виберіть профіль і підтвердьте людину"
          : "Рушій не відповідає. НАЖМИ — перевірю ще раз і підкажу, як перезапустити без перезавантаження Photoshop.");
  }
  const testBtn = $("testDocButton");
  if (testBtn) testBtn.disabled = !currentDocument;
  const chip = $("engineChip");
  if (chip) {
    // Start replaces the chip in the titlebar: never put an actionable bar behind the photo/topbar.
    chip.style.display = connection.showStart ? "none" : "flex";
    chip.classList.toggle("on", localEngineReady);
    chip.classList.toggle("off", !localEngineReady);
    /* Короткий чіп, як у Clean Vinyl: тільки пристрій — «GPU · RTX 5060 Ti»
       або «CPU». Номер збірки дивіться в заголовку вікна. */
    /* Компактний чіп, як у сусідніх панелях: просто «RTX 5060 Ti» або
       «CPU» — маленький зелений пігулка. Подробиці — в підказці. */
    let deviceText = "CPU";
    if (engineDevice && engineDevice.type === "gpu" && engineDevice.name) {
      deviceText = String(engineDevice.name).replace(/\bNVIDIA\b/gi, " ").replace(/\bGeForce\b/gi, " ").replace(/\s+/g, " ").trim() || engineDevice.name;
    }
    $("engineChipText").textContent = localEngineReady ? "Маски: CPU" : engineStartupText;
    setWorkspaceActivity("engine", localEngineReady ? null : connection.label);
    chip.title = localEngineReady
      ? `Рушій працює через ${engineUrl} · рушій ${engineBuild || "невідома"} · панель ${BUILD_VERSION} · карта визначена; моделі масок цієї збірки працюють на CPU`
      : hint;
  }
  const status = $("engineStatusLine");
  if (status) {
    if (localEngineReady) {
      status.textContent = `Локальний рушій: підключено через ${engineUrl}`;
      status.classList.add("ok"); status.classList.remove("bad");
    } else {
      status.textContent = hint;
      status.classList.add("bad"); status.classList.remove("ok");
    }
  }
  // Start action is hidden until a completed probe confirms the service is unreachable.
  const downBar = $("engineDownBar");
  if (downBar) downBar.style.display = connection.showStart ? "block" : "none";
}
let engineDevice = null;   // {type:"gpu"/"cpu", name:"RTX 5060 Ti"} з /health
let engineBuild = null;        // мітка збірки рушія (engine_build з /health)
let buildMismatchToasted = false;   // тост «версії різні» — один раз за сесію
async function probeEngine(verbose, milliseconds = 3000) {
  if (healthCheckInFlight) return healthCheckInFlight;
  healthCheckInFlight = probeEngineInner(verbose, milliseconds);
  try { return await healthCheckInFlight; }
  finally { healthCheckInFlight = null; }
}
async function probeEngineInner(verbose, milliseconds = 3000) {
  const results = [];
  const probes = await Promise.all(ENGINE_URLS.map(base => tryEngineUrl(base, milliseconds)));
  for (const r of probes) {
    const base = r.base || ENGINE_URLS[probes.indexOf(r)];
    results.push(r);
    if (r.ok) {
      engineUrl = base; engineDevice = r.device || engineDevice;
      const eb = r.engineBuild || null;
      if (eb && eb !== engineBuild) {
        engineBuild = eb;
        if (COMPATIBLE_ENGINE_BUILDS.indexOf(eb) === -1) {
          diag(`УВАГА: ПАНЕЛЬ ${BUILD_VERSION} ≠ РУШІЙ ${eb} — онови відстаючу частину (панель = новий CCX і перевідкрити панель; рушій = файли local_engine з ZIP + перезапуск START bat).`);
          if (!buildMismatchToasted) { buildMismatchToasted = true; toast(`Версії різні: панель ${BUILD_VERSION} / рушій ${eb} — онови відстаючу`); }
        } else {
          diag(`ВЕРСІЇ сумісні: панель ${BUILD_VERSION}, рушій ${eb} ✓`);
        }
      } else if (!eb && engineBuild !== "невідома") {
        engineBuild = "невідома";
        diag("РУШІЙ: server.py без мітки збірки — СТАРИЙ. Онови server.py з ZIP → перезапусти START bat (без цього авто-пресет може не працювати).");
      }
      break;
    }
  }
  const reachable = results.find(r => r.ok);
  engineHttpReachable = !!reachable;
  engineStartupError = reachable ? reachable.startupError : null;
  const compatible = reachable && COMPATIBLE_ENGINE_BUILDS.indexOf(reachable.engineBuild) !== -1;
  localEngineReady = !!(reachable && reachable.ready && compatible && !reachable.startupError);
  engineRecovery.observe(reachable, compatible);
  engineStartupText = engineRecovery.view().label;
  engineFailStreak = localEngineReady ? 0 : engineFailStreak + 1;
  updateEngineUi();
  const changed = lastEngineState !== null && lastEngineState !== localEngineReady;
  if (changed && localEngineReady) {
    toast("Рушій готовий ✔ — можна працювати з масками.");
    diag("РУШІЙ: з'єднання відновлено автоматично (Photoshop перезавантажувати не треба).");
  }
  if (verbose) {
    diag("Перевірка адрес рушія:");
    results.forEach(r => {
      diag(r.ok
        ? `  ✓ ${r.base}/health → HTTP ${r.status}, ${r.ms} мс — ЦЯ АДРЕСА ПРАЦЮЄ`
        : `  ✗ ${r.base} → ${r.error || `HTTP ${r.status} · ${r.body || "без тіла"}`}`);
    });
    if (reachable) {
      diag(`Версії: панель ${BUILD_VERSION}; рушій ${reachable.engineBuild || "невідома"}; сумісність: ${compatible ? "так" : "ні"}; готовність: ${reachable.ready ? "так" : "ні"}.`);
      diag(`Папка живого рушія: ${reachable.engineDir || "сервер не повідомив"}`);
    }
    if (!localEngineReady) {
      const now = Date.now();
      if (reachable) {
        diag(`Рушій відповідає; стан: ${engineStartupText}${engineStartupError ? " · " + engineStartupError : ""}.`);
      } else if (now - lastProbeAdviceAt > 60000) {
        lastProbeAdviceAt = now;
        diag('Рушій не відповідає. Натисніть «Запустити рушій»; якщо Windows не знає протокол — один раз REGISTER_START_BUTTON.bat з постійної папки local_engine. Запасний шлях: START_LOCAL_ENGINE.bat.');
      } else {
        diag("Рушій досі мовчить (повна підказка — вище в журналі).");
      }
    }
  } else if (changed) {
    diag(localEngineReady ? `Рушій підключено через ${engineUrl}` : "Рушій втратив зв’язок · подробиці — «Перевірити рушій» у журналі");
  }
  lastEngineState = localEngineReady;
  return localEngineReady;
}
function checkLocalEngine() { return engineLaunchInFlight ? Promise.resolve(localEngineReady) : probeEngine(false); }
function setPanelState() {
  const doc = getDocument();
  currentDocument = doc;
  $("openWorkspace").disabled = false;
  checkLocalEngine();
  if (!doc) {
    $("docName").textContent = "Відкрийте фото у Photoshop";
    $("docMeta").textContent = "Після цього натисніть «Відкрити ретуш».";
    $("panelStatus").textContent = "Якщо фото відкрите — клацніть його й натисніть ↻.";
  } else {
    $("docName").textContent = doc.name || "Відкритий документ";
    $("docMeta").textContent = `${Math.round(Number(doc.width))} × ${Math.round(Number(doc.height))} px`;
    $("panelStatus").textContent = "Оригінал не змінюється. Налаштування відкриваються у великому вікні.";
  }
}
function toast(message) {
  const node = $("toast");
  node.textContent = message;
  node.classList.add("show");
  setTimeout(() => node.classList.remove("show"), 2200);
}
function updateOutput(input) {
  const id = input.getAttribute("data-output");
  if (!id) return;
  const out = $(id);
  if (!out) return;
  out.textContent = `${input.value}%`;
  /* 1.6.8 (п.6.3): поза рекомендованим діапазоном цифра м'яко жовтіє
     (не блокує повзунок — фотоінспекція має право на свій вибір). */
  const def = OUT_TO_DEF[id];
  const rng = def && EFFECT_RANGES[def.id];
  const v = Number(input.value);
  out.style.color = rng && (v < rng[0] || v > rng[1]) ? "#e8c85c" : "";
  /* 1.6.9: цифру видно під час тягнення (і 1.4 с після), решта часу — схована. */
  out.classList.add("show");
  if (!out.__rsFadeTimer) out.__rsFadeTimer = null;
  if (out.__rsFadeTimer) clearTimeout(out.__rsFadeTimer);
  out.__rsFadeTimer = setTimeout(() => { out.classList.remove("show"); out.__rsFadeTimer = null; }, 1400);
}
function usePreset(name, opts) {
  const silent = !!(opts && opts.silent);
  const presets = {
    medium:      {smoothing:32,wrinkles:0,blemish:0,moles:0,redness:0,dodge:0,burn:0,sharp:0,texture:90},
    close:       {smoothing:25,wrinkles:0,blemish:0,moles:0,redness:0,dodge:0,burn:0,sharp:0,texture:94},
    far:         {smoothing:42,wrinkles:0,blemish:0,moles:0,redness:0,dodge:0,burn:0,sharp:0,texture:84},
    "dark-medium":{smoothing:26,wrinkles:0,blemish:0,moles:0,redness:0,dodge:0,burn:0,sharp:0,texture:92},
    "dark-close": {smoothing:20,wrinkles:0,blemish:0,moles:0,redness:0,dodge:0,burn:0,sharp:0,texture:95},
    "dark-far":   {smoothing:34,wrinkles:0,blemish:0,moles:0,redness:0,dodge:0,burn:0,sharp:0,texture:87}
  };
  const values = presets[name];
  if (!values) return;
  updatePresetTitle();
  const map = {
    smoothing:"smoothingOut", wrinkles:"wrinklesOut", blemish:"blemishOut", moles:"molesOut",
    redness:"rednessOut", dodge:"dodgeOut", burn:"burnOut",
    sharp:"sharpOut", texture:"textureOut"
  };
  Object.keys(map).forEach(key => {
    const output = $(map[key]);
    const slider = document.querySelector(`.setting-slider[data-output="${map[key]}"]`);
    if (slider && output && values[key] != null) { slider.value = values[key]; output.textContent = `${values[key]}%`; }
  });
  const doc = getDocument();
  if (doc && lastRetouchLayers.length) {
    refreshAllOpacities(doc).then(() => scheduleRetouchPreviewRefresh()).catch(() => {});
    if (!silent) toast("Пресет застосовано до шарів ретуші.");
  } else if (!silent) {
    toast("Пресет вибрано — повзунці оновлено. Натисніть «3 · Ретуш шкіри», щоб застосувати.");
  }
}

/* ---------- АВТО-ПРЕСЕТ під кадр (референс: «Авто: підбирати пресет») ----------
   Рушій /auto_preset: темність фону + рамки обличчя (площа, висота, зміщення
   по висоті кадру) → ближній/середній/дальній план і темний ключ.
   2.0.3: «дальній план» = у кадрі є верх голови і пальці ніг (повна постать).
   Викликається після успішного прев'ю і після пошуку облич; тільки коли
   галочка «Авто» увімкнена. */
let autoPresetBusy = false;
let autoPresetPending = false;
async function autoPickPreset(contextLabel) {
  const toggle = $("autoPresetToggle");
  if (!toggle || !toggle.checked || retouchBusy) { diag("АВТО-ПРЕСЕТ: вимкнений або ретуш триває — пропуск"); return; }
  const photo = $("photoImage");
  if (!photo || !photo.src || photo.src.indexOf("data:image/jpeg;base64,") !== 0) {
    diag("АВТО-ПРЕСЕТ: прев'ю ще не готове (немає jpeg) — спробуємо пізніше");
    return;
  }
  if (!localEngineReady || !engineUrl) { diag("АВТО-ПРЕСЕТ: рушій не готовий — пропуск"); return; }
  if (autoPresetBusy) { autoPresetPending = true; return; }
  autoPresetBusy = true;
  try {
    const jpeg = photo.src.split(",")[1];
    const faces = (detectedFaces || []).map(f => ({
      x: f.x != null ? f.x : (f.left || 0),
      y: f.y != null ? f.y : (f.top || 0),
      w: f.w != null ? f.w : (f.width || 0),
      h: f.h != null ? f.h : (f.height || 0)
    }));
    const response = await fetch(`${engineUrl}/auto_preset`, {
      method: "POST",
      headers: { "Content-Type": "text/plain" },
      body: JSON.stringify({ jpeg, faces })
    });
    const data = await response.json();
    if (!toggle.checked || retouchBusy) return;
    if (data && data.ok && data.preset) {
      const select = $("presetSelect");
      const known = select && Array.prototype.some.call(select.options, o => o.value === data.preset);
      if (select && known) {
        select.value = data.preset;
        usePreset(data.preset, { silent: true });
        diag(`АВТО-ПРЕСЕТ (${contextLabel}): ${data.preset} — ${data.reason || ""}`);
        toast(`Авто-пресет: ${data.label || data.preset}`);
      } else {
        /* Стара версія server.py повертає пресет, якого більше немає у списку →
           select «порожній». Тепер явно кажемо ЩО робити, замість тихого збою. */
        diag(`АВТО-ПРЕСЕТ (${contextLabel}): рушій повернув невідомий пресет "${data.preset}" — server.py старий. Онови server.py з ZIP → перезапусти START bat.`);
        toast("Рушій старий: онови server.py з ZIP → перезапусти START bat");
      }
    }
  } catch (error) {
    diag(`АВТО-ПРЕСЕТ не вдалось (${contextLabel}): ${errorText(error)}`);
  } finally {
    autoPresetBusy = false;
    if (autoPresetPending) { autoPresetPending = false; setTimeout(() => autoPickPreset(contextLabel), 300); }
  }
}
function withTimeout(promise, milliseconds, label) {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(label)), milliseconds); })
  ]).finally(() => clearTimeout(timer));
}
function smartWaitImage(img, src, milliseconds, label) {
  const pollStep = 400;
  return withTimeout(new Promise((resolve, reject) => {
    let settled = false;
    let pollTimer = null;
    let lastHeartbeat = 0;
    const done = (err) => {
      if (settled) return;
      settled = true;
      clearInterval(pollTimer);
      img.removeEventListener("load", onLoad);
      img.removeEventListener("error", onError);
      if (err) reject(err); else resolve();
    };
    const onLoad = () => { diag(`${label}: подія load`); done(null); };
    const onError = () => done(new Error(`${label}: подія error — цей формат UXP відмовився декодувати.`));
    img.addEventListener("load", onLoad);
    img.addEventListener("error", onError);
    diag(`${label}: елемент видимий, призначаю src (${Math.round(src.length / 1024)} КБ)…`);
    img.src = src;
    const started = Date.now();
    pollTimer = setInterval(() => {
      let nw = 0, nh = 0;
      try { nw = img.naturalWidth || 0; nh = img.naturalHeight || 0; } catch (_) {}
      const elapsed = Date.now() - started;
      if (nw > 0 && nh > 0) { diag(`${label}: naturalWidth ${nw}×${nh} через ${elapsed} мс`); done(null); }
      else if (elapsed >= milliseconds) { done(new Error(`${label}: ${Math.round(milliseconds / 1000)} с — ані load/error, naturalWidth лишається 0.`)); }
      else if (elapsed - lastHeartbeat >= 3000) { lastHeartbeat = elapsed; diag(`${label}: чекаю декодування… ${Math.round(elapsed / 1000)} с`); }
    }, pollStep);
  }), milliseconds + 2000, `${label}: перевищено загальний таймаут.`);
}
function makeBmpBlob(pixels, width, height, components) {
  if (!width || !height || (components !== 3 && components !== 4)) {
    throw new Error(`Непідтримувані дані прев’ю: ${width}×${height}, каналів: ${components}.`);
  }
  const rowBytes = width * 3;
  const stride = (rowBytes + 3) & ~3;
  const size = 54 + stride * height;
  const buffer = new ArrayBuffer(size);
  const view = new DataView(buffer);
  const out = new Uint8Array(buffer);
  view.setUint16(0, 0x4D42, true);
  view.setUint32(2, size, true);
  view.setUint32(10, 54, true);
  view.setUint32(14, 40, true);
  view.setInt32(18, width, true);
  view.setInt32(22, height, true);
  view.setUint16(26, 1, true);
  view.setUint16(28, 24, true);
  view.setUint32(34, stride * height, true);
  view.setInt32(38, 2835, true);
  view.setInt32(42, 2835, true);
  for (let y = 0; y < height; y++) {
    const srcY = height - 1 - y;
    for (let x = 0; x < width; x++) {
      const src = (srcY * width + x) * components;
      const dst = 54 + y * stride + x * 3;
      const alpha = components === 4 ? pixels[src + 3] / 255 : 1;
      out[dst] = Math.round(pixels[src + 2] * alpha + 255 * (1 - alpha));
      out[dst + 1] = Math.round(pixels[src + 1] * alpha + 255 * (1 - alpha));
      out[dst + 2] = Math.round(pixels[src] * alpha + 255 * (1 - alpha));
    }
  }
  return new Blob([buffer], { type: "image/bmp" });
}

/* ---------- Геометрія показу фото (єдина для фото, рамок і маски) ---------- */
function frameSize() {
  let w = 0, h = 0;
  try { w = frameEl.clientWidth; h = frameEl.clientHeight; } catch (_) {}
  if (!w || !h) {
    try { const r = frameEl.getBoundingClientRect(); w = r.width; h = r.height; } catch (_) {}
  }
  return { w, h };
}
/* Рахуємо «вписаний» прямокутник фото самі (UXP не браузер: покладатися на
   flex-центрування img не можна — саме через це рамки були великі й зміщені). */
function layoutPhoto() {
  const img = $("photoImage");
  const mask = $("maskLayer");
  if (!img || !previewImage) return null;
  const { w: fw, h: fh } = frameSize();
  if (!fw || !fh) return null;
  const bw = previewImage.width, bh = previewImage.height;
  const resFactor = refW ? bw / refW : 1;   // HI-RES не змінює візуальний масштаб
  const baseScale = Math.min(fw / bw, fh / bh) * resFactor;
  const scale = baseScale * zoom;
  const dispW = bw * scale, dispH = bh * scale;
  let L = (fw - dispW) / 2 + panX;
  let T = (fh - dispH) / 2 + panY;
  if (dispW <= fw) L = (fw - dispW) / 2; else L = Math.min(0, Math.max(fw - dispW, L));
  if (dispH <= fh) T = (fh - dispH) / 2; else T = Math.min(0, Math.max(fh - dispH, T));
  panX = L - (fw - dispW) / 2;
  panY = T - (fh - dispH) / 2;
  const sp = (v) => `${Math.round(v)}px`;
  [img, mask, $("faceChips")].filter(Boolean).forEach(el => {
    el.style.left = sp(L); el.style.top = sp(T);
    el.style.width = sp(dispW); el.style.height = sp(dispH);
  });
  lastPhotoRect = { left: L, top: T, width: dispW, height: dispH };
  layoutZoomValue();
  positionFaceChips(); // при зумі/переміщенні іконки залишаються поза обличчями
  if (peoplePanel) peoplePanel.layout();
  return lastPhotoRect;
}
/* Напис над видимою частиною самого фото, не над порожніми полями.
   Після зуму, панорами й зміни розміру залишається всередині зображення. */
function layoutZoomValue() {
  if (!lastPhotoRect || !previewImage) return false;
  const {w, h} = frameSize();
  const r = lastPhotoRect;
  const left = Math.max(0, r.left), right = Math.min(w, r.left + r.width);
  const top = Math.max(0, r.top), bottom = Math.min(h, r.top + r.height);
  if (right <= left || bottom <= top) return false;
  const label = $("zoomValue");
  label.style.left = `${Math.round(left)}px`;
  label.style.width = `${Math.round(right - left)}px`;
  label.style.top = `${Math.round(top + Math.min(12, Math.max(0, bottom - top - 22)))}px`;
  return true;
}
/* Кожна зміна зуму відлічує нові три секунди. */
function hideZoomValue() {
  if (zoomValueTimer !== null) { clearTimeout(zoomValueTimer); zoomValueTimer = null; }
  $("zoomValue").style.display = "none";
}
function showZoomValue() {
  hideZoomValue();
  if (!layoutZoomValue()) return;
  const label = $("zoomValue");
  label.textContent = `${Math.round(zoom * 100)}%`;
  label.style.display = "block";
  zoomValueTimer = setTimeout(hideZoomValue, 3000);
}
function setZoom(newZoom, anchor) {
  const { w: fw, h: fh } = frameSize();
  newZoom = Math.min(8, Math.max(0.2, newZoom));
  if (!lastPhotoRect || !fw || !fh || !previewImage) { zoom = newZoom; showZoomValue(); return; }
  const bw = previewImage.width, bh = previewImage.height;
  const resFactor = refW ? bw / refW : 1;
  const baseScale = Math.min(fw / bw, fh / bh) * resFactor;
  const oldScale = baseScale * zoom;
  const cx = anchor ? anchor.x : fw / 2;
  const cy = anchor ? anchor.y : fh / 2;
  const pX = (cx - lastPhotoRect.left) / oldScale;
  const pY = (cy - lastPhotoRect.top) / oldScale;
  zoom = newZoom;
  layoutPhoto();
  if (anchor && lastPhotoRect) {
    const newScale = baseScale * zoom;
    const dispW = bw * newScale, dispH = bh * newScale;
    panX = (cx - pX * newScale) - (fw - dispW) / 2;
    panY = (cy - pY * newScale) - (fh - dispH) / 2;
    layoutPhoto();
  }
  showZoomValue();
  scheduleHiRes();
  // Цифри людей після розділення залишаються видимими; таймер лише у відсотка зуму.
  if (peoplePanel && peoplePanel.showMarkers) peoplePanel.showMarkers();
}
/* ---------- HI-RES зум: шкіра і волосся лишаються різкими ---------- */
function scheduleHiRes() {
  if (hiResTimer) { clearTimeout(hiResTimer); hiResTimer = null; }
  if (!previewImage || zoom < 1.25) return;
  hiResTimer = setTimeout(() => { hiResTimer = null; upgradePreviewResolution(); }, 450);
}
async function upgradePreviewResolution() {
  if (hiResBusy || !previewImage) return;
  const doc = getDocument();
  if (!doc) return;
  const desired = Math.round(2000 * Math.min(zoom, 2.0));
  let docWidth = 0;
  try { docWidth = Math.round(Number(doc.width) || 0); } catch (_) {}
  const cap = docWidth > 0 ? Math.min(4000, docWidth) : 4000;
  const targetW = Math.min(desired, cap);
  if (targetW <= previewImage.width + 40) return;
  hiResBusy = true;
  let image = null;
  try {
    diag(`HI-RES: запитую ${targetW} px (показ зараз ${previewImage.width} px)…`);
    const jpeg = await ensureModal(async () => {
      const result = await withTimeout(imaging.getPixels({
        documentID: doc.id, targetSize: { width: targetW },
        colorSpace: "RGB", componentSize: 8, applyAlpha: true
      }), 30000, "Photoshop не відповів на HI-RES запит за 30 с.");
      image = result.imageData;
      return await withTimeout(imaging.encodeImageData({ imageData: image, base64: true }),
        20000, "encodeImageData (HI-RES) не відповів за 20 с.");
    });
    const newW = image.width, newH = image.height;
    if (newW <= previewImage.width) {
      diag(`HI-RES: більше ніж ${previewImage.width} px не дало (отримано ${newW}) — лишаємо поточне.`);
    } else {
      previewImage = { width: newW, height: newH };
      await smartWaitImage($("photoImage"), `data:image/jpeg;base64,${jpeg}`, 15000, "HI-RES JPEG");
      layoutPhoto();
      $("resolutionInfo").textContent = `Прев'ю ${newW} × ${newH} px · висока роздільність · оригінал не змінено`;
      diag(`HI-RES: показ ${newW}×${newH} — шкіра/волосся різкі.`);
    }
  } catch (error) {
    diag(`HI-RES не вдалося (${errorText(error)}) — продовжуємо у ${previewImage.width} px.`);
  } finally {
    if (image) { try { image.dispose(); } catch (_) {} }
    hiResBusy = false;
  }
}
function localPoint(event) {
  try {
    const rect = frameEl.getBoundingClientRect();
    let x = event.clientX, y = event.clientY;
    if (!Number.isFinite(x) || !Number.isFinite(y)) {
      x = Number.isFinite(event.pageX) ? event.pageX - (window.scrollX || 0) : event.x;
      y = Number.isFinite(event.pageY) ? event.pageY - (window.scrollY || 0) : event.y;
    }
    if ((!Number.isFinite(x) || !Number.isFinite(y)) && Number.isFinite(event.offsetX) && Number.isFinite(event.offsetY)) {
      const targetRect = event.target && event.target.getBoundingClientRect ? event.target.getBoundingClientRect() : null;
      if (targetRect) { x = targetRect.left + event.offsetX; y = targetRect.top + event.offsetY; }
    }
    return Number.isFinite(x) && Number.isFinite(y) ? {x:x-rect.left, y:y-rect.top} : null;
  } catch (_) { return null; }
}
function photoFraction(point) {
  if (!point || !lastPhotoRect) return null;
  const fx = (point.x - lastPhotoRect.left) / lastPhotoRect.width;
  const fy = (point.y - lastPhotoRect.top) / lastPhotoRect.height;
  if (fx < -0.02 || fx > 1.02 || fy < -0.02 || fy > 1.02) return null;
  return { x: Math.min(1, Math.max(0, fx)), y: Math.min(1, Math.max(0, fy)) };
}

/* ---------- Маска прев’ю: гарячі клавіші (кнопки пензля/стерки прибрано) ---------- */
function maskLayerEl() { return $("maskLayer"); }
function addDot(fraction, diameter, stroke) {
  const el = document.createElement("div");
  el.className = "mask-dot";
  el.style.left = `${fraction.x * 100}%`;
  el.style.top = `${fraction.y * 100}%`;
  el.style.width = `${diameter}px`;
  el.style.height = `${diameter}px`;
  el.style.marginLeft = `${-diameter / 2}px`;
  el.style.marginTop = `${-diameter / 2}px`;
  maskLayerEl().appendChild(el);
  stroke.dots.push({ el, x: fraction.x, y: fraction.y, d: diameter });
}
function allDots() {
  const list = [];
  strokes.forEach(s => s.dots.forEach(d => list.push(d)));
  return list;
}
function eraseAt(point) {
  const removed = currentStroke ? currentStroke.dots : [];
  const radius = brushSize / 2;
  const cx = point.x, cy = point.y;
  const dots = allDots();
  let removedCount = 0;
  for (const dot of dots) {
    const dx = dot.x * lastPhotoRect.width + lastPhotoRect.left - cx;
    const dy = dot.y * lastPhotoRect.height + lastPhotoRect.top - cy;
    if (Math.sqrt(dx * dx + dy * dy) < Math.max(radius, dot.d / 2)) {
      dot.el.remove();
      strokes.forEach(s => {
        const i = s.dots.indexOf(dot);
        if (i >= 0) { s.dots.splice(i, 1); removed.push(dot); removedCount++; }
        if (!s.dots.length) { const j = strokes.indexOf(s); if (j >= 0) strokes.splice(j, 1); }
      });
    }
  }
  return removedCount;
}
function undoStroke(stroke) {
  if (stroke.mode === "brush") stroke.dots.forEach(d => d.el.remove());
  else stroke.dots.forEach(d => maskLayerEl().appendChild(d.el));
}
function redoStroke(stroke) {
  if (stroke.mode === "brush") stroke.dots.forEach(d => maskLayerEl().appendChild(d.el));
  else stroke.dots.forEach(d => d.el.remove());
}

/* ---------- Перша поява прев’ю ---------- */
async function drawDocumentPreview(doc) {
  previewDocId = doc.id;
  const loading = $("loading");
  const loadingText = $("loadingText");
  const retry = $("retryPreview");
  const photo = $("photoImage");
  retry.style.display = "none";
  setWorkspaceActivity("preview", "Читання фото…");
  loading.style.display = "block";
  photo.style.display = "none";
  $("maskLayer").style.display = "none";
  resetDiag();
  const trace = makePerfTrace(diag, "preview");
  let previewFailed = true;
  let image = null;
  let objectUrl = null;
  try {
    diag(`ЗБІРКА ПАНЕЛІ: ${BUILD_VERSION}`);
    diag(`Photoshop ${app.version || "версія невідома"} · документ «${doc.name || "без назви"}»`);
    diag(`${BUILD_VERSION}: цифри вибору без рамок; стару прямокутну маску прибрано; native тест ретуші запускається через вибрані маски людини та шкіри.`);
    loadingText.textContent = "Читаю прев’ю з Photoshop…";
    /* getPixels/encodeImageData вимагають модальну область (UXP) */
    let jpegBase64 = null;
    const modalBegan = perfClock();
    await ensureModal(async () => {
    trace.record("preview.modal_wait", perfClock()-modalBegan);
    const result = await trace.measure("preview.getPixels", () => withTimeout(imaging.getPixels({
      documentID: doc.id,
      targetSize: { width: 2000 },
      colorSpace: "RGB",
      componentSize: 8,
      applyAlpha: true
    }), 25000, "Photoshop не відповів на запит прев’ю за 25 секунд."));
    image = result.imageData;
    previewImage = { width: image.width, height: image.height };
    refW = image.width;
    zoom = 1; panX = 0; panY = 0;
    originalPreviewURI = null; retouchedPreviewURI = null; previewIsRetouched = false;
    hideZoomValue();
    diag(`getPixels OK: ${image.width}×${image.height}, каналів ${image.components}`);
    loadingText.textContent = "Кодую JPEG в самому Photoshop (офіційний шлях)…";
    jpegBase64 = await trace.measure("preview.encodeImageData", () => withTimeout(
      imaging.encodeImageData({ imageData: image, base64: true }),
      20000,
      "encodeImageData не відповів за 20 секунд."
    ));
    });
    if (!getDocument() || getDocument().id !== doc.id) return;
    diag(`encodeImageData OK: ${jpegBase64.length} символів base64 → data:image/jpeg`);
    loadingText.textContent = "Показую прев’ю…";
    photo.style.display = "block";
    layoutPhoto();
    try {
      await trace.measure("preview.jpeg_load", () => smartWaitImage(photo, `data:image/jpeg;base64,${jpegBase64}`, 12000, "A·JPEG dataURI"));
      originalPreviewURI = `data:image/jpeg;base64,${jpegBase64}`;
      diag("Шлях A успішний (офіційний).");
    } catch (errorA) {
      const msgA = errorText(errorA);
      diag(`Шлях A не спрацював: ${msgA}`);
      diag("Пробую запасний шлях B: власний BMP → Blob → objectURL…");
      loadingText.textContent = "Пробую запасний BMP-шлях…";
      const pixelData = await trace.measure("preview.fallback_getData", () => ensureModal(() => withTimeout(image.getData({ chunky: true }), 15000, "Photoshop не передав дані прев’ю за 15 секунд.")));
      diag(`getData OK: ${pixelData.length} байт`);
      const bmpBegan = perfClock();
      const blob = makeBmpBlob(pixelData, image.width, image.height, image.components);
      trace.record("preview.fallback_bmp_encode", perfClock()-bmpBegan, {bytes:blob.size});
      diag(`BMP готовий: ${blob.size} байт`);
      objectUrl = URL.createObjectURL(blob);
      await trace.measure("preview.fallback_bmp_load", () => smartWaitImage(photo, objectUrl, 8000, "B·BMP objectURL"));
      originalPreviewURI = objectUrl;
      diag("Шлях B успішний (запасний).");
    }
    layoutPhoto();
    $("resolutionInfo").textContent = `Оглядове прев’ю ${image.width} × ${image.height} px · оригінал не змінено`;
    loading.style.display = "none";
    showZoomValue();
    diag("Готово · прев’ю показано.");
    setTimeout(() => autoPickPreset("прев’ю"), 900);
    // Новий процес починається явно з BiRefNet, без паралельного авто-пошуку облич.
    if (peoplePanel) peoplePanel.render();
    previewFailed = false;
  } finally {
    try {
      setWorkspaceActivity("preview", null);
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      if (image) {
        const began = perfClock();
        try { image.dispose(); } finally { trace.record("preview.dispose", perfClock()-began); }
      }
    } catch (error) { previewFailed = true; throw error; }
    finally { trace.finish(previewFailed); }
  }
}
async function runPreviewWithLog(doc) {
  const loading = $("loading");
  const loadingText = $("loadingText");
  const retry = $("retryPreview");
  try {
    await drawDocumentPreview(doc);
  } catch (error) {
    const message = errorText(error);
    diag(`ФІНАЛЬНА ПОМИЛКА: ${message}`);
    loadingText.textContent = `Прев’ю не завантажилося: ${message}`;
    retry.style.display = "inline-flex";
    $("resolutionInfo").textContent = "Оригінал не змінено · прев’ю потребує повтору";
    console.error("Retouch Studio preview error", error);
    openLogDrawer();
    toast("Журнал відкрито внизу — натисніть «У файл» і надішліть мені.");
  }
}

/* ---------- Пошук облич ---------- */
function hardClearChildren(el) {
  /* UXP-quirk: replaceChildren іноді МОВЧКИ не спрацьовує → старі елементи
     лишаються і дублюються (рамки «Обличчя 2» двічі, чіпи «1,1,2»). Чистимо
     ТРЬОМА способами і ПЕРЕВІРЯЄМО результат. */
  if (!el) return;
  try { el.replaceChildren(); } catch (_) {}
  try { while (el.firstChild) el.removeChild(el.firstChild); } catch (_) {}
  try { el.innerHTML = ""; } catch (_) {}
  let left = 0;
  try { left = el.children.length; } catch (_) { left = -1; }
  if (left > 0) diag(`УВАГА: не вдалось повністю очистити контейнер (${left} дітей лишилось)`);
}
/* Чистка списку облич: відсіяти шум і фальш-детекції (яскраві плями на кшталт
   лампи/софтбокса), склеїти дублікати (перетин >55%), відсортувати ЗЛІВА НАПРАВО.
   Чіпи збоку = рамки на фото = РЕАЛЬНІ люди. */
function cleanFaceList(faces) {
  const kept = [];
  for (const f of faces || []) {
    const x = +f.x || 0, y = +f.y || 0, w = +f.w || 0, h = +f.h || 0;
    if (w <= 0.01 || h <= 0.01) continue;                          // вироджені
    if (x + w <= 0.03 || x >= 0.97 || y + h <= 0.03 || y >= 0.97) continue;  // на самому краю
    if (w * h < 0.0012) continue;                                  // дрібнота-шум
    let dup = false;
    for (const g of kept) {
      const ix = Math.max(0, Math.min(x + w, g.x + g.w) - Math.max(x, g.x));
      const iy = Math.max(0, Math.min(y + h, g.y + g.h) - Math.max(y, g.y));
      if (ix * iy > 0.50 * Math.min(w * h, g.w * g.h)) { dup = true; break; }
    }
    if (!dup) kept.push({ x, y, w, h }); // координати лише для розташування цифр
  }
  diag(`ОБЛИЧЧЯ: сиро ${(faces || []).length} → чисто ${kept.length} (фальш/дублікати відсіяно)`);
  return kept.sort((a, b) => (a.x - b.x) || ((a.y || 0) - (b.y || 0)));
}
function currentFaceIndex() { return selectedFaces.size ? [...selectedFaces][0] : -1; }
function selectedFaceKey(docId, index) {
  const f = detectedFaces[index];
  return f ? `${docId}:${Math.round(f.x * 1000)}:${Math.round(f.y * 1000)}` : null;
}
function faceProfile(index) { return subjectOverrides[index] || "unknown"; }
function faceProfileLabel(index) { return SUBJECT_UK[faceProfile(index)] || "виберіть вручну"; }
// Пріоритет: над головою, потім ліворуч/праворуч. Усі координати — в
// екранних пікселях: розмір кнопки не змінюється разом із зумом фото.
function faceChipPositions(faces, photo, viewport, size) {
  const gap = 6, placed = [], result = [];
  const intersects = (a, b) => a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
  const bounds = {x: -photo.left, y: -photo.top, w: viewport.w, h: viewport.h};
  const boxes = faces.map(f => ({x:f.x * photo.width, y:f.y * photo.height, w:f.w * photo.width, h:f.h * photo.height}));
  boxes.forEach(box => {
    const x = box.x + box.w / 2 - size / 2;
    const y = box.y - size - gap - box.h * 0.40; // невеликий запас на волосся
    const sideY = box.y + box.h * 0.25 - size / 2;
    const candidates = [{x, y}, {x:box.x - size - gap, y:sideY}, {x:box.x + box.w + gap, y:sideY}];
    let chosen = null;
    for (const p of candidates) {
      const r = {x:p.x, y:p.y, w:size, h:size};
      if (r.x < bounds.x || r.y < bounds.y || r.x + size > bounds.x + bounds.w || r.y + size > bounds.y + bounds.h) continue;
      if (boxes.some(f => intersects(r, f)) || placed.some(f => intersects(r, f))) continue;
      chosen = r; break;
    }
    result.push(chosen);
    if (chosen) placed.push(chosen);
  });
  return result;
}
function positionFaceChips() {
  const wrap = $("faceChips");
  if (!wrap || !lastPhotoRect || !detectedFaces.length) return;
  const positions = faceChipPositions(detectedFaces, lastPhotoRect, frameSize(), 26);
  for (let i = 0; i < wrap.children.length; i++) {
    const chip = wrap.children[i], p = positions[i];
    chip.style.display = p ? "flex" : "none";
    if (p) { chip.style.left = `${Math.round(p.x)}px`; chip.style.top = `${Math.round(p.y)}px`; }
  }
}
function renderFaceChips() {
  const wrap = $("faceChips");
  if (!wrap) return;
  hardClearChildren(wrap);
  wrap.style.display = detectedFaces.length ? "block" : "none";
  detectedFaces.forEach((face, index) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "face-chip" + (selectedFaces.has(index) ? " selected" : "");
    chip.textContent = String(index + 1);
    chip.title = `Людина ${index + 1} · ${faceProfileLabel(index)} — вибрати`;
    chip.setAttribute("aria-label", chip.title);
    chip.addEventListener("pointerdown", e => { if (e.stopPropagation) e.stopPropagation(); });
    chip.addEventListener("mousedown", e => { if (e.stopPropagation) e.stopPropagation(); });
    chip.addEventListener("click", () => toggleFaceSelect(index));
    wrap.appendChild(chip);
  });
  positionFaceChips();
}
function toggleFaceSelect(index) {
  if (retouchBusy || !detectedFaces[index]) return;
  selectedFaces = new Set([index]); // завжди одна людина, повторний клік не вибирає всіх
  diag(`ВИБІР: людина ${index + 1}`);
  renderFaceChips();
  updateSubjectInfo();
  updateStepsPill();
  toast(`Вибрано людину ${index + 1}`);
}
function updateStepsPill() {
  const pill = $("stepsPill");
  if (!pill) return;
  const index = currentFaceIndex();
  pill.textContent = index < 0 ? "Знайдіть та виберіть людину" : `Вибрано людину ${index + 1} · ретуш по одній`;
}
// На фото показуємо тільки цифри, без намальованих рамок.
function showFaceMarkers() {
  layoutPhoto();
  renderFaceChips();
  updateStepsPill();
}
function bytesToBase64(bytes) {
  let binary = "";
  const chunkSize = 0x8000;
  for (let start = 0; start < bytes.length; start += chunkSize) {
    const end = Math.min(start + chunkSize, bytes.length);
    for (let i = start; i < end; i++) binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary);
}
async function findFaces() {
  if (retouchBusy) return;
  const doc = getDocument();
  if (!doc) { toast("Спершу відкрийте фото у Photoshop."); return; }
  if (!localEngineReady) {
    openLogDrawer();
    probeEngine(true);
    toast("Рушій не підключено. Журнал відкрито — там подробиці кожної спроби.");
    return;
  }
  const button = $("findFacesButton");
  button.disabled = true;
  button.textContent = "Шукаю обличчя…";
  diag(`Пошук облич: старт · рушій ${engineUrl}`);
  $("canvasMessage").textContent = "Локальний пошук облич · аналіз оглядового прев’ю";
  let image = null;
  let width = 0, height = 0, payload = null;
  try {
    /* getPixels/getData вимагають модальну область (UXP) */
    await ensureModal(async () => {
    const result = await imaging.getPixels({
      documentID: doc.id,
      targetSize: { width: 1600 },
      colorSpace: "RGB",
      componentSize: 8,
      applyAlpha: true
    });
    image = result.imageData;
    width = image.width; height = image.height;
    diag(`Пошук: getPixels OK ${width}×${height}`);
    const pixels = await image.getData({ chunky: true });
    diag(`Пошук: getData OK ${pixels.length} байт`);
    payload = bytesToBase64(pixels);
    });
    diag(`Пошук: base64 готовий, ${payload.length} символів`);
    const body = JSON.stringify({ width, height, pixels: payload });
    const urls = [engineUrl].concat(ENGINE_URLS.filter(u => u !== engineUrl));
    let lastError = null, data = null, usedUrl = null;
    for (const base of urls) {
      const t3 = Date.now();
      try {
        diag(`Пошук: POST ${base}/detect (${Math.round(body.length / 1024)} КБ, таймаут 90 с)…`);
        const controller = typeof AbortController === "function" ? new AbortController() : null;
        const timer = controller ? setTimeout(() => controller.abort(), 90000) : null;
        let response;
        try {
          response = await fetch(`${base}/detect`, {
            method: "POST",
            headers: { "Content-Type": "text/plain" },
            body,
            signal: controller ? controller.signal : undefined
          });
        } finally { if (timer) clearTimeout(timer); }
        const text = await response.text();
        diag(`Пошук: відповідь HTTP ${response.status} за ${Date.now() - t3} мс · ${text.slice(0, 160)}`);
        let parsed = {};
        try { parsed = JSON.parse(text); } catch (_) { parsed = {}; }
        if (!response.ok || !parsed.ok) throw new Error(parsed.error || `HTTP ${response.status}`);
        data = parsed; usedUrl = base;
        break;
      } catch (error) {
        lastError = error;
        diag(`Пошук: ${base} не спрацював → ${errorText(error)}`);
      }
    }
    if (!data) throw new Error(lastError ? errorText(lastError) : "усі адреси рушія недоступні");
    diag(`Пошук: успіх через ${usedUrl} · детектор: ${data.detector || "?"} · облич: ${(data.faces || []).length}`);
    detectedFaces = cleanFaceList(data.faces || []);   // фільтр шуму/фальш + ЗЛІВА НАПРАВО
    detectedDocId = doc.id;
    subjectOverrides = {};
    /* 1.6.8 (п.2.6): профіль попереднього фото НЕ тягнеться на нове —
       «чоловік» з попереднього портрета не має розмивати жінку на наступному. */
    const subjSel0 = $("subjectSelect");
    if (subjSel0 && subjSel0.value !== "unknown") {
      subjSel0.value = "unknown";
      diag("ПРОФІЛЬ: новий пошук — типи потрібно задати вручну");
    }
    /* Тип людини користувач задає самостійно після вибору цифри. */
    updateSubjectInfo();
    lastSkinRef = null;
    personToken = data.person_token || null;
    personModel = data.person_model || null;
    if (personToken) diag(`Силует людини готовий (${personModel || "модель"}) — шкіра шукатиметься ЛИШЕ всередині силуету (стільчики/тіні/фон відсічені).`);
    else diag("Силует людини: рушій не повернув маску — ретуш працює без силуету (це нормально для 1.0.0-beta).");
    if (data.engine_version && String(data.engine_version) !== "1.0.0-beta") {
      diag(`УВАГА: рушій v${data.engine_version}, а плагін розрахований на 1.0.0-beta — оновіть server.py (HOW_TO_UPDATE.txt у папці рушія).`);
    }
    selectedFaces = new Set(); // людина вибирається тільки вручну натисканням цифри
    updateSubjectInfo();
    setTimeout(() => autoPickPreset("пошук облич"), 400);
    compareHidden = false;
    showFaceMarkers();
    $("canvasMessage").textContent = detectedFaces.length
      ? `Знайдено людей: ${detectedFaces.length} · виберіть одну`
      : "Облич не знайдено на оглядовому прев’ю · фото не змінено";
  } catch (error) {
    diag(`ПОШУК НЕ ВИКОНАНО: ${errorText(error)}`);
    $("canvasMessage").textContent = `Пошук не виконано: ${errorText(error)}`;
    toast("Помилка пошуку облич — подробиці у Журналі.");
    openLogDrawer();
    console.error("Local face detection error", error);
  } finally {
    if (image) image.dispose();
    button.disabled = !localEngineReady || !getDocument();
    button.textContent = "1 · Обличчя";
  }
}

/* Надійне створення шару з ДОВЕДЕНОЮ новизною (закон після інциденту 1.0.0).
   У версії Photoshop користувача batchPlay «make» НЕ повертає ID (лог 1.0.1),
   а doc.createLayer() повертає null — тому вирішує РІЗНИЦЯ списку шарів:
   новим вважається ТІЛЬКИ шар, чого ID немає у списку до створення. Це той
   самий критерій «доведеної новизни ID», тільки не залежний від відповіді
   Photoshop. Якщо довести новизну не вдалося — жодних пікселів, а порожні
   шари цієї спроби прибираємо, щоб не накопичувались прозорі шари. */
async function createPixelLayer(doc, name) {
  const bp = require("photoshop").action.batchPlay;
  const freshLayers = () => { try { return (doc.layers || []).slice(); } catch (_) { return []; } };
  const before = freshLayers();
  const beforeIds = new Set(before.map(l => l.id));
  diag(`createPixelLayer: шарів до створення: ${beforeIds.size}`);
  let results = null;
  try {
    results = await bp([{
      _obj: "make",
      _target: [{ _ref: "layer" }],
      layer: { _obj: "layer", name }
    }], {});
    if (results && results[0]) {
      try { diag(`createPixelLayer: відповідь Photoshop: ${JSON.stringify(results).slice(0, 220)}`); } catch (_) {}
    }
  } catch (error) {
    diag(`createPixelLayer: batchPlay помилка: ${errorText(error)}`);
  }
  /* 1) ID з відповіді: стандартні поля + глибокий пошук будь-якого поля *ID*
        (у частині версій відповідь містить layerID, у частині — нічого). */
  const r0 = results && results[0];
  let claimedId = null;
  if (r0) {
    claimedId = r0.ID || r0.id || r0.layerID || (r0.layer && (r0.layer.ID || r0.layer.id || r0.layer.layerID)) || null;
    if (claimedId == null) {
      try {
        const m = /"(?:ID|layerID)"\s*:\s*(\d+)/.exec(JSON.stringify(results));
        if (m) claimedId = parseInt(m[1], 10);
      } catch (_) {}
    }
    diag(`createPixelLayer: Photoshop повернув ID: ${claimedId}`);
  }
  /* 2) Різниця списків шарів: нові = ті, чого не було до створення. */
  const after = freshLayers();
  const afterById = new Map(after.map(l => [l.id, l]));
  let layer = null;
  const newLayers = after.filter(l => l.id != null && !beforeIds.has(l.id));
  if (newLayers.length === 1) {
    layer = newLayers[0];
  } else if (newLayers.length > 1) {
    const claimed = claimedId != null ? newLayers.find(l => l.id === claimedId) : null;
    layer = claimed || newLayers.reduce((a, b) => ((b.itemIndex || 0) > (a.itemIndex || 0) ? b : a));
    diag(`createPixelLayer: нових шарів ${newLayers.length} — беру верхній id=${layer.id}`);
  }
  /* 3) Доведення новизни: шар існує зараз і його НЕ БУЛО до створення. */
  if (layer && !(layer.id != null && !beforeIds.has(layer.id) && afterById.has(layer.id))) {
    diag(`createPixelLayer: шар id=${layer && layer.id} не пройшов перевірку новизни — відхилено`);
    layer = null;
  }
  /* 4) Якщо batchPlay нічого не створив — запасний шлях doc.createLayer()
        з тією ж перевіркою різниці (шар, якого не було ані до make, ані після). */
  if (!layer) {
    diag("createPixelLayer: пробую запасний шлях doc.createLayer() з перевіркою новизни…");
    try {
      const cand = await doc.createLayer();
      const again = freshLayers();
      const againIds = new Set(again.map(l => l.id));
      const candId = cand && cand.id != null ? cand.id : null;
      const found = (candId != null && againIds.has(candId) && !beforeIds.has(candId))
        ? again.find(l => l.id === candId)
        : again.find(l => l.id != null && !beforeIds.has(l.id) && !afterById.has(l.id));
      if (found) layer = found;
      else diag(`createPixelLayer: запасний шлях не дав доведено нового шару (cand.id=${candId == null ? "null" : candId})`);
    } catch (error) {
      diag(`createPixelLayer: doc.createLayer() помилка: ${errorText(error)}`);
    }
  }
  /* 5) Невдача: прибираємо шари-сироти цієї спроби (вони порожні й прозорі). */
  if (!layer || layer.id == null) {
    try {
      const orphans = freshLayers().filter(l => l.id != null && !beforeIds.has(l.id));
      for (const orph of orphans) {
        try {
          await bp([{ _obj: "delete", _target: [{ _ref: "layer", _id: orph.id }] }], {});
          diag(`createPixelLayer: порожній шар id=${orph.id} видалено (чистка після невдачі)`);
        } catch (_) {}
      }
    } catch (_) {}
    throw new Error("Не вдалося створити й ПІДТВЕРДИТИ новий шар. Пікселі НЕ записувались — ваші шари в безпеці. Спробуйте ще раз або надішліть журнал.");
  }
  diag(`createPixelLayer: новий шар ПІДТВЕРДЖЕНИЙ id=${layer.id} (не існував до створення)`);
  return layer;
}

/* Вирізана людина: оригінальні пікселі Photoshop + alpha перевіреної маски.
   Зелене preview-overlay ніколи не використовується як джерело кольору.
   Запис лише у доведено новий шар; дрібні тайли обмежують споживання пам’яті. */
async function createSelectedPersonLayer(session, person, number) {
  if (retouchBusy) throw new Error("Дочекайтеся завершення ретуші перед створенням шару.");
  const docId = session.docId;
  const assertDocument = () => {
    const doc = getDocument();
    if (!doc || doc.id !== docId) throw new Error("Документ змінився. Поверніться до фото з вибраною людиною.");
    if ((session.documentWidth && Number(doc.width) !== session.documentWidth) ||
        (session.documentHeight && Number(doc.height) !== session.documentHeight)) {
      throw new Error("Розмір документа змінився після пошуку маски. Створіть маску заново.");
    }
    return doc;
  };
  assertDocument();
  const width = person.width, height = person.height;
  if (!Number.isInteger(width) || !Number.isInteger(height) || width < 1 || height < 1 ||
      width * height > 40000000 || width !== session.width || height !== session.height) {
    throw new Error("Розмір маски не відповідає повнорозмірному фото. Повторіть пошук маски.");
  }
  const response = await withTimeout(fetch(`${engineUrl}/workflow/mask_pixels`, {
    method:"POST", headers:{"Content-Type":"text/plain"},
    body:JSON.stringify({mask:person.mask, width, height})
  }), 30000, "Рушій не передав маску для шару");
  if (!response.ok) {
    const message = await response.text();
    throw new Error("Не вдалося прочитати маску: " + message.slice(0, 250));
  }
  const buffer = await withTimeout(response.arrayBuffer(), 30000, "Не отримано пікселі маски");
  if (buffer.byteLength !== 8 + width * height) throw new Error("Обрізана відповідь із маскою");
  const header = new DataView(buffer);
  if (header.getUint32(0, true) !== width || header.getUint32(4, true) !== height) {
    throw new Error("Рушій повернув інший розмір маски");
  }
  const alpha = new Uint8Array(buffer, 8);
  const origin = session.sourceBounds || {left:0, top:0};
  const left = Math.round(origin.left || 0), top = Math.round(origin.top || 0);
  await ensureModal(async () => {
    const doc = assertDocument();
    const layer = await createPixelLayer(doc, `Людина ${number} · без фону`);
    try {
      const tileSize = 1024;
      for (let y = 0; y < height; y += tileSize) {
        const h = Math.min(tileSize, height - y);
        for (let x = 0; x < width; x += tileSize) {
          const w = Math.min(tileSize, width - x);
          let hasAlpha = false;
          for (let row = 0; row < h && !hasAlpha; row++) {
            const offset = (y + row) * width + x;
            for (let col = 0; col < w; col++) if (alpha[offset + col]) { hasAlpha = true; break; }
          }
          if (!hasAlpha) continue;
          let source = null, output = null;
          try {
            assertDocument();
            const tile = await imaging.getPixels({documentID:docId,
              sourceBounds:{left:left+x, top:top+y, right:left+x+w, bottom:top+y+h},
              colorSpace:"RGB", componentSize:8, applyAlpha:false});
            source = tile.imageData;
            if (source.width !== w || source.height !== h || ![3,4].includes(source.components) ||
                (tile.sourceBounds && (tile.sourceBounds.left !== left+x || tile.sourceBounds.top !== top+y))) {
              throw new Error("Photoshop повернув іншу геометрію тайла — шар скасовано, щоб не змістити людину.");
            }
            const pixels = await source.getData({chunky:true});
            const rgba = new Uint8Array(w * h * 4), components = source.components;
            for (let row = 0; row < h; row++) for (let col = 0; col < w; col++) {
              const i = row*w+col, input = i*components, dest = i*4;
              rgba[dest] = pixels[input]; rgba[dest+1] = pixels[input+1]; rgba[dest+2] = pixels[input+2];
              const maskAlpha = alpha[(y+row)*width+x+col];
              rgba[dest+3] = components === 4 ? Math.round(maskAlpha * pixels[input+3] / 255) : maskAlpha;
            }
            const options = {width:w, height:h, components:4, colorSpace:"RGB"};
            if (source.colorProfile) options.colorProfile = source.colorProfile;
            output = await imaging.createImageDataFromBuffer(rgba, options);
            await imaging.putPixels({documentID:docId, layerID:layer.id, imageData:output,
              targetBounds:{left:left+x, top:top+y}, replace:false});
          } finally {
            if (output) output.dispose();
            if (source) source.dispose();
          }
        }
        setWorkspaceActivity("workflow", `Створення шару людини… ${Math.round((y+h)/height*100)}%`);
      }
      diag(`ШАР ВИДІЛЕНОГО: людина ${number}, новий шар id=${layer.id}, оригінальні шари не змінено.`);
    } catch (error) {
      // Видаляємо тільки створений цією операцією шар, ніколи не вихідні шари.
      try { await layer.delete(); }
      catch (_) { diag(`Не вдалося прибрати неповний шар id=${layer.id}; його можна видалити вручну.`); }
      throw error;
    }
  }, "Retouch Studio · шар виділеної людини");
}

/* ---------- Тестова копія документа (duplicate за ID; активність не важлива) ---------- */
async function createTestDocument() {
  const orig = getDocument();
  if (!orig) { toast("Спершу відкрийте фото у Photoshop."); return; }
  diag("ТЕСТ-КОПІЯ: duplicate документа + зменшення до 1800 px…");
  const button = $("testDocButton");
  button.disabled = true;
  try {
    let newId = null;
    /* КРИТИЧНО: batchPlay duplicate НЕ повертає ID — як і зі шарами,
       шукаємо копію за РІЗНИЦЕЮ списку документів до/після створення. */
    const beforeDocIds = new Set((app.documents || []).map(d => d.id));
    await withTimeout(core.executeAsModal(async () => {
      const bp = require("photoshop").action.batchPlay;
      const results = await bp([{ _obj: "duplicate", _target: [{ _ref: "document", _enum: "ordinal", _value: "targetEnum" }] }], {});
      const r0 = results && results[0];
      newId = r0 ? (r0.documentID || (r0.document && (r0.document._id || r0.document.documentID))) : null;
    }), 60000, "Photoshop не створив копію за 60 с.");
    if (!newId) {
      const added = (app.documents || []).filter(d => !beforeDocIds.has(d.id));
      if (added.length) newId = added[0].id;
    }
    if (!newId) {
      const cand = getDocument();
      if (cand && cand.id !== orig.id) newId = cand.id;
    }
    if (!newId) throw new Error("Photoshop не повернув ID копії документа (див. журнал).");
    await withTimeout(core.executeAsModal(async () => {
      const bp = require("photoshop").action.batchPlay;
      const srcW = Math.round(Number(orig.width) || 0);
      const srcH = Math.round(Number(orig.height) || 1);
      const iw = Math.min(1800, Math.max(64, srcW));
      const ih = Math.max(1, Math.round(iw * srcH / Math.max(1, srcW)));
      const targetRef = [{ _ref: "document", _id: newId }];
      await bp([{ _obj: "select", _target: targetRef }], {});
      if (iw !== srcW) {
        /* imageSize ЗАВИЖДО з _target на копію — оригінал гарантовано не змінюється */
        await bp([{
          _obj: "imageSize", _target: targetRef,
          width: { _unit: "pixelsUnit", _value: iw },
          height: { _unit: "pixelsUnit", _value: ih }
        }], {});
      }
    }), 60000, "Photoshop не створив копію за 60 с.");
    let newDoc = null;
    try { newDoc = (app.documents || []).find(d => d.id === newId) || null; } catch (_) {}
    if (!newDoc) { const cand = getDocument(); if (cand && cand.id === newId) newDoc = cand; }
    if (!newDoc) throw new Error(`Копію створено (id=${newId}), але не знайшов її у списку документів.`);
    const finalW = Math.round(Number(newDoc.width) || 0);
    const finalH = Math.round(Number(newDoc.height) || 0);
    diag(`ТЕСТ-КОПІЯ: готово — «${newDoc.name}» ${finalW}×${finalH} (id=${newId}). Оригінал «${orig.name}» недоторканий.`);
    toast(`Тестова копія готова: «${newDoc.name}» ${finalW}×${finalH}. Тепер «1 · Обличчя» → «3 · Ретуш шкіри».`);
    $("canvasMessage").textContent = "Тестова копія готова · «1 · Обличчя» → «3 · Ретуш шкіри»";
    detectedFaces = []; detectedDocId = null; selectedFaces = new Set();
    personToken = null; personModel = null; lastSkinRef = null;
    lastRetouchLayers = []; compareHidden = false;
      renderFaceChips();
    updateStepsPill();
    runPreviewWithLog(newDoc);
  } catch (error) {
    diag(`ТЕСТ-КОПІЯ ПОМИЛКА: ${errorText(error)}`);
    toast(`Не вдалося створити тестову копію: ${errorText(error)}`);
    openLogDrawer();
  } finally {
    button.disabled = false;
  }
}

/* POST /retouch-skin з повторними спробами: UXP fetch іноді влучає у
   закрите з'єднання («Network request failed») — тоді пробуємо ще раз
   і решту адрес рушія. */
/* UXP не має TextDecoder — сумісний ручний декодер UTF-8 (кирилиця = 2 байти). */
function utf8Decode(u8) {
  let out = "";
  let i = 0;
  while (i < u8.length) {
    const c = u8[i];
    if (c < 0x80) { out += String.fromCharCode(c); i += 1; }
    else if (c < 0xE0) { out += String.fromCharCode(((c & 0x1F) << 6) | (u8[i + 1] & 0x3F)); i += 2; }
    else if (c < 0xF0) {
      out += String.fromCharCode(((c & 0x0F) << 12) | ((u8[i + 1] & 0x3F) << 6) | (u8[i + 2] & 0x3F));
      i += 3;
    } else {
      let cp = ((c & 0x07) << 18) | ((u8[i + 1] & 0x3F) << 12) | ((u8[i + 2] & 0x3F) << 6) | (u8[i + 3] & 0x3F);
      cp -= 0x10000;
      out += String.fromCharCode(0xD800 + (cp >> 10), 0xDC00 + (cp & 0x3FF));
      i += 4;
    }
  }
  return out;
}

/* Бінарна відповідь рушія (contract 2): [RS02][u32 metaLen][u32 blobs][meta JSON][RGBA шари].
   Економимо ~2.7× пам'яті порівняно з base64-JSON. */
function parseBinaryRetouch(buf) {
  const u8 = new Uint8Array(buf);
  if (u8.length < 12) throw new Error("бінарна відповідь рушія занадто мала");
  const magic = String.fromCharCode(u8[0], u8[1], u8[2], u8[3]);
  if (magic !== "RS02") throw new Error(`невідома бінарна відповідь рушія: «${magic}»`);
  const dv = new DataView(buf);
  const metaLen = dv.getUint32(4, true);
  const blobCount = dv.getUint32(8, true);
  const metaBytes = u8.subarray(12, 12 + metaLen);
  const meta = JSON.parse(typeof TextDecoder === "function"
    ? new TextDecoder("utf-8").decode(metaBytes)
    : utf8Decode(metaBytes));
  const layers = meta.layers || [];
  if (layers.length !== blobCount) throw new Error(`рушій: шарів у meta ${layers.length}, а блоків ${blobCount}`);
  const base = 12 + metaLen;
  for (const L of layers) {
    if (base + L.offset + L.length > u8.length) throw new Error(`рушій: обрізані дані шару «${L.id}»`);
    L.bytes = u8.subarray(base + L.offset, base + L.offset + L.length);   // вид без копіювання
  }
  return meta;
}

async function postRetouch(body) {
  const urls = [engineUrl].concat(ENGINE_URLS.filter(u => u !== engineUrl));
  let lastError = null;
  for (let attempt = 1; attempt <= 2; attempt++) {
    for (const base of urls) {
      const t0 = Date.now();
      const controller = typeof AbortController === "function" ? new AbortController() : null;
      const timer = controller ? setTimeout(() => controller.abort(), 180000) : null;
      try {
        diag(`РЕТУШ: POST ${base}/retouch-skin (спроба ${attempt}, ${Math.round(body.length / 1024)} КБ)…`);
        const response = await fetch(`${base}/retouch-skin`, {
          method: "POST",
          headers: { "Content-Type": "text/plain" },
          body, signal: controller ? controller.signal : undefined
        });
        const ctype = (response.headers.get("Content-Type") || "").toLowerCase();
        if (!response.ok) {
          const text = await response.text();
          lastError = new Error(`HTTP ${response.status}: ${text.slice(0, 200)}`);
          diag(`РЕТУШ: помилка HTTP ${response.status}: ${text.slice(0, 160)}`);
          continue;
        }
        let data;
        if (ctype.indexOf("octet-stream") !== -1) {
          const buf = await response.arrayBuffer();
          data = parseBinaryRetouch(buf);
          diag(`РЕТУШ: відповідь HTTP 200 (RS02, ${Math.round(buf.byteLength / 1024)} КБ) за ${Date.now() - t0} мс`);
        } else {
          const text = await response.text();
          diag(`РЕТУШ: відповідь HTTP 200 (JSON, ${Math.round(text.length / 1024)} КБ) за ${Date.now() - t0} мс`);
          data = JSON.parse(text);
        }
        if (!data.ok) { lastError = new Error(data.error || "рушій повернув помилку"); continue; }
        return data;
      } catch (error) {
        lastError = error;
        diag(`РЕТУШ: ${base} не відповів (${errorText(error)}) — пробую іншу адресу/спробу…`);
      } finally { if (timer) clearTimeout(timer); }
    }
    if (attempt === 1) await new Promise(r => setTimeout(r, 700));
  }
  throw lastError || new Error("Рушій не відповів на /retouch-skin");
}

/* ---------- Намальовані пензлем зони -> прямокутники для ретуші ---------- */
function gatherPaintedZones() {
  /* Беремо лише точки ПЕНЗЛЯ (стирка видаляє точки зі штрихів, тож маска
     завжди актуальна). Клітина 0.022 фото (~2.2% ширини) -> злиті сусідні
     клітини = прямокутник-зона. Руки/ноги користувач малює саме там, де
     видно шкіру — плагін не вгадує. */
  const dots = [];
  (strokes || []).forEach(st => { if (st.mode === "brush") (st.dots || []).forEach(d => dots.push(d)); });
  if (!dots.length || !lastPhotoRect) return [];
  const cell = 0.022;
  const cells = new Set();
  for (const d of dots) {
    if (typeof d.x !== "number" || typeof d.y !== "number") continue;
    const cx = Math.floor(d.x / cell), cy = Math.floor(d.y / cell);
    const rFrac = (d.d / 2) / Math.max(1, lastPhotoRect.width);
    const r = Math.max(0, Math.min(6, Math.round(rFrac / cell)));
    for (let ox = -r; ox <= r; ox++) for (let oy = -r; oy <= r; oy++) {
      if (ox * ox + oy * oy <= r * r + 0.01) cells.add((cx + ox) + "," + (cy + oy));
    }
  }
  if (!cells.size) return [];
  const seen = new Set();
  const rects = [];
  const clamp01 = v => Math.min(1, Math.max(0, v));
  for (const key of Array.from(cells)) {
    if (seen.has(key)) continue;
    const stack = [key];
    seen.add(key);
    let minx = Infinity, miny = Infinity, maxx = -Infinity, maxy = -Infinity;
    while (stack.length) {
      const cur = stack.pop();
      const [cx, cy] = cur.split(",").map(Number);
      if (cx < minx) minx = cx; if (cx > maxx) maxx = cx;
      if (cy < miny) miny = cy; if (cy > maxy) maxy = cy;
      [[1,0],[-1,0],[0,1],[0,-1]].forEach(([dx, dy]) => {
        const nk = (cx + dx) + "," + (cy + dy);
        if (cells.has(nk) && !seen.has(nk)) { seen.add(nk); stack.push(nk); }
      });
    }
    const pad = 0.01;
    rects.push({
      x: clamp01(minx * cell - pad),
      y: clamp01(miny * cell - pad),
      w: Math.min(1 - clamp01(minx * cell - pad), (maxx - minx + 1) * cell + 2 * pad),
      h: Math.min(1 - clamp01(miny * cell - pad), (maxy - miny + 1) * cell + 2 * pad)
    });
  }
  rects.sort((a, b) => b.w * b.h - a.w * a.h);
  return rects.slice(0, 8);
}

/* Experimental mask-bound native retouch. The former rectangle-only path stays disabled. */
async function retouchSkinTest() {
  if (peoplePanel) await peoplePanel.retouchSelected();
}

/* ---------- До / Після: показати або приховати шар результату ---------- */
/* ПІСЛЯ ретуші: показати у вікні плагіна композит документу (з шарами ретуші).
   Тепер «До / Після» перемикає прев'ю плагіна ОРИГІНАЛ ↔ РЕЗУЛЬТАТ. */
async function refreshRetouchPreview(doc, silent) {
  if (!doc) return;
  const log = (m) => { if (!silent) diag(m); };
  try {
    log("ПІСЛЯ: зчитую композит документу для прев’ю результату…");
    const jpegBase64 = await ensureModal(async () => {
      const result = await withTimeout(imaging.getPixels({
        documentID: doc.id, targetSize: { width: 2000 },
        colorSpace: "RGB", componentSize: 8, applyAlpha: true
      }), 30000, "Photoshop не відповів на запит композита за 30 с.");
      const image = result.imageData;
      try {
        return await withTimeout(
          imaging.encodeImageData({ imageData: image, base64: true }),
          20000, "encodeImageData (композит) не відповів за 20 с."
        );
      } finally { try { image.dispose(); } catch (_) {} }   // 1.6.8 (п.2.8): без витоку буферів
    });
    retouchedPreviewURI = `data:image/jpeg;base64,${jpegBase64}`;
    const photo = $("photoImage");
    photo.style.display = "block";
    await smartWaitImage(photo, retouchedPreviewURI, 12000, "RS·композит dataURI");
    previewIsRetouched = true;
    log("ПІСЛЯ: прев’ю показує результат. «До / Після» перемикає оригінал ↔ результат.");
  } catch (error) {
    log(`ПІСЛЯ: прев’ю результату не вдалось (${errorText(error)}) — результат дивіться у документі Photoshop.`);
  }
}

/* ЖИВІ ПОВЗУНКИ: під час тяги оновлюємо і прев'ю плагіна (із невеликим
   debounce, бо зчитування композита ~1 с), не лише шари в Photoshop. */
let previewRefreshTimer = null;
function scheduleRetouchPreviewRefresh() {
  if (!lastRetouchLayers.length) return;
  if (previewRefreshTimer) clearTimeout(previewRefreshTimer);
  previewRefreshTimer = setTimeout(() => {
    previewRefreshTimer = null;
    const doc = getDocument();
    if (doc && retouchedPreviewURI) refreshRetouchPreview(doc, true);
  }, 400);
}

async function toggleCompare() {
  const doc = getDocument();
  const session = peoplePanel && peoplePanel.getState();
  if (session && nativeRetouch.hasResult(session)) {
    if (peoplePanel.isBusy()) { toast("Дочекайтеся завершення завдання"); return; }
    try {
      const visible=await nativeRetouch.compare(session);
      await refreshRetouchPreview(doc,true);
      $("canvasMessage").textContent=visible ? "ПІСЛЯ · вибрана людина" : "ДО · ретуш вибраної людини прихована";
      toast(visible ? "ПІСЛЯ: вибрана модель показана" : "ДО: ретуш цієї людини прихована");
    } catch(error) { toast(errorText(error)); }
    return;
  }
  if (!doc || !lastRetouchLayers.length) {
    toast("Спершу зробіть «Ретуш шкіри» — тоді «До / Після» перемкне оригінал ↔ результат.");
    return;
  }
  try {
    await core.executeAsModal(async () => {
      const bp = require("photoshop").action.batchPlay;
      for (const layerId of lastRetouchLayers) {
        await bp([{
          _obj: "set",
          _target: [{ _ref: "layer", _id: layerId }],
          to: { _obj: "layer", visible: compareHidden }
        }], {});
      }
    });
    compareHidden = !compareHidden;
    /* Синхронно перемикаємо і прев’ю плагіна: ПІСЛЯ = композит, ДО = оригінал. */
    const photo = $("photoImage");
    if (photo && retouchedPreviewURI) {
      const wantRetouched = !compareHidden;
      if (wantRetouched !== previewIsRetouched) {
        const uri = wantRetouched ? retouchedPreviewURI : originalPreviewURI;
        if (uri) {
          photo.style.display = "block";
          try { await smartWaitImage(photo, uri, 12000, "До/Після прев’ю"); previewIsRetouched = wantRetouched; }
          catch (e) { diag(`ДО/ПІСЛЯ: прев’ю не перемкнулось (${errorText(e)})`); }
        }
      }
    }
    toast(compareHidden ? "ДО: результат приховано — бачите оригінал." : "ПІСЛЯ: результат показано.");
    $("canvasMessage").textContent = compareHidden
      ? "ДО — бачите оригінал без ретуші"
      : "ПІСЛЯ — бачите результат ретуші";
  } catch (error) {
    diag(`ДО/ПІСЛЯ помилка: ${errorText(error)}`);
    toast(`Не вдалося перемкнути: ${errorText(error)}`);
  }
}

/* ---------- Вікно ---------- */
function syncWorkspaceSize() {
  const shell = document.querySelector(".workspace");
  if (!shell || dialog.style.display === "none") return;
  /* Панель = вікно: розміри беремо з html/body (панель керує ними сама),
     внутрішній контейнер заповнює 100% — ніяких fixed-підводних каменів. */
  const w = Math.max(300, window.innerWidth || document.documentElement.clientWidth || 0);
  const h = Math.max(320, window.innerHeight || document.documentElement.clientHeight || 0);
  shell.style.width = `${w}px`;
  shell.style.height = `${h}px`;
  layoutPhoto();
}
async function openWorkspace() {
  const doc = getDocument();
  if (!doc) {
    setPanelState();
    /* Продовжуємо: робочий простір відкривається і без фото — з підказкою. */
  }
  currentDocument = doc;
  /* ПАНЕЛЬ = РОБОЧЕ ВІКНО: жодних окремих діалогів. Панель можна розтягнути
     на пів екрана чи прикріпити до краю — фото і повзунки завжди поруч. */
  const launcher = document.querySelector(".launcher");
  if (launcher) launcher.style.display = "none";
  /* Явно керуємо видимістю через style (надійніше за клас: інлайн-стилі
     перебивають CSS і саме вони дали "чорний квадрат" у 1.2.2/1.2.3). */
  dialog.style.display = "block";
  document.body.classList.add("ws-open");
  syncWorkspaceSize();
  setTimeout(syncWorkspaceSize, 60);
  setTimeout(syncWorkspaceSize, 250);
  await checkLocalEngine();
  previewImage = null;
  refW = null;
  if (hiResTimer) { clearTimeout(hiResTimer); hiResTimer = null; }
  detectedFaces = [];
  detectedDocId = null;
  selectedFaces = new Set();
  updateSubjectInfo();
  personToken = null;
  personModel = null;
  lastSkinRef = null;
  if (!doc || effectLayersDocId !== doc.id) { lastRetouchLayers = []; compareHidden = false; }
  renderFaceChips();
  updateStepsPill();
  strokes = [];
  redoStack = [];
  currentStroke = null;
  maskLayerEl().replaceChildren();
  $("workspaceDocName").textContent = doc ? `· ${doc.name || "відкритий документ"}` : "";
  $("loadingText").textContent = doc ? "Читаю прев’ю з Photoshop…" : "Чекаю на фото…";
  $("retryPreview").style.display = "none";
  $("loading").style.display = "block";
  $("photoImage").style.display = "none";
  $("maskLayer").style.display = "block";
  setTimeout(() => {
    syncWorkspaceSize();
    if (doc) runPreviewWithLog(doc);
    else {
      $("loading").style.display = "none";
      $("canvasMessage").textContent = "Відкрийте фото у Photoshop — прев’ю з’явиться тут саме.";
    }
  }, 120);
}

/* Closing the workspace keeps the current masks and native source. */
function closeWorkspacePanel() {
  engineActivation.hide();
  hideZoomValue();
  // Closing the workspace preserves masks and retouch model-switching state.
  dialog.style.display = "none";
  dialog.classList.remove("open");
  document.body.classList.remove("ws-open");
  const launcher = document.querySelector(".launcher");
  if (launcher) launcher.style.display = "flex";
  if (hiResTimer) { clearTimeout(hiResTimer); hiResTimer = null; }
}

/* ---------- Події ---------- */
$("openWorkspace").addEventListener("click", () => { activatePanelEngine(); openWorkspaceOnce("натискання кнопки"); });
$("refreshDoc").addEventListener("click", setPanelState);
$("retryPreview").addEventListener("click", () => {
  const doc = getDocument();
  if (doc) { $("loading").style.display = "block"; runPreviewWithLog(doc); }
});
setInterval(() => {
  currentDocument = getDocument();
  if (peoplePanel) peoplePanel.sync();
  if (currentDocument && previewDocId !== currentDocument.id && isWorkspaceOpen()) {
    previewImage = null;
    runPreviewWithLog(currentDocument);
  }
  checkLocalEngine();
  // Observation only: opening/changing a photo NEVER opens the workspace.
  // Closing it stays closed; there is no timed auto-reopen.
  /* Якщо велике вікно відкрите без прев'ю і фото з'явилося (або користувач
     переключив документ) — читаємо прев'ю автоматично. */
  const ws = $("workspace");
  const loadingEl = $("loading");
  if (ws && ws.style.display !== "none" && currentDocument && !previewImage && loadingEl && loadingEl.style.display !== "block") {
    runPreviewWithLog(currentDocument);
  }
}, 4000);
window.addEventListener("resize", syncWorkspaceSize);
const closeWindowBtn = $("closeWindow");
if (closeWindowBtn) closeWindowBtn.addEventListener("click", closeWorkspacePanel);   /* хрестик прибрано: закриття — рідний × Photoshop на панелі */
$("cancelButton").addEventListener("click", async () => {
  /* 2.0.3: «Скасувати всі дії» — чисте скидання сеансу, вікно залишається.
     Закриття вікна зберігає маски й результат. */
  if (peoplePanel && peoplePanel.resetAll && await peoplePanel.resetAll())
    toast("Сеанс очищено. Шари ретуші приховано, не видалено. Можна почати з нуля.");
});
function updatePresetTitle() {
  const select = $("presetSelect");
  const option = select.options && select.options[select.selectedIndex];
  select.title = option ? `Пресет: ${option.textContent}` : "Пресет ретуші";
}
$("presetSelect").addEventListener("change", event => { updatePresetTitle(); usePreset(event.target.value); });
$("autoPresetToggle").addEventListener("change", event => { if (event.target.checked) autoPickPreset("увімкнення Авто"); });
updatePresetTitle();
document.querySelectorAll(".setting-slider").forEach(input => input.addEventListener("input", () => onSliderLive(input)));
const mixSliderEl = $("mixSlider");
if (mixSliderEl) mixSliderEl.addEventListener("input", event => {
  $("mixValue").textContent = `${event.target.value}%`;
  const doc = getDocument();
  if (doc && lastRetouchLayers.length) refreshAllOpacities(doc).then(() => scheduleRetouchPreviewRefresh()).catch(() => {});
});

/* Журнал */
$("logDrawerButton").addEventListener("click", () => {
  if ($("logDrawer").classList.contains("show")) closeLogDrawer(); else openLogDrawer();
});
/* ⚙ Налаштування: бекап/відновлення повзунків (перенесено з бічної панелі) */
$("settingsButton").addEventListener("click", () => {
  const drawer = $("settingsDrawer");
  if (drawer) drawer.classList.toggle("show");
});
function updateSubjectInfo() {
  if (peoplePanel) { peoplePanel.showProfile(); return; }
  const info = $("subjectInfo"), sel = $("subjectSelect"), section = $("subjectGroup");
  if (!info || !sel) return;
  const index = currentFaceIndex();
  if (section) section.style.display = index < 0 ? "none" : "block";
  sel.disabled = index < 0 || retouchBusy;
  sel.value = index < 0 ? "unknown" : faceProfile(index);
  info.style.display = "block";
  info.textContent = index < 0 ? "Спочатку знайдіть і виберіть людину на фото." :
    `Людину ${index + 1} вибрано. ${faceProfile(index) === "unknown" ? "Тип (жінка, чоловік, дитина) поки треба обрати вручну." : "Тип: " + faceProfileLabel(index) + " (вручну)."}`;
}
$("subjectSelect").addEventListener("change", (e) => {
  const index = currentFaceIndex();
  if (index < 0 || retouchBusy) return;
  if (e.target.value === "unknown") delete subjectOverrides[index];
  else subjectOverrides[index] = e.target.value;
  diag(`ПРОФІЛЬ: людина ${index + 1} → ${e.target.value}`);
  updateSubjectInfo();
  renderFaceChips();
});
$("previewMaskButton").addEventListener("click", () => {
  if (peoplePanel) peoplePanel.toggleMask();
});
$("closeSettingsButton").addEventListener("click", () => {
  const drawer = $("settingsDrawer");
  if (drawer) drawer.classList.remove("show");
});
$("copyLogButton").addEventListener("click", copyDiagLog);
$("saveLogButton").addEventListener("click", saveLogToFile);
$("probeEngineButton").addEventListener("click", () => { openLogDrawer(); probeEngine(true); });
$("closeLogButton").addEventListener("click", closeLogDrawer);

/* Зум лише коліщатком і гарячими клавішами — без кнопок у шапці. */
try {
  let wheelSeen = false;
  frameEl.addEventListener("wheel", (event) => {
    if (!wheelSeen) { wheelSeen = true; diag("wheel: подію коліщатка отримано — зум працює."); }
    if (event.preventDefault) event.preventDefault();
    const delta = event.deltaY || 0;
    if (!delta) return;
    const factor = delta < 0 ? 1.12 : 1 / 1.12;
    setZoom(zoom * factor, localPoint(event));
  }, { passive: false });
  diag("Коліщатко миші для зуму підключено.");
} catch (error) {
  diag(`Коліщатко недоступне (${errorText(error)}) — масштабуйте гарячими клавішами Ctrl+- / Ctrl+`);
}

/* 2.0.35: основний шлях — click на стабільному прозорому колі у фреймі фото.
   Немає document capture або вибору на down; запасний hit-test лише на click. */
function handlePersonMarkerEvent(event) {
  if (event.type !== "click" || !peoplePanel || !isWorkspaceOpen()) return false;
  const point = localPoint(event);
  const handled = peoplePanel.handleMarkerEvent(event) || !!(point && peoplePanel.pickMarker(point));
  if (peoplePanel.reportMarkerInput) peoplePanel.reportMarkerInput(event, point, handled);
  if (!handled) return false;
  dragging = null;
  if (event.stopPropagation) event.stopPropagation();
  return true;
}
frameEl.addEventListener("click", handlePersonMarkerEvent);

/* Перетягування (панорама) + малювання маски */
const DOWN_EVENT = ("onpointerdown" in frameEl) ? "pointerdown" : "mousedown";
const MOVE_EVENT = ("onpointermove" in window) ? "pointermove" : "mousemove";
const UP_EVENT = ("onpointerup" in window) ? "pointerup" : "mouseup";
frameEl.addEventListener(DOWN_EVENT, (event) => {
  const point = localPoint(event);
  if (!point) return;
  if (peoplePanel && peoplePanel.isMarkerPoint(point)) return;
  if (peoplePanel && peoplePanel.place(point)) { event.preventDefault(); return; }
  if (brushMode) {
    const fraction = photoFraction(point);
    if (!fraction) return;
    currentStroke = { mode: brushMode, dots: [] };
    if (brushMode === "brush") addDot(fraction, brushSize, currentStroke);
    else eraseAt(point);
  } else {
    dragging = { sx: point.x, sy: point.y, panX0: panX, panY0: panY };
  }
  if (event.preventDefault) event.preventDefault();
});
window.addEventListener(MOVE_EVENT, (event) => {
  const point = localPoint(event);
  if (!point) return;
  if (dragging) {
    panX = dragging.panX0 + (point.x - dragging.sx);
    panY = dragging.panY0 + (point.y - dragging.sy);
    layoutPhoto();
  } else if (currentStroke) {
    if (currentStroke.mode === "erase") {
      eraseAt(point);
    } else {
      const fraction = photoFraction(point);
      if (!fraction) return;
      const dots = currentStroke.dots;
      const last = dots.length ? dots[dots.length - 1] : null;
      const minStep = Math.max(3, brushSize * 0.3);
      if (last && lastPhotoRect) {
        const dx = (fraction.x - last.x) * lastPhotoRect.width;
        const dy = (fraction.y - last.y) * lastPhotoRect.height;
        if (Math.sqrt(dx * dx + dy * dy) < minStep) return;
      }
      addDot(fraction, brushSize, currentStroke);
    }
  }
});
window.addEventListener(UP_EVENT, () => {
  if (dragging) dragging = null;
  if (currentStroke) {
    if (currentStroke.dots.length) { strokes.push(currentStroke); redoStack = []; }
    currentStroke = null;
  }
});

/* Гарячі клавіші, як у Фотошоп (кнопки пензля/стерки/скаргування прибрано):
   Ctrl+Z — скасуювати останню дію, Ctrl+Y або Ctrl+Shift+Z — повернути дію. */
try {
  window.addEventListener("keydown", (event) => {
    const key = event.key || "";
    const code = event.code || "";
    const ctrl = event.ctrlKey || event.metaKey;
    if (!ctrl) return;
    if (key === "z" || code === "KeyZ") {
      if (event.shiftKey) {
        /* Ctrl+Shift+Z — повернути дію (як у Фотошоп) */
        event.preventDefault();
        const stroke = redoStack.pop();
        if (!stroke) { toast("Немає дій для повернення."); return; }
        redoStroke(stroke);
        strokes.push(stroke);
        toast("Дію повернуто.");
      } else {
        /* Ctrl+Z — скасуювати останню дію */
        event.preventDefault();
        const stroke = strokes.pop();
        if (!stroke) { toast("Немає дій для скасування."); return; }
        undoStroke(stroke);
        redoStack.push(stroke);
        toast(stroke.mode === "brush" ? "Штрих маски скасовано." : "Стирання скасовано.");
      }
    } else if (key === "y" || code === "KeyY") {
      /* Ctrl+Y — повернути дію (варіант Фотошоп) */
      event.preventDefault();
      const stroke = redoStack.pop();
      if (!stroke) { toast("Немає дій для повернення."); return; }
      redoStroke(stroke);
      strokes.push(stroke);
      toast("Дію повернуто.");
    }
  });
  diag("Гарячі клавіші Ctrl+Z (скаргування) і Ctrl+Y / Ctrl+Shift+Z (повернення) підключено.");
} catch (error) {
  diag(`Гарячі клавіші недоступні (${errorText(error)})`);
}

/* Автозапуск рушія: кнопка в панелі прибрана. Після одноразового
   REGISTER_START_BUTTON.bat рушій стартує САМ при вході Windows (автозапуск
   у реєстрі) — папку відкривати більше не треба. UXP не вміє запускати
   процеси сам, тому одноразова реєстрація залишається єдиним кроком. */

$("compareButton").addEventListener("click", toggleCompare);
$("findFacesButton").addEventListener("click", () => {
  // 2.0.3: «1 · Обличчя» = загальна маска BiRefNet. Якщо вже є — кажемо, що треба скасувати й почати з нуля.
  if (peoplePanel && peoplePanel.hasSessionMask()) {
    toast("Загальна маска вже створенна. Щоб почати з нуля — «Скасувати всі дії».");
    return;
  }
  // Кнопка пошуку прибрана — авто-пошук викличемо напряму.
  if (peoplePanel && peoplePanel.autoDetect) peoplePanel.autoDetect(true);
});
$("applyButton").addEventListener("click", () => {
  if (peoplePanel && peoplePanel.isBusy()) { toast("Дочекайтеся завершення поточної операції."); return; }
  if (!localEngineReady) { recoverEngine(); return; }   // «Перевірити рушій» = перевірка/відновлення рушія
  retouchSkinTest();
});
/* 2.0.3: збільшення/зменшення з ярукою, як у Photoshop — Ctrl+- і Ctrl+. (Ctrl+=). */
document.addEventListener("keydown", (event) => {
  try {
    const mod = event.ctrlKey || event.metaKey;
    if (!mod) return;
    const key = event.key;
    if (key === "-" || key === "_") {
      event.preventDefault();
      setZoom(zoom / 1.2);
    } else if (key === "+" || key === "=" || key === ".") {
      event.preventDefault();
      setZoom(zoom * 1.2);
    }
  } catch (_) {}
});

/* ---------- Бекап / Відновлення налаштувань повзунків (через рушій на диск) ---------- */
async function ensureEngineReady() {
  if (localEngineReady && engineUrl) {
    // 2.0.3: перевіряємо не лише «є рушій», а й що це НОВИЙ рушій 2.0.3.
    // Старий 1.7.5 на порту 8765 дає 404 на /workflow/start → UXP «Network
    // request failed» без пояснення. Тому блокуємо виклик із зрозумілою
    // повідомленням, якщо версія не супадає.
    if (engineBuild && COMPATIBLE_ENGINE_BUILDS.indexOf(engineBuild) === -1) {
      throw new Error(`Рушій на порту 8765 — версія ${engineBuild}, а потрібна ${COMPATIBLE_ENGINE_BUILDS[0]}. Оновіть усю local_engine до 2.0.35, один раз зупиніть старий рушій через STOP_LOCAL_ENGINE.bat і перевідкрийте панель для нового запуску.`);
    }
    return;
  }
  await checkLocalEngine();
  if (!localEngineReady) {
    throw new Error("рушій ще не готовий — дочекайтесь запуску при відкритті панелі або натисніть «Запустити рушій». Одноразове налаштування: REGISTER_START_BUTTON.bat; це не автозапуск Windows");
  }
  if (engineBuild && COMPATIBLE_ENGINE_BUILDS.indexOf(engineBuild) === -1) {
    throw new Error(`Рушій на порту 8765 — версія ${engineBuild}, а потрібна ${COMPATIBLE_ENGINE_BUILDS[0]}. Оновіть усю local_engine до 2.0.35, один раз зупиніть старий рушій через STOP_LOCAL_ENGINE.bat і перевідкрийте панель для нового запуску.`);
  }
}
function collectSettingsSnapshot() {
  /* 1.6.8 (п.2.8): список із EFFECT_DEFS — раніше бекап забував 6 повзунків
     (Очі/eyeGlow/Зуби/Блиск/Контур/Підборіддя). */
  const ids = EFFECT_DEFS.map(d => d.out);
  const snapshot = { contract: 1, saved_at: new Date().toISOString(), sliders: {}, mix: readMix(), zones: {} };
  for (const id of ids) snapshot.sliders[id] = sliderVal(id, 50);
  for (const z of ["skinAllOn", "faceOn", "neckOn", "handsOn", "legsOn"]) {
    const el = $(z); if (el) snapshot.zones[z] = !!el.checked;
  }
  return snapshot;
}
async function applySettingsSnapshot(snapshot) {
  if (!snapshot || !snapshot.sliders) throw new Error("у бекапі немає значень повзунків");
  const map = {};
  EFFECT_DEFS.forEach(d => { map[d.out] = d.id; });   // 1.6.8 (п.2.8): усі 14, без забутих
  for (const [outId, key] of Object.entries(map)) {
    const v = snapshot.sliders[outId];
    if (v == null) continue;
    const output = $(outId);
    const slider = document.querySelector(`.setting-slider[data-output="${outId}"]`);
    if (slider && output) { slider.value = v; output.textContent = `${v}%`; }
  }
  if (snapshot.mix != null) { const m = $("mixSlider"); if (m) { m.value = snapshot.mix; $("mixValue").textContent = `${snapshot.mix}%`; } }
  for (const [z, on] of Object.entries(snapshot.zones || {})) { const el = $(z); if (el) el.checked = !!on; }
  const doc = getDocument();
  if (doc && lastRetouchLayers.length) {
    refreshAllOpacities(doc).then(() => scheduleRetouchPreviewRefresh()).catch(() => {});
  }
}
async function backupSettings() {
  try {
    await ensureEngineReady();
    const response = await fetch(`${engineUrl}/settings`, {
      method: "POST", headers: { "Content-Type": "text/plain" },
      body: JSON.stringify(collectSettingsSnapshot())
    });
    const data = JSON.parse(await response.text());
    if (!data.ok) throw new Error(data.error || "рушій відмовив у збереженні");
    toast("Налаштування збережено на диск — перевстановлення плагіна їх не зачепить. «Відновити» поверне їх будь-коли.");
    diag(`БЕКАП налаштувань збережено: ${data.path}`);
  } catch (error) {
    diag(`БЕКАП помилка: ${errorText(error)}`);
    toast(`Не вдалось зберегти налаштування: ${errorText(error)}`);
    openLogDrawer();
  }
}
async function restoreSettings() {
  try {
    await ensureEngineReady();
    const response = await fetch(`${engineUrl}/settings`);
    const data = JSON.parse(await response.text());
    if (!data.ok) throw new Error(data.error || "рушій відмовив у читанні");
    if (!data.settings) { toast("Бекапу ще немає — спершу натисніть «💾 Бекап налаштувань»."); return; }
    await applySettingsSnapshot(data.settings);
    toast("Налаштування відновлено з бекапу.");
    diag("Налаштування повзунків відновлено з файлу бекапу.");
  } catch (error) {
    diag(`ВІДНОВЛЕННЯ помилка: ${errorText(error)}`);
    toast(`Не вдалось відновити: ${errorText(error)}`);
    openLogDrawer();
  }
}
$("settingsBackup").addEventListener("click", backupSettings);
$("settingsRestore").addEventListener("click", restoreSettings);

setPanelState();

/* ---------- КУТОВА ПІДКАЗКА (1.6.9): описи приховані; при наведенні на
   кнопку/повзунок текст з'являється у ЛІВОМУ НИЖНЬОМУ КУТІ вікна і зникає,
   коли мишка пішла. Двійна підв'язка: delegated mouseover + per-control
   mouseenter/mouseleave (UXP-делегування іноді пропускає події). */
(function () {
  try {
    const corner = $("canvasMessage");
    if (!corner) return;
    const BASE = "Оригінал недоторканий · тільки огляд · маска прев’ю не впливає на фото";
    let liveTimer = null, liveText = null;
    function hintText(el) {
      let text = el.title || "";
      if (!text && el.classList.contains("setting-slider")) {
        const own = el.nextElementSibling;
        if (own && own.classList.contains("hint")) text = own.textContent.trim();
      }
      if (!text) {
        const grp = el.closest("details, section.group");
        const hint = grp && grp.querySelector(".hint");
        if (hint) text = hint.textContent.trim();
      }
      return text;
    }
    function show(el) {
      const text = hintText(el);
      if (!text) return;
      if (liveTimer) { clearTimeout(liveTimer); liveTimer = null; }
      liveText = corner.textContent;
      corner.textContent = text;
      corner.style.color = "#e8e4f5";
    }
    function restore() {
      if (liveText === null) return;
      corner.textContent = liveText;
      corner.style.color = "";
      liveText = null;
    }
    function isControl(el) {
      return !!(el && el.closest && el.closest(".setting-slider, button, select, input[type=checkbox]"));
    }
    document.addEventListener("mouseover", (e) => {
      try {
        const el = e.target && e.target.closest ? e.target.closest(".setting-slider, button, select, input[type=checkbox]") : null;
        if (el) show(el);
        else if (liveText !== null && !e.relatedTarget) restore();   // мишка на порожньому місці
        else if (liveText !== null && e.relatedTarget && !isControl(e.relatedTarget) && e.target === corner) restore();
      } catch (_) {}
    });
    document.addEventListener("mouseout", (e) => {
      try {
        const el = e.target && e.target.closest ? e.target.closest(".setting-slider, button, select, input[type=checkbox]") : null;
        if (!el) return;
        if (e.relatedTarget && el.contains(e.relatedTarget)) return;   // перехід всередині кнопки
        if (!e.relatedTarget || !isControl(e.relatedTarget)) restore();
      } catch (_) {}
    });
    /* пер-контрольна підв'язка (надійніше в UXP): */
    setTimeout(() => {
      try {
        document.querySelectorAll(".setting-slider, button, select, input[type=checkbox]").forEach((el) => {
          if (el.__rsHint) return;
          el.__rsHint = true;
          /* 1.7.0: і mouse-І pointer-події — частина версій UXP надійно
             дає тільки pointer*; хто з них живий, той і працює. */
          el.addEventListener("mouseenter", () => { try { show(el); } catch (_) {} });
          el.addEventListener("mouseleave", () => { try { restore(); } catch (_) {} });
          el.addEventListener("pointerenter", () => { try { show(el); } catch (_) {} });
          el.addEventListener("pointerleave", () => { try { restore(); } catch (_) {} });
        });
      } catch (_) {}
    }, 300);
    /* ЖИВИЙ ВІДГУК повзунка (1.6.9): видно, що тягнення реально керує шаром. */
    window.__rsShowLive = (msg) => {
      if (liveTimer) clearTimeout(liveTimer);
      corner.textContent = msg;
      corner.style.color = "#9fe6b8";
      liveTimer = setTimeout(() => { liveTimer = null; corner.textContent = BASE; corner.style.color = ""; }, 1800);
    };
  } catch (_) {}
})();

/* ---------- Explicit Windows launch; background health polling only observes. ---------- */
async function startEngineFromPanel() {
  if (engineLaunchInFlight || !engineRecovery.view().canStart) return;
  engineLaunchInFlight = true;
  try {
    const dispatched = await engineRecovery.launch(url => withTimeout(
      require("uxp").shell.openExternal(url), 15000, "Windows не підтвердила передачу команди запуску"
    ), updateEngineUi);
    if (!dispatched) return;
    diag("РУШІЙ: запит retouchstudio://start передано Windows; чекаю /health, це ще не готовність.");
    toast("Запит запуску надіслано Windows. Очікую рушій…");
    const ready = await require("./engine_connection.js").waitForEngine({
      connection: engineRecovery, probe: ms => probeEngine(false, ms)
    });
    updateEngineUi();
    if (!ready) {
      const state = engineRecovery.view();
      diag("ЗАПУСК РУШІЯ: " + (state.error || state.label) + ". Перевірте engine_launcher.log та engine_log.txt у local_engine.");
      toast(state.error || "Рушій ще не готовий. Дивіться журнал.");
      openLogDrawer();
    }
  } catch (error) {
    diag("ЗАПУСК РУШІЯ: " + errorText(error));
    toast("Запуск не вдався. Один раз запустіть REGISTER_START_BUTTON.bat у папці local_engine.");
    openLogDrawer();
  } finally {
    engineLaunchInFlight = false;
    updateEngineUi();
  }
}
async function recoverEngine() {
  const ok = await probeEngine(true);
  if (ok) { toast("Рушій готовий ✔"); return; }
  const connection = engineRecovery.view();
  if (connection.showStart) {
    toast(connection.error || "Рушій вимкнено. Натисніть «Запустити рушій».");
    diag("РУШІЙ: кнопка запускає зареєстрований Windows-протокол. Якщо його немає — один раз REGISTER_START_BUTTON.bat з постійної папки local_engine.");
  } else {
    toast(engineStartupError || connection.label);
  }
  openLogDrawer();
}
$("engineChip").addEventListener("click", recoverEngine);
["engineStartButton", "engineRetryMini"].forEach(id => {
  const button = $(id);
  if (button) button.addEventListener("click", event => {
    if (event.stopPropagation) event.stopPropagation();
    startEngineFromPanel();
  });
});

/* Номер збірки у заголовку вікна: одне джерело правди (BUILD_VERSION). */
try {
  const tbTitle = document.querySelector(".titlebar b");
  if (tbTitle) tbTitle.textContent = `Retouch Studio ${BUILD_VERSION}`;
  const miniBuild = $("miniBuild");
  if (miniBuild) miniBuild.textContent = `збірка ${BUILD_VERSION}`;
} catch (_) {}

/* ---------- ПАНЕЛЬ СТАРТУЄ ТИХО (відгук користувача) ----------
   При старті Photoshop видно тільки міні-запускач («Відкрити ретуш» +
   «⟳ Рушій») — жодного автовідкриття великого вікна, доки користувач
   сам цього не захотів. Велике вікно відкривається ЛИШЕ після дії:
   1) клік по ярлику RS у Photoshop, коли панель була закрита — UXP
      показує панель, і ми ловимо перехід hidden→visible;
   2) кнопка «Відкрити ретуш» у запускачі.
   Стан рушія і так видно: чіп у верхній панелі вікна ретуші та міні-кнопка
   «⟳ Рушій» у запускачі; авто-опитування триває у фоні незалежно від того,
   відкритий великий екран чи ні. */
const {PanelLifecycle, registerPanelLifecycle} = require("./panel_lifecycle.js");
let panelDomReady = false;
let uxpPanelHooksRegistered = false;
const panelLifecycle = new PanelLifecycle({
  open: () => openWorkspaceOnce("UXP panel.show"),
  activate: () => activatePanelEngine(true),
  hide: () => engineActivation.hide(),
  onError: error => diag("ПАНЕЛЬ UXP: " + errorText(error))
});
const BOOT_TIME = Date.now();
let autoOpenInFlight = false;
let panelWasHidden = false; // initial host restoration is not a user opening
const SUBJECT_UK = { man: "чоловік", woman: "жінка", child: "дитина" };

function isWorkspaceOpen() {
  const ws = $("workspace");
  return !!(ws && ws.style.display === "block");
}

async function openWorkspaceOnce(reason) {
  if (isWorkspaceOpen() || autoOpenInFlight) return;
  autoOpenInFlight = true;
  if (reason) diag(`Відкриваю ретуш (${reason})…`);
  const launcher = document.querySelector(".launcher");
  if (launcher) launcher.style.display = "none";
  try {
    await openWorkspace();
  } catch (error) {
    diag(`ВІДКРИТТЯ вікна не вдалось: ${errorText(error)}`);
    if (launcher) launcher.style.display = "flex";
  } finally {
    autoOpenInFlight = false;
  }
}

function bootPanel() {
  if (panelDomReady) return;
  try {
    const launcher = document.querySelector(".launcher");
    if (launcher) launcher.style.display = "flex";
    /* Одна версія скрізь: вкладка (title), картка запускача і заголовок
       вікна показують НОМЕР ЗБІРКИ (однаковий із назвою ccx-файлу). */
    document.title = `Retouch Studio ${BUILD_VERSION}`;
    const cardVersion = $("cardVersion");
    if (cardVersion) cardVersion.textContent = BUILD_VERSION;
    const tb = $("titlebarBuild");
    if (tb) tb.textContent = BUILD_VERSION;
    const ws = $("workspace");
    if (ws) { ws.style.display = "none"; ws.classList.remove("open"); }
    document.body.classList.remove("ws-open");
    panelWasHidden = false;
    panelDomReady = true;
    panelLifecycle.ready();
    diag("Панель готова. UXP panel.show відкриває ретуш без другого натискання. Фото, фокус і таймери самі її не відкривають.");
  } catch (error) {
    diag(`АВТОСТАРТ: ${errorText(error)}`);
  }
}
if (document.readyState === "complete") bootPanel();
else window.addEventListener("load", bootPanel);

/* Перехід панелі hidden→visible після початкового відновлення: показ через
   ярлик RS. Початкова видимість не є дією користувача. Фокус ОС/поля вводу
   НІКОЛИ не відкриває робоче вікно і не запускає сервер. */
try {
  document.addEventListener("visibilitychange", () => {
    if (uxpPanelHooksRegistered) return; // native lifecycle is authoritative
    if (document.visibilityState !== "visible") {
      panelWasHidden = true;
      engineActivation.hide();
      return;
    }
    const wasHidden = panelWasHidden;
    panelWasHidden = false;
    // UXP restores native panels during Photoshop startup. Never treat its
    // initial visible event as a click. Keep the mini-card as a safe fallback.
    if (!wasHidden || Date.now() - BOOT_TIME < 2500) return;
    activatePanelEngine();
    openWorkspaceOnce("показ панелі RS");
  });
} catch (_) {}
/* Клік будь-де по картці запускача = «відкрити ретуш» (крім кнопки «⟳ Рушій»):
   коли панель уже видима, клік по ярлику RS не досягає нашого DOM — цей
   запасний клік робить відкриття одним дотиком у будь-якому разі. */
try {
  const miniCard = $("miniCard");
  if (miniCard) miniCard.addEventListener("click", (event) => {
    if (event.target && event.target.closest && event.target.closest("#engineRetryMini")) return;
    activatePanelEngine();
    openWorkspaceOnce();
  });
} catch (_) {}


/* 2.0.3: окремий модуль процесу; старе ласо та пензель не замінюємо. */
function nativeHistory(doc) {
  const state=doc && doc.activeHistoryState;
  const id=state && (state.id !== undefined ? state.id : state._id);
  if(!Number.isInteger(id))throw new Error("Photoshop не надав ID історії. Native ретуш не записує пікселі без перевірки оригіналу.");
  return id;
}
const nativeRetouch=require("./retouch_controller.js").createRetouchController({
  imaging,modal:ensureModal,currentDocument:getDocument,createLayer:createPixelLayer,history:nativeHistory,
  isRGBDocument:doc=>doc.mode===require("photoshop").constants.DocumentMode.RGB,
  normalBlendMode:require("photoshop").constants.BlendMode.NORMAL
});
const retouchModeButtons = [["retouchModeLocal","soft_local"],["retouchModeAbpn","abpn"],["retouchModeSoft","soft"]];
function showRetouchMode() {
  for(const [id,mode] of retouchModeButtons){
    const chosen=$("retouchMode").value===mode;
    $(id).setAttribute("aria-pressed",chosen ? "true" : "false");
    $(id).textContent=(chosen ? "[Обрано] " : "")+require("./retouch_controller.js").MODES[mode];
  }
}
for(const [id,mode] of retouchModeButtons)$(id).addEventListener("click",()=>{
  if(nativeRetouch.isBusy() || (peoplePanel && peoplePanel.isBusy()))return;
  $("retouchMode").value=mode;showRetouchMode();
  toast("Обрано: "+require("./retouch_controller.js").MODES[mode]+". Натисніть Застосувати вибраний режим. Скидати маски не потрібно.");
});
$("retouchMode").addEventListener("change",showRetouchMode);
showRetouchMode();
for(const [id,kind] of [["retouchPickParser","parser"],["retouchPickLocal","local"],["retouchPickGenerator","generator"]]) {
  $(id).addEventListener("click",async()=>{
    if(peoplePanel && peoplePanel.isBusy())return;
    try {
      const file=await require("uxp").storage.localFileSystem.getFileForOpening({types:kind==="local"?["pth"]:["pt"],allowMultiple:false});
      if(!file)return;
      await ensureEngineReady();
      const response=await fetch(`${engineUrl}/workflow/retouch_config`,{method:"POST",headers:{"Content-Type":"text/plain"},body:JSON.stringify({kind,path:file.nativePath})});
      const data=JSON.parse(await response.text());if(!response.ok || !data.ok)throw new Error(data.error || "Не збережено шлях ваг");
      const session=peoplePanel && peoplePanel.getState();if(session)session.retouchWeightRevision=(session.retouchWeightRevision || 0)+1;
      toast("Шлях збережено. SHA-256 перевірятиметься перед запуском. Модель не перевстановлюється.");
    } catch(error) {toast(errorText(error));}
  });
}
peoplePanel = require("./workflow_panel.js").createPeoplePanel({
  $, doc:getDocument, clear:hardClearChildren, notify:toast, log:diag,
  workspaceOpen:isWorkspaceOpen,
  documentIds:() => { const ids=Array.from(app.documents).map(document=>document.id); nativeRetouch.closeMissing(ids); return ids; },
  rect:() => lastPhotoRect, viewport:frameSize, positions:faceChipPositions,
  ready:ensureEngineReady, endpoint:() => engineUrl, snapshot:collectSettingsSnapshot,
  restore:applySettingsSnapshot, timeout:withTimeout,
  engineReady:() => localEngineReady,
  activity:text => setWorkspaceActivity("workflow", text),
  cutout:createSelectedPersonLayer,
  retouch:async options=>{
    nativeRetouch.closeMissing(Array.from(app.documents).map(d=>d.id));
    const result=await nativeRetouch.apply({...options,mode:$("retouchMode").value,amount:Number($("retouchAmount").value),consent:$("retouchConsent").checked});
    await refreshRetouchPreview(getDocument(),true);
    $("canvasMessage").textContent=result.zero ? "ДО · сила 0%" : "ПІСЛЯ · вибрана модель; ДО/ПІСЛЯ зверху";
    return result;
  },
  resetRetouch:async docId=>{
    await nativeRetouch.reset(docId);
    const doc=getDocument();
    if(doc && doc.id===docId){
      await refreshRetouchPreview(doc,true);
      originalPreviewURI=$("photoImage").src;
      retouchedPreviewURI=null;previewIsRetouched=false;
      $("canvasMessage").textContent="Скасовано · шари ретуші приховано, не видалено";
    }
  },
  openLog:openLogDrawer,
  capture:async (docId, trace) => {
    let image = null;
    const modalBegan = perfClock();
    let modalEntered = null;
    try {
      return await ensureModal(async () => {
        modalEntered = perfClock();
        if (trace) trace.record("photoshop.modal_wait", modalEntered-modalBegan);
        if (!getDocument() || getDocument().id !== docId) throw new Error("Документ змінився. Повторіть дію.");
        const document = getDocument();
        let sourceHistory=null;
        try { sourceHistory=nativeHistory(document); } catch (_) { /* Mask-only workflow must still work. */ }
        if (Number(document.width) * Number(document.height) > 40000000) throw new Error("Ліміт цієї збірки — 40 Мп.");
        // Повний растр лише в пам'яті, щоб ласо мало справжні пікселі при зумі.
        const read = () => imaging.getPixels({documentID:docId, colorSpace:"RGB", componentSize:8, applyAlpha:true});
        const result = trace ? await trace.measure("photoshop.getPixels", read,
          {width:Number(document.width), height:Number(document.height)}) : await read();
        image = result.imageData;
        if (image.width * image.height > 40000000) throw new Error("Ліміт цієї збірки — 40 Мп.");
        const encode = () => imaging.encodeImageData({imageData:image, base64:true});
        const jpeg = trace ? await trace.measure("photoshop.encodeImageData", encode) : await encode();
        if (trace) trace.record("photoshop.photo_dimensions", 0,
          {width:image.width, height:image.height, bytes:jpeg.length});
        if (jpeg.length > 45 * 1024 * 1024) throw new Error("Фото завелике для локального обміну цієї збірки.");
        return {jpeg, width:image.width, height:image.height,
          sourceBounds:result.sourceBounds ? {left:result.sourceBounds.left, top:result.sourceBounds.top,
            right:result.sourceBounds.right, bottom:result.sourceBounds.bottom} : {left:0, top:0},
          documentWidth:Number(getDocument().width), documentHeight:Number(getDocument().height), sourceHistory};
      }, "Retouch Studio · читання фото для маски");
    } finally {
      if (image) {
        const began = perfClock();
        try { image.dispose(); } finally { if (trace) trace.record("photoshop.dispose", perfClock()-began); }
      }
      if (trace) trace.record("photoshop.capture_including_modal", perfClock()-modalBegan);
    }
  }
});
$("findFacesButton").textContent = "BiRefNet · загальна маска";
$("autoPresetToggle").checked = false;
$("autoPresetToggle").disabled = true;
$("autoPresetToggle").title = "У 2.0.35 стартовий пресет задається профілем вибраної людини; авто-пресет працює під кадр (дальній план = верх голови і пальці ніг у кадрі).";
peoplePanel.render();

/* Official manifest-v5 lifecycle; register once, after all panel code is ready.
   show() only queues work and returns immediately, never waits for /health. */
try {
  uxpPanelHooksRegistered = registerPanelLifecycle(
    require("uxp").entrypoints, "retouchStudioPanel", panelLifecycle
  );
  if (!uxpPanelHooksRegistered) diag("UXP panel.show недоступний: запасний вхід — «Відкрити ретуш».");
} catch (error) {
  diag("Реєстрація UXP panel.show: " + errorText(error));
}
