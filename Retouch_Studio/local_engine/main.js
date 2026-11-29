const { app, core, imaging } = require("photoshop");
const $ = (id) => document.getElementById(id);
const dialog = $("workspace");
const frameEl = document.querySelector(".image-frame");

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
const BUILD_VERSION = "1.7.4";
// Ця збірка змінює лише панель: рушій 1.7.3 лишився незмінним.
const COMPATIBLE_ENGINE_BUILDS = ["1.7.3", "1.7.4"];
let originalPreviewURI = null;    // dataURI/BlobURL оригіналу (ДО ретуші)
let retouchedPreviewURI = null;   // dataURI композита з шарами ретуші (ПІСЛЯ)
let previewIsRetouched = false;   // що зараз показано у вікні плагіна
let localEngineReady = false;
let healthCheckInFlight = null;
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
let lastStepHintsAt = 0;      // коли востаннє друкувались покрокові підказки
async function tryEngineUrl(base, milliseconds) {
  const controller = typeof AbortController === "function" ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), milliseconds) : null;
  const started = Date.now();
  try {
    const options = { method: "GET" };
    if (controller) options.signal = controller.signal;
    const response = await fetch(`${base}/health`, options);
    const text = await response.text();
    let data = {};
    try { data = JSON.parse(text); } catch (_) { data = {}; }
    return { base, ok: response.ok && data.ok === true, status: response.status, ms: Date.now() - started, body: text.slice(0, 100), device: data.device || null, engineBuild: data.engine_build || null };
  } catch (error) {
    return { base, ok: false, ms: Date.now() - started, error: `${error && error.name ? error.name : "?"}: ${error && error.message ? error.message : String(error)}` };
  } finally {
    if (timer) clearTimeout(timer);
  }
}
function updateEngineUi() {
  const button = $("findFacesButton");
  button.disabled = retouchBusy || !localEngineReady || !currentDocument;
  button.title = localEngineReady
    ? `Рушій доступний через ${engineUrl}`
    : "Кнопка завжди тут; зараз рушій не підключено. Причину дивіться в Журналі → Перевірити рушій.";
  const apply = $("applyButton");
  if (apply) {
    /* Рушій мертвий → кнопка НЕ disabled, а клікабельна: клік запускає
       перевірку/відновлення (ніколи не буває глухого «Чекаю на сервер…»). */
    if (retouchBusy) return; // опитування рушія не повинно вмикати кнопку під час ретуші
    apply.disabled = !currentDocument;
    apply.textContent = localEngineReady ? "Ретушувати вибрану людину" : "Перевірити рушій";
    apply.title = localEngineReady
      ? "Крок 3: ретуш шкіри на НОВИХ шарах — оригінал не змінюється."
      : "Рушій не відповідає. НАЖМИ — перевірю ще раз і підкажу, як перезапустити без перезавантаження Photoshop.";
  }
  const testBtn = $("testDocButton");
  if (testBtn) testBtn.disabled = !currentDocument;
  const chip = $("engineChip");
  if (chip) {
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
    $("engineChipText").textContent = localEngineReady ? deviceText : "Чекаю на сервер…";
    chip.title = localEngineReady
      ? `Рушій працює через ${engineUrl} · рушій ${engineBuild || "невідома"} · панель ${BUILD_VERSION}`
      : "Чекаю, поки запуститься рушій. Якщо довго — один раз запустіть REGISTER_START_BUTTON.bat (робить автостарт при вході Windows).";
  }
  const status = $("engineStatusLine");
  if (status) {
    if (localEngineReady) {
      status.textContent = `Локальний рушій: підключено через ${engineUrl}`;
      status.classList.add("ok"); status.classList.remove("bad");
    } else {
      status.textContent = "Локальний рушій: не підключено · натисніть «Перевірити рушій» для подробиць";
      status.classList.add("bad"); status.classList.remove("ok");
    }
  }
  /* Червона плашка-нагадування: показуємо не миттю (перша перевірка може
     просто не встигнути за автостартом), а після двох поспіль невдалих. */
  const downBar = $("engineDownBar");
  if (downBar) downBar.style.display = (!localEngineReady && engineFailStreak >= 2) ? "block" : "none";
}
let engineDevice = null;   // {type:"gpu"/"cpu", name:"RTX 5060 Ti"} з /health
let engineBuild = null;        // мітка збірки рушія (engine_build з /health)
let buildMismatchToasted = false;   // тост «версії різні» — один раз за сесію
async function probeEngine(verbose) {
  if (healthCheckInFlight) return;   // 1.6.7: попередня перевірка ще летить — не накладаємось
  healthCheckInFlight = true;
  try {
    await probeEngineInner(verbose);
  } finally {
    healthCheckInFlight = null;
  }
}
async function probeEngineInner(verbose) {
  const results = [];
  for (const base of ENGINE_URLS) {
    const r = await tryEngineUrl(base, 3000);
    results.push(r);
    if (r.ok) {
      engineUrl = base; engineDevice = r.device || engineDevice;
      const eb = r.engineBuild || null;
      if (eb && eb !== engineBuild) {
        engineBuild = eb;
        if (COMPATIBLE_ENGINE_BUILDS.indexOf(eb) === -1) {
          diag(`УВАГА: ПАНЕЛЬ ${BUILD_VERSION} ≠ РУШІЙ ${eb} — онови відстаючу частину (панель = ccx + повний рестарт PS; рушій = server.py з ZIP + перезапуск START bat).`);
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
  localEngineReady = results.some(r => r.ok);
  engineFailStreak = localEngineReady ? 0 : engineFailStreak + 1;
  updateEngineUi();
  const changed = lastEngineState !== null && lastEngineState !== localEngineReady;
  if (changed && localEngineReady) {
    toast("Рушій знову готовий ✔ — можна ретушувати.");
    diag("РУШІЙ: з'єднання відновлено автоматично (Photoshop перезавантажувати не треба).");
  }
  if (verbose) {
    diag("Перевірка рушія по черзі:");
    results.forEach(r => {
      diag(r.ok
        ? `  ✓ ${r.base}/health → HTTP ${r.status}, ${r.ms} мс — ЦЯ АДРЕСА ПРАЦЮЄ`
        : `  ✗ ${r.base} → ${r.error || `HTTP ${r.status} · ${r.body || "без тіла"}`}`);
    });
    if (!localEngineReady) {
      const now = Date.now();
      if (now - lastProbeAdviceAt > 60000) {
        lastProbeAdviceAt = now;
        diag('Жодна адреса не відповіла. Перевірте: 1) START.bat запущений і в консолі є «listening»; 2) відкрийте http://127.0.0.1:8765/health у Chrome — має бути JSON {"ok":true}.');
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
function checkLocalEngine() { return probeEngine(false); }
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
   Рушій /auto_preset: темність фону + розмір найбільшого обличчя → план
   (ближній/середній/дальній) і темний ключ. Викликається після успішного
   прев'ю і після пошуку облич; тільки коли галочка «Авто» увімкнена. */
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
  const overlay = $("faceOverlay");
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
  const mp = $("maskPreviewOverlay");   // 1.6.8 (п.2.8): маска ⌖ рухається разом із зумом
  [img, overlay, mask, $("faceChips")].concat(mp ? [mp] : []).filter(Boolean).forEach(el => {
    el.style.left = sp(L); el.style.top = sp(T);
    el.style.width = sp(dispW); el.style.height = sp(dispH);
  });
  lastPhotoRect = { left: L, top: T, width: dispW, height: dispH };
  positionFaceChips(); // при зумі/переміщенні іконки залишаються поза обличчями
  return lastPhotoRect;
}
function setZoom(newZoom, anchor) {
  const { w: fw, h: fh } = frameSize();
  newZoom = Math.min(8, Math.max(0.2, newZoom));
  if (!lastPhotoRect || !fw || !fh || !previewImage) { zoom = newZoom; $("zoomValue").textContent = `${Math.round(zoom * 100)}%`; return; }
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
  $("zoomValue").textContent = `${Math.round(zoom * 100)}%`;
  scheduleHiRes();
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
    if (typeof event.clientX !== "number") return null;
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
  } catch (_) { return null; }
}
function photoFraction(point) {
  if (!point || !lastPhotoRect) return null;
  const fx = (point.x - lastPhotoRect.left) / lastPhotoRect.width;
  const fy = (point.y - lastPhotoRect.top) / lastPhotoRect.height;
  if (fx < -0.02 || fx > 1.02 || fy < -0.02 || fy > 1.02) return null;
  return { x: Math.min(1, Math.max(0, fx)), y: Math.min(1, Math.max(0, fy)) };
}

/* ---------- Маска прев’ю: пензель і стерка ---------- */
function maskLayerEl() { return $("maskLayer"); }
function setBrushMode(mode) {
  brushMode = (brushMode === mode) ? null : mode;
  $("brushTool").classList.toggle("active", brushMode === "brush");
  $("eraseTool").classList.toggle("active", brushMode === "erase");
  $("moveTool").classList.toggle("active", brushMode === null);
  $("brushChip").classList.toggle("show", brushMode !== null);
  $("maskLayer").style.pointerEvents = "none";
  if (brushMode === "brush") {
    /* 1.6.8 (п.4.1): раніше при увімкненій «Уся шкіра» мазки МОВЧКИ
       ігнорувались (конвеєр брав весь кадр). Тепер кнопка сама знімає
       галочку — пензель одразу реально працює. */
    const sa = $("skinAllOn");
    if (sa && sa.checked) {
      sa.checked = false;
      toast("«Уся шкіра» вимкнено — пензель тепер ТОЧКОВИЙ (малюйте зони)");
      diag("ПЕНЗЕЛЬ: «Уся шкіра» вимкнена автоматично (інакше мазки ігноруються конвеєром)");
    }
    $("canvasMessage").textContent = "Пензель ЗОН: намалюйте шкіру рук/ніг — ці зони підуть у «3 · Ретуш шкіри» · розмір ] і [";
  }
  else if (brushMode === "erase") $("canvasMessage").textContent = "Стирання зони: проведіть по намальованому · розмір — ] і [";
  else $("canvasMessage").textContent = "Оригінал недоторканий · тільки огляд · намальовані зони впливають лише на ретуш";
}
function changeBrushSize(factor) {
  brushSize = Math.min(200, Math.max(4, Math.round(brushSize * factor)));
  $("brushSizeText").textContent = String(brushSize);
}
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
  const loading = $("loading");
  const loadingText = $("loadingText");
  const retry = $("retryPreview");
  const photo = $("photoImage");
  retry.style.display = "none";
  loading.style.display = "block";
  photo.style.display = "none";
  $("faceOverlay").style.display = "none";
  $("maskLayer").style.display = "none";
  resetDiag();
  let image = null;
  let objectUrl = null;
  try {
    diag(`ЗБІРКА ПАНЕЛІ: ${BUILD_VERSION}`);
    diag(`Photoshop ${app.version || "версія невідома"} · документ «${doc.name || "без назви"}»`);
    diag(`${BUILD_VERSION}: кожен ефект ретуші — окремий шар зі своїм повзунком; бінарний обмін RS02; тайли 1024²; рамка обличчя зникає за 5 с; квадрати вибору поверх фото.`);
    loadingText.textContent = "Читаю прев’ю з Photoshop…";
    /* getPixels/encodeImageData вимагають модальну область (UXP) */
    let jpegBase64 = null;
    await ensureModal(async () => {
    const result = await withTimeout(imaging.getPixels({
      documentID: doc.id,
      targetSize: { width: 2000 },
      colorSpace: "RGB",
      componentSize: 8,
      applyAlpha: true
    }), 25000, "Photoshop не відповів на запит прев’ю за 25 секунд.");
    image = result.imageData;
    previewImage = { width: image.width, height: image.height };
    refW = image.width;
    zoom = 1; panX = 0; panY = 0;
    originalPreviewURI = null; retouchedPreviewURI = null; previewIsRetouched = false;
    $("zoomValue").textContent = "100%";
    diag(`getPixels OK: ${image.width}×${image.height}, каналів ${image.components}`);
    loadingText.textContent = "Кодую JPEG в самому Photoshop (офіційний шлях)…";
    jpegBase64 = await withTimeout(
      imaging.encodeImageData({ imageData: image, base64: true }),
      20000,
      "encodeImageData не відповів за 20 секунд."
    );
    });
    diag(`encodeImageData OK: ${jpegBase64.length} символів base64 → data:image/jpeg`);
    loadingText.textContent = "Показую прев’ю…";
    photo.style.display = "block";
    layoutPhoto();
    try {
      await smartWaitImage(photo, `data:image/jpeg;base64,${jpegBase64}`, 12000, "A·JPEG dataURI");
      originalPreviewURI = `data:image/jpeg;base64,${jpegBase64}`;
      diag("Шлях A успішний (офіційний).");
    } catch (errorA) {
      const msgA = errorText(errorA);
      diag(`Шлях A не спрацював: ${msgA}`);
      diag("Пробую запасний шлях B: власний BMP → Blob → objectURL…");
      loadingText.textContent = "Пробую запасний BMP-шлях…";
      const pixelData = await ensureModal(() => withTimeout(image.getData({ chunky: true }), 15000, "Photoshop не передав дані прев’ю за 15 секунд."));
      diag(`getData OK: ${pixelData.length} байт`);
      const blob = makeBmpBlob(pixelData, image.width, image.height, image.components);
      diag(`BMP готовий: ${blob.size} байт`);
      objectUrl = URL.createObjectURL(blob);
      await smartWaitImage(photo, objectUrl, 8000, "B·BMP objectURL");
      originalPreviewURI = objectUrl;
      diag("Шлях B успішний (запасний).");
    }
    layoutPhoto();
    $("resolutionInfo").textContent = `Оглядове прев’ю ${image.width} × ${image.height} px · оригінал не змінено`;
    loading.style.display = "none";
    diag("Готово · прев’ю показано.");
    setTimeout(() => autoPickPreset("прев’ю"), 900);
    /* АВТО-ПОШУК ОБЛИЧ: перший раз для кожного фото — саме, без кліку. */
    if (localEngineReady && detectedDocId !== doc.id && lastAutoDetectDocId !== doc.id) {
      lastAutoDetectDocId = doc.id;
      setTimeout(() => {
        diag("АВТО: шукаю обличчя вперше для цього фото…");
        findFaces().catch(e => diag(`АВТО-ПОШУК ОБЛИЧ: ${errorText(e)}`));
      }, 600);
    }
  } finally {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    if (image) image.dispose();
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
function clearOverlay(overlay) {
  hardClearChildren(overlay);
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
    if (!dup) kept.push({ x, y, w, h, subject: f.subject || null });
  }
  diag(`ОБЛИЧЧЯ: сиро ${(faces || []).length} → чисто ${kept.length} (фальш/дублікати відсіяно)`);
  return kept.sort((a, b) => (a.x - b.x) || ((a.y || 0) - (b.y || 0)));
}
function currentFaceIndex() { return selectedFaces.size ? [...selectedFaces][0] : -1; }
function selectedFaceKey(docId, index) {
  const f = detectedFaces[index];
  return f ? `${docId}:${Math.round(f.x * 1000)}:${Math.round(f.y * 1000)}` : null;
}
function faceProfile(index) {
  // Початкова підказка видима в списку і реально передається рушію;
  // ручне виправлення зберігається окремо для кожної людини.
  return subjectOverrides[index] || (detectedFaces[index] && detectedFaces[index].subject) || "auto";
}
function faceProfileLabel(index) {
  const face = detectedFaces[index];
  const profile = faceProfile(index);
  return SUBJECT_UK[profile === "auto" && face ? face.subject : profile] || "не визначено";
}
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
  if (maskRequested) showRetouchMask(); // маска лишається увімкненою і переходить до нового вибору
  flashFaceOutline(index, 2000);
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
// Після пошуку показуємо лише цифри. Рамка з'являється тільки від кліку.
function drawFaceOverlay(faces) {
  const overlay = $("faceOverlay");
  if (faceFlashTimer) { clearTimeout(faceFlashTimer); faceFlashTimer = null; }
  clearOverlay(overlay);
  overlay.style.display = "none";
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
    subjectByFace = {};   // нові обличчя → нові профілі
    subjectOverrides = {};
    /* 1.6.8 (п.2.6): профіль попереднього фото НЕ тягнеться на нове —
       «чоловік» з попереднього портрета не має розмивати жінку на наступному. */
    const subjSel0 = $("subjectSelect");
    if (subjSel0 && subjSel0.value !== "auto") {
      subjSel0.value = "auto";
      diag("ПРОФІЛЬ: скидання на Авто (новий пошук облич) — визначимо заново по кожній людині");
    }
    /* «ХТО НА ФОТО» одразу після пошку (рушій дає subject у /detect): */
    (detectedFaces || []).forEach((f, i) => { if (f.subject) subjectByFace[`Обличчя ${i + 1}`] = f.subject; });
    updateSubjectInfo();
    lastSkinRef = null;
    personToken = data.person_token || null;
    personModel = data.person_model || null;
    if (personToken) diag(`Силует людини готовий (${personModel || "модель"}) — шкіра шукатиметься ЛИШЕ всередині силуету (стільчики/тіні/фон відсічені).`);
    else diag("Силует людини: рушій не повернув маску — ретуш працює без силуету (це нормально для 1.0.0-beta).");
    if (data.engine_version && String(data.engine_version) !== "1.0.0-beta") {
      diag(`УВАГА: рушій v${data.engine_version}, а плагін розрахований на 1.0.0-beta — оновіть server.py (HOW_TO_UPDATE.txt у папці рушія).`);
    }
    hideRetouchMask(); // після нового пошуку старий вибір і його маска недійсні
    selectedFaces = new Set(); // людина вибирається тільки вручну натисканням цифри
    updateSubjectInfo();
    setTimeout(() => autoPickPreset("пошук облич"), 400);
    compareHidden = false;
    drawFaceOverlay(detectedFaces);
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
    const overlay = $("faceOverlay");
    if (overlay) { clearOverlay(overlay); overlay.style.display = "none"; }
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

/* ---------- Ретуш шкіри: ділянками по вибраних обличчях + намальованих зонах ---------- */
async function retouchSkinTest() {
  const doc = getDocument();
  if (!doc) { toast("Немає активного документа."); return; }
  if (!localEngineReady) { openLogDrawer(); probeEngine(true); toast("Рушій не підключено — журнал відкрито."); return; }
  if (retouchBusy) return;
  const faceIndex = currentFaceIndex();
  if (detectedDocId !== doc.id || faceIndex < 0) { toast("Спершу знайдіть і виберіть одну людину."); return; }
  // Кольорова маска не відокремлює руки іншої людини, навіть якщо її
  // обличчя поза кропом. Тимчасово не запускаємо ретуш групового фото.
  if (detectedFaces.length > 1) {
    diag("РЕТУШ ЗУПИНЕНО: на фото кілька людей; поточна маска не відокремлює їхні руки/тіла.");
    toast("Ретуш сімейного фото тимчасово зупинено: маска ще не відділяє людей одна від одної.");
    return;
  }
  const selectedFace = detectedFaces[faceIndex];
  const faceKey = selectedFaceKey(doc.id, faceIndex);
  if (compareHidden) { toast("Спершу поверніть результат кнопкою «До/Після»."); return; }
  if (processedFaceKeys.has(faceKey)) { toast("Цю людину вже оброблено в цій сесії. Щоб уникнути подвійної ретуші, перевірте шари в Photoshop; повторний запуск поки заблоковано."); return; }
  // Якщо інше знайдене обличчя потрапляє в кроп, краще зупинитись, ніж ретушувати його випадково.
  const padBottom = $("neckOn").checked ? 0.30 : 0.06;
  const crop = { x0: selectedFace.x - .30 * selectedFace.w, x1: selectedFace.x + 1.30 * selectedFace.w,
    y0: selectedFace.y - .20 * selectedFace.h, y1: selectedFace.y + (1 + padBottom) * selectedFace.h };
  const overlaps = detectedFaces.some((f, i) => i !== faceIndex && f.x < crop.x1 && f.x + f.w > crop.x0 && f.y < crop.y1 && f.y + f.h > crop.y0);
  if (overlaps) { toast("Обличчя розташовані надто близько: автоматичну ретуш зупинено, щоб не зачепити іншу людину."); diag("РЕТУШ: кроп перетинає інше обличчя — зупинено."); return; }
  retouchBusy = true;
  updateSubjectInfo();
  const button = $("applyButton");
  button.disabled = true;
  const label = button.textContent;
  button.textContent = "Ретуш…";
  /* ТАЙМЕР СЕКУНД: поки іде ретуш — кнопка показує, скільки триває. */
  const retouchT0 = Date.now();
  const retouchTimer = setInterval(() => {
    if (!button.disabled) { clearInterval(retouchTimer); return; }
    button.textContent = `Ретуш… ${Math.round((Date.now() - retouchT0) / 1000)} с`;
  }, 500);
  /* 1.6.7: рушій працює з 8-біт RGB. У 16-біт/CMYK/Grayscale кольори лягли б
     зіпсованими — чесно кажемо ЩО зробити, замість тихого браку. */
  try {
    const mode = String(doc.mode || "");
    const depth = Number(doc.componentDepth || doc.depth || 8) || 8;
    const bad = (mode && !mode.toLowerCase().includes("rgb")) || depth > 8;
    if (bad) {
      clearInterval(retouchTimer);
      button.disabled = false;
      button.textContent = label;
      retouchBusy = false; updateSubjectInfo();
      const why = (mode && !mode.toLowerCase().includes("rgb"))
        ? `режим ${mode}` : `${depth}-біт`;
      toast(`Документ: ${why}. Конвертуй: Image → Mode → RGB Color / 8 Bits/Channel`);
      diag(`РЕТУШ СКАСОВАНО: документ ${why} — рушію потрібен 8-біт RGB.`);
      openLogDrawer();
      return;
    }
    diag(`РЕТУШ: режим документа ${mode || "RGB (за замовчуванням)"} · глибина ${depth}-біт — ОК`);
  } catch (_) { /* режим прочитати не вдалось — не блокуємо ретуш */ }
  diag("РЕТУШ: старт (багатошаровий конвеєр v1.0.0-beta, build " + BUILD_VERSION + ")");
  let image = null, created = null;
  /* 1.6.8 (п.2.1): карта шарів ПРИВ'ЯЗАНА до документа. Чужий документ → карта
     недійсна (інакше живий повзунок змінив би, а чистка ВИДАЛИЛА б РІДНИЙ шар
     іншого фото з тим самим id). */
  if (effectLayersDocId !== doc.id) {
    effectLayerIdMap = {};
    effectLayerAmount = {};
    lastRetouchLayers = [];
    processedFaceKeys = new Set();
  }
  effectLayersDocId = doc.id;
  // Попередні результати інших людей залишаються у Photoshop, а живі
  // повзунки керують лише останнім створеним набором шарів.
  effectLayerIdMap = {};
  effectLayerAmount = {};
  effectLayersFaceKey = faceKey;
  const effectLayers = effectLayerIdMap;
  const freshLayerIds = [];   // тільки шари ЦІЄЇ спроби — їх і чистимо при помилці
  let createdAny = false;
  const writtenIds = new Set(); // тільки шари, куди справді записані пікселі
  try {
    /* УСІ звернення до Photoshop (getPixels/putPixels/batchPlay) — в ОДНІЙ
       модальній області: вимога UXP, бо UI більше не в модальному діалозі. */
    await ensureModal(async () => {
    if (detectedDocId !== doc.id || !(detectedFaces || []).length) {
      diag("РЕТУШ: для цього документа облич ще немає — спершу «1 · Обличчя»…");
      await findFaces();
      if (!(detectedFaces || []).length) throw new Error("Облич не знайдено — ретушувати ніде.");
    }
    const skinAllOn = false; // до надійного виділення людини працюємо лише з обличчям/шиєю
    const faceOn = $("faceOn") ? $("faceOn").checked : true;
    const neckOn = $("neckOn") ? $("neckOn").checked : true;
    const paintedOn = false; // намальовані ділянки поки не гарантують належність людині
    const faceBoxes = faceOn
      ? (selectedFaces.size ? (detectedFaces || []).filter((_, i) => selectedFaces.has(i)) : (detectedFaces || []).slice())
      : [];
    diag(`РЕТУШ: уся шкіра:${skinAllOn ? "так" : "ні"} · облич у роботі: ${faceBoxes.length}${selectedFaces.size ? " (вибрані кліком)" : " (усі)"}`);
    /* У режимі «Уся шкіра» пензель не потрібен: обробляється весь документ.
       Пензель (Руки/Ноги) — для точкового коригування, коли «Уся шкіра» вимкнена. */
    const paintedZones = paintedOn && !skinAllOn ? gatherPaintedZones() : [];
    if (paintedZones.length) diag(`РЕТУШ: намальованих зон (пензель): ${paintedZones.length}`);
    if (!skinAllOn && !faceBoxes.length && !paintedZones.length) {
      throw new Error("Немає чого ретушувати: увімкніть «Уся шкіра», або знайдіть обличчя («1 · Обличчя»), або намалюйте зону пензлем.");
    }
    const params = readRetouchParams();
    diag(`РЕТУШ: параметри ${JSON.stringify(params)}`);
    const result = await withTimeout(imaging.getPixels({
      documentID: doc.id, colorSpace: "RGB", componentSize: 8, applyAlpha: true
    }), 60000, "Photoshop не відповів на запит зображення за 60 с.");
    image = result.imageData;
    const W = image.width, H = image.height;
    diag(`РЕТУШ: зчитано повний документ ${W}×${H}`);
    if (W * H > 100000000) throw new Error(`Документ надто великий (${W}×${H}) — створіть тестову копію.`);
    const pixels = await withTimeout(image.getData({ chunky: true }), 60000, "Photoshop не передав дані за 60 с.");
    diag(`РЕТУШ: getData OK ${pixels.length} байт`);
    const crops = [];
    const bottomPad = neckOn ? 0.30 : 0.06;
    const TILE = 1024, TILE_MAX = TILE * TILE;   // 1024² = ~1 Мп на запит; без перекриття,
                                                 // щоб ефект не подвоювався у смугах перекриття
    const tileStarts = (lo, hi, step) => {
      const s = new Set();
      let v = lo;
      while (v < hi) {
        if (v + TILE >= hi) { s.add(Math.max(lo, hi - TILE)); break; }
        s.add(v); v += step;
      }
      if (!s.size) s.add(lo);
      return Array.from(s).sort((a, b) => a - b);
    };
    const pushRect = (rx0, ry0, rw, rh, faceRect, label) => {
      const bytes = new Uint8Array(rw * rh * 3);
      for (let row = 0; row < rh; row++) {
        const src = ((ry0 + row) * W + rx0) * 3;
        bytes.set(pixels.subarray(src, src + rw * 3), row * rw * 3);
      }
      crops.push({
        left: rx0, top: ry0, width: rw, height: rh,
        b64: bytesToBase64(bytes),
        face: faceRect, kind: faceRect ? "face" : "zone",
        label
      });
    };
    /* Прямокутник обличчя всередині тила (найбільший перетин), якщо є. */
    const faceRectForTile = (tx, ty, tw, th) => {
      let best = null, bestArea = 0;
      for (const f of faceBoxes) {
        const fx = f.x * W, fw = f.w * W, fy = f.y * H, fh = f.h * H;
        const ix0 = Math.max(fx, tx), ix1 = Math.min(fx + fw, tx + tw);
        const iy0 = Math.max(fy, ty), iy1 = Math.min(fy + fh, ty + th);
        const area = (ix1 - ix0) * (iy1 - iy0);
        if (ix1 - ix0 > 32 && iy1 - iy0 > 32 && area > bestArea) {
          bestArea = area;
          best = { x: (ix0 - tx) / tw, y: (iy0 - ty) / th, w: (ix1 - ix0) / tw, h: (iy1 - iy0) / th };
        }
      }
      return best;
    };
    /* Швидкий клієнтський фільтр «чи є тут шкіра»: консервативна евристика
       за кольором (крок 6 px). Тило без обличчя і без схожих на шкіру
       пікселів пропускаємо — економимо десятки секунд на фоні й одязі.
       Краще зайвий тил, ніж пропущена шкіра. */
    const tileHasSkinLike = (x, y, w, h) => {
      let checked = 0, hits = 0;
      for (let row = y; row < y + h; row += 6) {
        for (let col = x; col < x + w; col += 6) {
          const i = (row * W + col) * 3;
          const r = pixels[i], g = pixels[i + 1], b = pixels[i + 2];
          checked++;
          if (r > 55 && g > 28 && r > g && (r - b) > 10 && (g - b) > -8 && (r - g) < 90) hits++;
        }
      }
      return checked > 0 && hits / checked > 0.004;
    };
    if (skinAllOn) {
      /* РЕЖИМ «УСЯ ШКІРА»: сітка тилів на ВЕСЬ документ — шкіра обробляється
         всюди: руки, ноги, шия, декольте, спина. Тили без обличчя і без
         схожих на шкіру пікселів пропускаються. Спершу тили з обличчям —
         вони дають рушію еталон тону шкіри (skin_ref) для решти тилів. */
      /* 1.6.8 (п.2.3): обличчя йде ЦІЛИМ кропом (до 2048²) — межа тайла
         1024 більше НЕ ріже обличчя навпіл («зуби на половині носа»). */
      const faceCropRects = [];
      for (const f of faceBoxes) {
        const x0 = Math.max(0, Math.round((f.x - 0.30 * f.w) * W));
        const y0 = Math.max(0, Math.round((f.y - 0.20 * f.h) * H));
        const x1 = Math.min(W, Math.round((f.x + f.w + 0.30 * f.w) * W));
        const y1 = Math.min(H, Math.round((f.y + f.h + bottomPad * f.h) * H));
        const cw = x1 - x0, ch = y1 - y0;
        if (cw < 32 || ch < 32 || cw * ch > 4 * TILE_MAX) continue;   // гігантські кропи → старий шлях по тайлах
        pushRect(x0, y0, cw, ch, {
          x: (f.x * W - x0) / cw, y: (f.y * H - y0) / ch, w: (f.w * W) / cw, h: (f.h * H) / ch
        }, "уся шкіра · обличчя ціле");
        faceCropRects.push({ x0, y0, x1, y1 });
      }
      /* 1.6.8 (п.2.3): вибрана людина → «Уся шкіра» ЛИШЕ в її зоні
         (обличчя ± запас: шия/декольте/плечі), а не весь кадр з усіма людьми. */
      const selRects = selectedFaces.size
        ? (detectedFaces || []).filter((_, i) => selectedFaces.has(i)).map(f => ({
            x0: Math.max(0, Math.round((f.x - 0.6 * f.w) * W)),
            y0: Math.max(0, Math.round((f.y - 0.3 * f.h) * H)),
            x1: Math.min(W, Math.round((f.x + 1.6 * f.w) * W)),
            y1: Math.min(H, Math.round((f.y + 2.2 * f.h) * H)),
          }))
        : null;
      if (selRects) diag(`РЕТУШ: вибрано людину — «Уся шкіра» тільки в її зоні (${selRects.length} облич)`);
      const pending = [];
      for (const ty of tileStarts(0, H, TILE)) {
        const th = Math.min(TILE, H - ty);
        for (const tx of tileStarts(0, W, TILE)) {
          const tw = Math.min(TILE, W - tx);
          if (selRects && !selRects.some(r => tx < r.x1 && tx + tw > r.x0 && ty < r.y1 && ty + th > r.y0)) continue;
          if (faceCropRects.some(r => tx >= r.x0 && ty >= r.y0 && tx + tw <= r.x1 && ty + th <= r.y1)) continue;  // тил цілком у кропі обличчя
          const faceRect = faceRectForTile(tx, ty, tw, th);
          if (!faceRect && !tileHasSkinLike(tx, ty, tw, th)) continue;
          pending.push({ tx, ty, tw, th, faceRect });
        }
      }
      pending.sort((a, b) => (b.faceRect ? 1 : 0) - (a.faceRect ? 1 : 0));
      const withFace = pending.filter(t => t.faceRect).length;
      pending.forEach(t => pushRect(t.tx, t.ty, t.tw, t.th, t.faceRect, "уся шкіра"));
      diag(`РЕТУШ: «уся шкіра» — тилів у роботі: ${pending.length} (з обличчям: ${withFace}); фон/одяг пропущено`);
    } else {
      const pushCrop = (f, label, smallPad) => {
        const ps = smallPad || 0.30;
        const x0 = Math.max(0, Math.round((f.x - ps * f.w) * W));
        const y0 = Math.max(0, Math.round((f.y - 0.20 * f.h) * H));
        const x1 = Math.min(W, Math.round((f.x + f.w + ps * f.w) * W));
        const y1 = Math.min(H, Math.round((f.y + f.h + bottomPad * f.h) * H));
        const cw = x1 - x0, ch = y1 - y0;
        if (cw < 32 || ch < 32) { diag(`РЕТУШ: ${label} — ділянка занадто мала, пропущена`); return; }
        if (cw * ch <= 4 * TILE_MAX) {   // 1.6.8 (п.2.3): до 2048² обличчя НЕ ріжається тайлами
          pushRect(x0, y0, cw, ch, {
            x: (f.x * W - x0) / cw, y: (f.y * H - y0) / ch, w: (f.w * W) / cw, h: (f.h * H) / ch
          }, label);
          return;
        }
        throw new Error("Ділянка обличчя завелика для безпечної обробки без стиків. Спробуйте тестову копію меншого розміру.");
        let n = 0, nf = 0;
        for (const ty of tileStarts(y0, y1, TILE)) {
          const th = Math.min(TILE, y1 - ty);
          for (const tx of tileStarts(x0, x1, TILE)) {
            const tw = Math.min(TILE, x1 - tx);
            const faceRect = faceRectForTile(tx, ty, tw, th);
            if (faceRect) nf++;
            pushRect(tx, ty, tw, th, faceRect, label);
            n++;
          }
        }
        diag(`РЕТУШ: ${label} — ${cw}×${ch} розбито на ${n} тилів (${nf} з обличчям)`);
      };
      faceBoxes.forEach((f) => pushCrop(f, `обличчя ${(detectedFaces || []).indexOf(f) + 1}`, 0.30));
      paintedZones.forEach((z, k) => pushCrop(z, `малюнок ${k + 1} (руки/ноги)`, 0.15));
    }
    if (!crops.length) throw new Error("Жодної придатної ділянки для ретуші (шкіру не знайдено).");
    /* ОДИН шар на кожен ефект (безпечне створення з доведеною новизною). */
    for (const def of EFFECT_DEFS) {
      const percent = sliderVal(def.out, 0);
      if (percent <= 0) { diag(`РЕТУШ: «${def.name}» = 0% — шар НЕ створюється (відгук: нульові ефекти не засмічують шари)`); continue; }
      const layerName = `${def.name} · людина ${faceIndex + 1}`;
      const layer = await createPixelLayer(doc, layerName);
      try { layer.name = layerName; } catch (_) {}
      effectLayerIdMap[def.id] = layer.id;
      effectLayerAmount[def.id] = percent;   // 1.6.8 (п.2.2): еталон для лінійної opacity
      freshLayerIds.push(layer.id);
      diag(`РЕТУШ: створено шар ефекту «${def.id}» id=${layer.id}`);
    }
    let spotsTotal = 0;
    for (let i = 0; i < crops.length; i++) {
      const c = crops[i];
      diag(`РЕТУШ: ${c.label} · ділянка ${c.width}×${c.height} @(${c.left},${c.top}) → рушій…`);
      const reqObj = { contract: 2, width: c.width, height: c.height, pixels: c.b64, faces: [{ ...c.face, kind: c.kind }], params };
      const subjSel = $("subjectSelect");
      if (subjSel) reqObj.subject = faceProfile(faceIndex);
      if (personToken) reqObj.person_token = personToken;
      reqObj.origin_x = c.left; reqObj.origin_y = c.top; reqObj.doc_w = W; reqObj.doc_h = H;
      if (c.kind === "zone" && lastSkinRef) reqObj.skin_ref = lastSkinRef;
      const data = await postRetouch(JSON.stringify(reqObj));
      if (c.kind === "face" && data.skin_ref) {
        lastSkinRef = data.skin_ref;
        diag(`РЕТУШ: еталон шкіри Cr=${Math.round(data.skin_ref.Cr)}, Cb=${Math.round(data.skin_ref.Cb)} — для намальованих зон`);
      }
      const layers = data.layers || [];
      spotsTotal += data.spots || 0;
      diag(`РЕТУШ: ${c.label} — ${layers.length} шарів ефектів за ${data.elapsed_ms || "?"} мс${data.subject ? ` · профіль: ${data.subject}` : ""}`);
      if (data.subject && faceProfile(faceIndex) === "auto") {
        detectedFaces[faceIndex].subject = data.subject;
        updateSubjectInfo(); renderFaceChips();
      }
      for (const L of layers) {
        const layerId = effectLayers[L.id];
        if (layerId == null) { diag(`РЕТУШ: невідомий шар ефекту «${L.id}» — пропущено`); continue; }
        let bytes;
        if (L.bytes) {
          bytes = L.bytes;               // бінарний транспорт (contract 2)
        } else {
          const binary = atob(L.pixels); // запасний шлях: base64 (contract 1)
          bytes = new Uint8Array(binary.length);
          for (let j = 0; j < binary.length; j++) bytes[j] = binary.charCodeAt(j);
        }
        /* Шар приходить обрізаним до bbox альфи: L.left/top — зміщення ВСЕРЕДИНІ кропу. */
        const outImageData = await imaging.createImageDataFromBuffer(bytes, {
          width: L.width, height: L.height, components: 4, colorSpace: "RGB"
        });
        created = outImageData;
        const dstLeft = c.left + (L.left || 0), dstTop = c.top + (L.top || 0);
        diag(`РЕТУШ: запис ${L.width}×${L.height} (RGBA) @(${dstLeft},${dstTop}) → шар «${L.id}» id=${layerId}`);
        await withTimeout(imaging.putPixels({
          layerID: layerId, imageData: outImageData,
          replace: false, targetBounds: { left: dstLeft, top: dstTop },
          commandName: `Retouch Studio: ${L.id}`
        }), 60000, "putPixels не відповів за 60 с.");
        writtenIds.add(layerId);
        createdAny = true;
        try { created.dispose(); created = null; } catch (_) {}
      }
    }
    /* Шари ефектів, у які не потрапило жодного пікселя (наприклад, родинки при 0%),
       прибираємо — щоб не накопичувались порожні шари. */
    for (const def of EFFECT_DEFS) {
      const id = effectLayerIdMap[def.id];
      if (id != null && !writtenIds.has(id)) {
        try { await deleteLayer(doc, id); } catch (_) {}
        delete effectLayerIdMap[def.id];
        diag(`РЕТУШ: шар «${def.id}» порожній (ефект нічого не змінив) — видалено.`);
      }
    }
    /* Після запису пікселів — opacity = повзунок × мікс, режим змішування. */
    await refreshAllOpacities(doc);
    lastRetouchLayers = lastRetouchLayers.concat(Object.values(effectLayerIdMap));
    if (writtenIds.size) processedFaceKeys.add(faceKey);
    compareHidden = false;
    diag(`РЕТУШ: готово — ${lastRetouchLayers.length} шарів на окремих шарах. Оригінальні шари не чіпалися.`);
    await refreshRetouchPreview(doc);   // показати результат у вікні плагіна (ДО/ПІСЛЯ працює і тут)
    const doneOverlay = $("faceOverlay");
    if (doneOverlay) { doneOverlay.classList.add("faded"); doneOverlay.style.display = "none"; }   // після ретуші рамки НЕ повертаються
    toast(writtenIds.size ? `Результат за ${Math.round((Date.now() - retouchT0) / 1000)} с. Перевірте межі ретуші у Photoshop.` : "Рушій не повернув змін для вибраної людини. Перевірте повзунки та журнал.");
    $("canvasMessage").textContent = `Ретуш: ${spotsTotal} дефектів на ${lastRetouchLayers.length} шарах · оригінал недоторканий`;
    $("resolutionInfo").textContent = "Оригінальні шари недоторкані · кожен ефект на своєму шарі";
    updateStepsPill();
    });
  } catch (error) {
    diag(`РЕТУШ ПОМИЛКА: ${errorText(error)}`);
    /* Якщо жодного пікселя не записалось — прибираємо порожні шари цієї спроби. */
    if (!createdAny) {
      for (const id of freshLayerIds) {
        try { await deleteLayer(doc, id); } catch (_) {}
      }
      diag("РЕТУШ: порожні шари цієї спроби видалено (пікселі не записались).");
    }
    toast(`Ретуш не вдалося: ${errorText(error)}`);
    openLogDrawer();
  } finally {
    if (image) image.dispose();
    if (created) { try { created.dispose(); } catch (_) {} }
    clearInterval(retouchTimer);   // зупинити таймер секунд
    if (createdAny) {
      processedFaceKeys.add(faceKey);
      for (const id of writtenIds) if (!lastRetouchLayers.includes(id)) lastRetouchLayers.push(id);
    }
    retouchBusy = false; updateSubjectInfo();
    button.disabled = !localEngineReady || !getDocument();
    button.textContent = label;
  }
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
    if (maskRequested) showRetouchMask(); // після зміни прев’ю маску переобчислюємо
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
  hideRetouchMask();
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
  $("faceOverlay").style.display = "none";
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

/* × у шапці: сховати робочий простір, повернути міні-лаунчер. */
function closeWorkspacePanel() {
  lastWorkspaceCloseAt = Date.now();   // пауза 20 с, потім вікно повернеться саме
  dialog.style.display = "none";
  dialog.classList.remove("open");
  document.body.classList.remove("ws-open");
  const launcher = document.querySelector(".launcher");
  if (launcher) launcher.style.display = "flex";
  if (hiResTimer) { clearTimeout(hiResTimer); hiResTimer = null; }
}

/* ---------- Події ---------- */
$("openWorkspace").addEventListener("click", openWorkspace);
$("refreshDoc").addEventListener("click", setPanelState);
$("retryPreview").addEventListener("click", () => {
  const doc = getDocument();
  if (doc) { $("loading").style.display = "block"; runPreviewWithLog(doc); }
});
setInterval(() => {
  currentDocument = getDocument();
  checkLocalEngine();
  /* АВТОМАТ: є відкрите фото → вікно ретуші відкривається САМЕ. Після × —
     пауза 20 с, потім повертається саме. Без фото панель спокійно чекає. */
  if (currentDocument && currentDocument.id !== lastAutoOpenDocId) {
    lastAutoOpenDocId = currentDocument.id;
    lastWorkspaceCloseAt = 0;
  }
  if (currentDocument && Date.now() - lastWorkspaceCloseAt > 20000 && !isWorkspaceOpen()) {
    openWorkspaceOnce("фото відкрите");
  }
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
$("cancelButton").addEventListener("click", closeWorkspacePanel);
function updatePresetTitle() {
  const select = $("presetSelect");
  const option = select.options && select.options[select.selectedIndex];
  select.title = option ? `Пресет: ${option.textContent}` : "Пресет ретуші";
}
$("presetSelect").addEventListener("change", event => { updatePresetTitle(); usePreset(event.target.value); });
$("autoPresetToggle").addEventListener("change", event => { if (event.target.checked) autoPickPreset("увімкнення Авто"); });
updatePresetTitle();
document.querySelectorAll(".setting-slider").forEach(input => input.addEventListener("input", () => onSliderLive(input)));
$("mixSlider").addEventListener("input", event => {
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
  const info = $("subjectInfo"), sel = $("subjectSelect"), section = $("subjectGroup");
  if (!info || !sel) return;
  const index = currentFaceIndex();
  if (section) section.style.display = index < 0 ? "none" : "block";
  sel.disabled = index < 0 || retouchBusy;
  sel.value = index < 0 ? "auto" : faceProfile(index);
  info.style.display = "block";
  info.textContent = index < 0 ? "Спочатку знайдіть і виберіть людину на фото." :
    `Людина ${index + 1}: ${faceProfileLabel(index)}${subjectOverrides[index] ? " (вручну)" : " (припущення, перевірте)"}. Якщо це дитина, виберіть її вручну.`;
}
$("subjectSelect").addEventListener("change", (e) => {
  const index = currentFaceIndex();
  if (index < 0 || retouchBusy) return;
  if (e.target.value === "auto") delete subjectOverrides[index];
  else subjectOverrides[index] = e.target.value;
  diag(`ПРОФІЛЬ: людина ${index + 1} → ${e.target.value}`);
  updateSubjectInfo();
  renderFaceChips();
});
$("previewMaskButton").addEventListener("click", () => {
  if (maskRequested) hideRetouchMask(); else showRetouchMask();
});
$("neckOn").addEventListener("change", () => { if (maskRequested) showRetouchMask(); });
$("closeSettingsButton").addEventListener("click", () => {
  const drawer = $("settingsDrawer");
  if (drawer) drawer.classList.remove("show");
});
$("copyLogButton").addEventListener("click", copyDiagLog);
$("saveLogButton").addEventListener("click", saveLogToFile);
$("probeEngineButton").addEventListener("click", () => { openLogDrawer(); probeEngine(true); });
$("closeLogButton").addEventListener("click", closeLogDrawer);

/* Зум: кнопки + коліщатко */
$("zoomIn").addEventListener("click", () => setZoom(zoom * 1.25, null));
$("zoomOut").addEventListener("click", () => setZoom(zoom / 1.25, null));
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
  diag(`Коліщатко недоступне (${errorText(error)}) — користуйтеся кнопками −/+`);
}

/* Перетягування (панорама) + малювання маски */
const DOWN_EVENT = ("onpointerdown" in frameEl) ? "pointerdown" : "mousedown";
const MOVE_EVENT = ("onpointermove" in window) ? "pointermove" : "mousemove";
const UP_EVENT = ("onpointerup" in window) ? "pointerup" : "mouseup";
frameEl.addEventListener(DOWN_EVENT, (event) => {
  const point = localPoint(event);
  if (!point) return;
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

/* Інструменти ліворуч */
$("moveTool").addEventListener("click", () => setBrushMode(null));
$("brushTool").addEventListener("click", () => setBrushMode("brush"));
$("eraseTool").addEventListener("click", () => setBrushMode("erase"));
$("maskButton").addEventListener("click", () => setBrushMode("brush"));
$("showHide").addEventListener("click", () => {
  const mask = maskLayerEl();
  const hidden = mask.style.display === "none";
  mask.style.display = hidden ? "block" : "none";
  $("showHide").classList.toggle("active", !hidden && false);
  toast(hidden ? "Маску прев’ю показано." : "Маску прев’ю приховано (лишається в пам’яті).");
});
$("undoButton").addEventListener("click", () => {
  const stroke = strokes.pop();
  if (!stroke) { toast("Немає дій для скасування."); return; }
  undoStroke(stroke);
  redoStack.push(stroke);
  toast(stroke.mode === "brush" ? "Штрих маски скасовано." : "Стирання скасовано.");
});
$("redoButton").addEventListener("click", () => {
  const stroke = redoStack.pop();
  if (!stroke) { toast("Немає дій для повернення."); return; }
  redoStroke(stroke);
  strokes.push(stroke);
  toast("Дію повернуто.");
});

/* Розмір пензля: ] і [ плюс кнопки */
try {
  window.addEventListener("keydown", (event) => {
    const key = event.key || "";
    const code = event.code || "";
    if (key === "]" || code === "BracketRight") changeBrushSize(1.15);
    else if (key === "[" || code === "BracketLeft") changeBrushSize(1 / 1.15);
  });
  diag("Гарячі клавіші ] і [ для розміру пензля підключено.");
} catch (error) {
  diag(`Гарячі клавіші недоступні (${errorText(error)}) — користуйтеся кнопками розміру`);
}
$("brushSmaller").addEventListener("click", () => changeBrushSize(1 / 1.15));
$("brushBigger").addEventListener("click", () => changeBrushSize(1.15));

/* Автозапуск рушія: кнопка в панелі прибрана. Після одноразового
   REGISTER_START_BUTTON.bat рушій стартує САМ при вході Windows (автозапуск
   у реєстрі) — папку відкривати більше не треба. UXP не вміє запускати
   процеси сам, тому одноразова реєстрація залишається єдиним кроком. */

$("compareButton").addEventListener("click", toggleCompare);
$("findFacesButton").addEventListener("click", findFaces);
$("applyButton").addEventListener("click", () => {
  if (!localEngineReady) { recoverEngine(); return; }   // «Чекаю на сервер…» = перевірка/відновлення рушія
  retouchSkinTest();
});

/* ---------- Бекап / Відновлення налаштувань повзунків (через рушій на диск) ---------- */
async function ensureEngineReady() {
  if (localEngineReady && engineUrl) return;
  await checkLocalEngine();
  if (!localEngineReady) {
    throw new Error("рушій не запущений — один раз запустіть REGISTER_START_BUTTON.bat (автостарт при вході Windows), зараз можна й START_LOCAL_ENGINE.bat у папці рушія");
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

/* Одна тимчасова рамка: попередній таймер і рамку прибираємо відразу,
   щоб швидкі кліки не показували кількох вибраних людей одночасно. */
let faceFlashTimer = null;
function flashFaceOutline(index, ms) {
  const overlay = $("faceOverlay"), face = detectedFaces[index];
  if (!overlay || !face) return;
  if (faceFlashTimer) clearTimeout(faceFlashTimer);
  clearOverlay(overlay);
  const box = document.createElement("div");
  box.className = "face-box flash-outline";
  box.style.left = `${face.x * 100}%`;
  box.style.top = `${face.y * 100}%`;
  box.style.width = `${face.w * 100}%`;
  box.style.height = `${face.h * 100}%`;
  box.textContent = `Людина ${index + 1}`;
  overlay.appendChild(box);
  overlay.classList.remove("faded");
  overlay.style.display = "block";
  faceFlashTimer = setTimeout(() => {
    clearOverlay(overlay);
    overlay.style.display = "none";
    faceFlashTimer = null;
  }, ms || 2000);
}

// Увімкнений стан зберігаємо навіть під час запиту. Номер запиту не дає
// пізній відповіді повернути маску після вимкнення чи перемикання людини.
let maskOverlayEl = null;
let maskRequested = false;
let maskRequestId = 0;
function removeMaskImage() {
  if (maskOverlayEl) { try { maskOverlayEl.remove(); } catch (_) {} maskOverlayEl = null; }
}
function setMaskButtonState(on) {
  const button = $("previewMaskButton");
  if (button) { button.classList.toggle("mask-active", on); button.setAttribute("aria-pressed", on ? "true" : "false"); }
}
async function showRetouchMask() {
  const index = currentFaceIndex();
  if (index < 0) { toast("Спершу виберіть людину за номером."); return; }
  if (!localEngineReady || !engineUrl) { toast("Рушій не підключено — маска недоступна."); return; }
  const photo = $("photoImage");
  if (!photo || photo.src.indexOf("data:image/jpeg;base64,") !== 0) { toast("Спершу відкрийте фото."); return; }
  maskRequested = true;
  setMaskButtonState(true);
  removeMaskImage();
  const requestId = ++maskRequestId;
  try {
    const response = await fetch(`${engineUrl}/preview_mask`, {
      method: "POST", headers: { "Content-Type": "text/plain" },
      body: JSON.stringify({ jpeg: photo.src.split(",")[1], faces: [detectedFaces[index]], neck: $("neckOn").checked })
    });
    const data = await response.json();
    if (!maskRequested || requestId !== maskRequestId || currentFaceIndex() !== index) return;
    if (!response.ok || !data || !data.ok || !data.png) throw new Error((data && data.error) || "немає маски");
    const img = document.createElement("img");
    img.id = "maskPreviewOverlay";
    img.src = `data:image/png;base64,${data.png}`;
    img.alt = "Орієнтовна маска за кольором біля обличчя";
    img.style.cssText = "position:absolute;left:0;top:0;pointer-events:none;z-index:2;";
    photo.parentElement.appendChild(img);
    maskOverlayEl = img;
    layoutPhoto();
    diag(`МАСКА: колір у ділянці обличчя ${index + 1}; належність шкіри конкретній людині не визначається.`);
    toast("Маска орієнтовна: колір біля обличчя, не виділення тіла людини.");
  } catch (error) {
    if (!maskRequested || requestId !== maskRequestId) return;
    hideRetouchMask();
    diag(`МАСКА: помилка: ${errorText(error)}`);
    toast(`Маску не побудовано: ${errorText(error)}`);
  }
}
function hideRetouchMask() {
  maskRequested = false;
  maskRequestId++;
  setMaskButtonState(false);
  removeMaskImage();
}

/* ---------- Відновлення рушія БЕЗ перезавантаження Photoshop ----------
   Клік по чіпу «Чекаю на сервер…», по сірій кнопці ретуші або по «⟳ Рушій»
   у міні-панелі: перевіряємо рушій; якщо мертвий — покрокова підказка.
   Щойно рушій запуститься (хоч через START bat, хоч через автостарт),
   панель позеленіє САМА за ~4 с. */
async function recoverEngine() {
  diag("РУШІЙ: перевірка за запитом…");
  const ok = await probeEngine(true);
  if (ok) { toast("Рушій знову готовий ✔"); return; }
  const now = Date.now();
  if (now - lastStepHintsAt > 60000) {
    lastStepHintsAt = now;
    diag("РУШІЙ не відповідає. Як перезапустити БЕЗ перезавантаження Photoshop:");
    diag("РУШІЙ: 1) подивись на панель задач Windows — якщо там є згорнуте вікно «RS Engine», рушій ще живий: чіп позеленіє за кілька секунд;");
    diag("РУШІЙ: 2) якщо немає — подвійний клік START_LOCAL_ENGINE.bat у папці рушія (він сам помітить, якщо рушій уже працює; якщо рушій сам зупинився — вікно перезапустить його за 3 с);");
    diag("РУШІЙ: 3) чіп позеленіє САМ за ~5 секунд — перезавантажувати Photoshop не треба.");
    diag("РУШІЙ: Закривати чорне вікно під час ретуші не варто — рушій живе саме в ньому.");
  } else {
    diag("РУШІЙ досі мовчить — подвійний клік START_LOCAL_ENGINE.bat у папці рушія (повна покрокова підказка — вище в журналі).");
  }
  openLogDrawer();
}
$("engineChip").addEventListener("click", recoverEngine);
const miniRetry = $("engineRetryMini");
if (miniRetry) miniRetry.addEventListener("click", recoverEngine);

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
const BOOT_TIME = Date.now();
let autoOpenInFlight = false;
let lastWorkspaceCloseAt = 0;    // × = пауза ~20 с, потім вікно повертається саме
let lastAutoOpenDocId = null;
let lastAutoDetectDocId = null;  // авто-пошук облич: один раз на фото
let subjectByFace = {};          // «обличчя N» -> man/woman/child (від рушія)
const SUBJECT_UK = { man: "чоловік", woman: "жінка", child: "дитина" };

function isWorkspaceOpen() {
  const ws = $("workspace");
  return !!(ws && ws.style.display === "block");
}

async function openWorkspaceOnce(reason) {
  if (isWorkspaceOpen() || autoOpenInFlight) return;
  autoOpenInFlight = true;
  if (reason) diag(`АВТО: відкриваю ретуш (${reason})…`);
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
    if (ws && !ws.style.display) ws.style.display = "none";
    diag("Панель готова. Ретуш відкриється після кліку по ярлику RS або кнопки «Відкрити ретуш».");
  } catch (error) {
    diag(`АВТОСТАРТ: ${errorText(error)}`);
  }
}
if (document.readyState === "complete") bootPanel();
else window.addEventListener("load", bootPanel);

/* Перехід панелі hidden→visible = користувач клікнув ярлик RS у Photoshop:
   відкриваємо велике вікно ОДРАЗУ (це і є його клік). Пропускаємо перші
   2,5 с після старту — UXP сам відновлює панелі при запуску Photoshop. */
try {
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "visible") return;
    if (Date.now() - BOOT_TIME < 2500) return;
    openWorkspaceOnce();
  });
} catch (_) {}
/* Клік по ярлику RS, коли панель УЖЕ видима: visibilitychange не спрацює —
   ловимо отримання фокуса панеллю (клік по ярлику активує панель). Це єдиний
   спосіб дізнатись, що користувач «приторкнувся» до панелі. Самовідкриття
   без дії користувача НЕМАЄ: без кліку по ярлику/кнопці панель мовчить. */
try {
  window.addEventListener("focus", () => {
    if (Date.now() - BOOT_TIME < 2500) return;
    if (getDocument()) openWorkspaceOnce();
  });
  document.addEventListener("focusin", () => {
    if (Date.now() - BOOT_TIME < 2500) return;
    if (getDocument()) openWorkspaceOnce();
  });
} catch (_) {}
/* Клік будь-де по картці запускача = «відкрити ретуш» (крім кнопки «⟳ Рушій»):
   коли панель уже видима, клік по ярлику RS не досягає нашого DOM — цей
   запасний клік робить відкриття одним дотиком у будь-якому разі. */
try {
  const miniCard = $("miniCard");
  if (miniCard) miniCard.addEventListener("click", (event) => {
    if (event.target && event.target.closest && event.target.closest("#engineRetryMini")) return;
    openWorkspaceOnce();
  });
} catch (_) {}
