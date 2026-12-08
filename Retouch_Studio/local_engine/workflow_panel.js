/* 2.0.35 — контекстно-залежна панель перевірки масок.
   Жодна «глуха» кнопка: кнопки з'являються/прибираються за станом.
   Ні запису пікселів, ні прямокутних зон. */
const { WorkflowState, personMarkerPositions, markerHitsHead, markerTouchesMasks } = require("./workflow_state.js");

const {clock, createTrace} = require("./perf_trace.js");

const PROFILE_LABELS = {woman: "Жінка", man: "Чоловік", child: "Дитина"};

function profilePreset(profile) {
  // Обережні стартові значення, а не обіцянка якості; усі ефекти окрім smoothing = 0, родинки = 0.
  const sliders = {smoothingOut:35, wrinklesOut:0, blemishOut:0, molesOut:0, rednessOut:0,
    dodgeOut:0, burnOut:0, textureOut:90, sharpOut:0, eyesOut:0, eyeGlowOut:0,
    teethOut:0, mattifyOut:0, volumeOut:0, chinOut:0};
  if (profile === "man") { sliders.smoothingOut = 25; sliders.textureOut = 95; }
  if (profile === "child") { sliders.smoothingOut = 15; sliders.textureOut = 95; }
  return {sliders, mix:100, zones:{skinAllOn:true, faceOn:true, neckOn:true, handsOn:true, legsOn:true}};
}

/* Readouts are persistent sidebar content, never hover-only .hint text. */
function diagnosticReadout(diagnostic, view, people) {
  if (!diagnostic) return {summary:"", legend:""};
  const report = diagnostic.box_experiment;
  const reasons = {matched:"зіставлено", empty:"немає виявлень", anchors:"недостатньо опор",
    mapping:"неоднозначне зіставлення", out_of_memory:"бракує пам’яті",
    invalid_output:"некоректний вихід моделі", api_rejected:"API відхилив запит",
    inference_failed:"збій обчислення"};
  let summary = "";
  if (report) {
    if (report.status === "skipped_single") summary = "Рамки пропущено: потрібно щонайменше дві людини.";
    else {
      summary = `Рамки: спроб ${report.attempted}; зіставлено ${report.matched}; відхилено ${report.rejected}; збоїв ${report.failed}.`;
      (report.results || []).forEach(result => {
        const index = people.findIndex(person => person.sam31_id === result.sam31_id);
        const label = index >= 0 ? `Людина №${index+1}` : "Виявлення поза фінальним списком";
        summary += `\n${label}: ${reasons[result.reason] || "невідомий результат"}.`;
      });
    }
    summary += "\nЕксперимент НЕ застосовано до робочих масок.";
  }
  const note = report
    ? "Знімок до ручних правок. Колір не доводить правильність власника руки."
    : diagnostic.note || "";
  const description = view && view.key === "boxes"
    ? "Лише зіставлені експериментальні маски. №1 — блакитний; №2 — рожевий; №3 — фіолетовий; №4 — помаранчевий. Жовте — перетин. Відсутній колір може означати відхилене зіставлення."
    : view && view.legend || "Оберіть етап, щоб порівняти маски. Початковий SAM тут уже після внутрішньої обробки.";
  return {summary, legend:description + " " + note};
}

function createPeoplePanel(api) {
  const {$, doc, clear, notify, log, rect, viewport, capture, ready, endpoint,
    snapshot, restore, timeout} = api;
  const activity = api.activity || (() => {});
  const sessions = new Map();
  let activeTrace = null;
  let busy = false, moving = false, shownDoc = null, resetFor = null;
  let pendingJob = null;
  let overlaySource = null, overlayNode = null;
  let markerTargets = [], markerNodes = [], markerKey = "";
  let generation = 0, resetInFlight = false;
  let activeCompletion = Promise.resolve();
  function beginOperation() {
    let finish;
    activeCompletion = new Promise(resolve => { finish = resolve; });
    return finish;
  }
  const isOpen = () => !api.workspaceOpen || api.workspaceOpen();
  function assertSession(s, gen) {
    if (gen !== generation || sessions.get(s.docId) !== s) throw new Error("Сеанс скасовано");
  }
  function release(jobId, photoId) {
    if (!jobId && !photoId) return Promise.resolve();
    return post("/workflow/release", {job_id:jobId, photo_id:photoId});
  }

  function state() {
    const d = doc();
    if (!d) return null;
    if (!sessions.has(d.id)) sessions.set(d.id, new WorkflowState(d.id));
    return sessions.get(d.id);
  }
  function saveSettings() {
    const s = state(), p = s && s.person();
    if (p && p.profile !== "unknown") p.settings = snapshot();
  }
  function syncSlidersForPerson(p) {
    if (!p) return;
    return restore(p.settings || profilePreset("woman"));
  }

  /* ---------- Менеджмент кнопок: показ/приховування за станом ---------- */
  function show(id, visible) {
    const el = $(id);
    if (!el) return;
    el.style.display = visible ? "block" : "none";
  }
  function setEnabled(id, on) {
    const el = $(id);
    if (el) el.disabled = !on;
  }

  /* ---------- Завдання (чанкова загрузка фото + poll) ---------- */
  async function post(path, payload) {
    const trace = activeTrace, route = path.split("/").pop();
    let began = clock();
    const body = JSON.stringify(payload);
    if (trace) trace.http(route, "request_json", clock()-began, body.length);
    began = clock();
    let response;
    try {
      response = await timeout(fetch(`${endpoint()}${path}`, {method:"POST",
        headers:{"Content-Type":"text/plain"}, body}), 30000, "Рушій не відповів за 30 с");
    } finally { if (trace) trace.http(route, "fetch_to_headers", clock()-began); }
    if (trace && response.headers && typeof response.headers.get === "function") {
      ["body_read", "request_json", "response_json"].forEach(stage => {
        const raw = response.headers.get("X-RS-" + stage);
        if (raw !== null && raw !== "" && Number.isFinite(Number(raw))) trace.http(route, "server_"+stage, Number(raw));
      });
    }
    began = clock();
    let text;
    try { text = await timeout(response.text(), 30000, "Не отримано відповідь рушія"); }
    finally { if (trace) trace.http(route, "response_body", clock()-began); }
    began = clock();
    let data;
    try { data = JSON.parse(text); }
    finally { if (trace) trace.http(route, "response_parse", clock()-began, text.length); }
    if (!response.ok || !data.ok) {
      const error = new Error(data.error || "Запит відхилено"); error.code = data.code; throw error;
    }
    return data;
  }
  async function uploadPhoto(s, gen) {
    if (s.photoId) {
      const cached = await post("/workflow/photo_status", {photo_id:s.photoId});
      assertSession(s, gen);
      if (cached.complete) { if (activeTrace) activeTrace.record("photo_cache", 0, {cache_hit:true}); return; }
    }
    if (!s.photoId) {
      s.photoId = "p" + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
    }
    if (activeTrace) activeTrace.record("photo_cache", 0, {cache_hit:false});
    const jpeg = s.jpeg || "";
    const total = Math.max(1, Math.ceil(jpeg.length / (2 * 1024 * 1024)));
    for (let i = 0; i < total; i++) {
      const chunk = jpeg.slice(i * 2 * 1024 * 1024, (i + 1) * 2 * 1024 * 1024);
      const value = await post("/workflow/photo_chunk", {photo_id:s.photoId, index:i, total:total, chunk});
      if (gen !== generation || sessions.get(s.docId) !== s) {
        await release(null, s.photoId); assertSession(s, gen);
      }
      if (!value.ok) throw new Error("Завантаження фото: частина " + (i + 1) + " відхилена");
    }
  }
  /* ---------- Стрічка прогрессу (вгорі поруч із назвою фото) ---------- */
  // З рушія отримуємо: progress — %, elapsed — секунди від початку завдання.
  function updateProgress(progress, elapsed) {
    const pct = Math.max(0, Math.min(100, Math.round(progress || 0)));
    const secs = typeof elapsed === "number" && elapsed >= 0 ? Math.round(elapsed) : null;
    const text = secs === null ? `${pct}%` : `${pct}% · ${secs} с`;
    ["workspaceProgress", "docProgress"].forEach(id => {
      const strip = $(id);
      if (!strip) return;
      strip.style.display = "flex";
      if ($(id + "Bar")) $(id + "Bar").style.width = pct + "%";
      if ($(id + "Text")) $(id + "Text").textContent = text;
    });
  }
  function hideProgress() {
    activity(null);
    ["workspaceProgress", "docProgress"].forEach(id => {
      const strip = $(id);
      if (strip) strip.style.display = "none";
    });
  }

  async function waitJob() {
    // Після мережевої помилки ID зберігається: наступний клік продовжує опитування,
    // а НЕ запускає ще одне вікно ласо і НЕ перезаписує правки.
    while (pendingJob) {
      const current = pendingJob;
      activity(current.label);
      const value = await post("/workflow/poll", {job_id:current.id});
      if (pendingJob !== current || current.generation !== generation || !sessions.has(current.docId)) return;
      const trace = activeTrace;
      const events = Array.isArray(value.timings) ? value.timings.slice(0,256) : [];
      const seen = current.timingCount || 0;
      if (trace) events.slice(seen).forEach(event => trace.record(event.stage, event.ms, event));
      current.timingCount = events.length;
      const samPhases = {"sam31.phase_verify":"SAM 3.1 · перевірка моделі / CUDA…",
        "sam31.phase_loading":"SAM 3.1 · завантаження моделі…",
        "sam31.phase_inference":"SAM 3.1 · розділення людей на CUDA…",
        "sam31.phase_contact":"SAM 3.1 · детальне уточнення контакту людей…",
        "sam31.phase_boxes":"SAM 3.1 · експеримент автоматичних рамок (маски не замінює)…",
        "sam31.phase_export":"SAM 3.1 · обмеження масок і повернення у плагін…"};
      const phaseEvent = events.filter(event => samPhases[event.stage]).pop();
      if (phaseEvent) { current.label = samPhases[phaseEvent.stage]; activity(current.label); }
      if (value.state === "error") {
        pendingJob = null;
        hideProgress();
        throw new Error(value.error);
      }
      if (value.state === "done") {
        pendingJob = null;
        hideProgress();
        const began = clock();
        try { current.accept(value.result); }
        finally { if (trace) trace.record("ui_apply_result_dom", clock()-began); }
        return;
      }
      if (typeof value.progress === "number") updateProgress(value.progress, value.elapsed);
      await new Promise(resolve => setTimeout(resolve, 900));
    }
  }
  async function job(op, s, extra, accept) {
    const gen = generation;
    assertSession(s, gen);
    const labels = {retouch_prepare:"Ретуш: автоматичний пошук обличчя…",retouch_parse:"Ретуш: захист очей, брів і губ · CPU…",retouch_detect:"ModelScope: пошук дефектів · CUDA…",retouch_inpaint:"ModelScope: локальна ретуш · CUDA…",retouch_blend:"ModelScope ABPN · CUDA…",retouch_finish:"Ретуш: native композиція / пом'якшення CPU…",skin:"Шкіра · Sapiens2 · CUDA · окремий процес…",skin_edit:"Виправлення ШКІРИ · ласо…",foreground:"Пошук загальної маски · BiRefNet…",
      sam31:"Розділення людей · SAM 3.1 (перевірка / завантаження / CUDA)…", edit:"Редагування маски · ласо…"};
    activity(labels[op] || "Обробка…");
    updateProgress(0, null);
    if (activeTrace) {
      activeTrace.record("op."+op, 0, {width:s.width, height:s.height});
      if (op === "foreground") activeTrace.record("model.BiRefNet", 0, {cpu:true});
      if (op === "sam31") activeTrace.record("model.SAM31", 0, {cpu:false});
    }
    if (activeTrace) await activeTrace.measure("upload_photo_total", () => uploadPhoto(s, gen));
    else await uploadPhoto(s, gen);
    assertSession(s, gen);
    const value = await post("/workflow/start", {op, photo_id:s.photoId, ...extra});
    if (gen !== generation || sessions.get(s.docId) !== s) {
      await release(value.job_id, s.photoId); assertSession(s, gen);
    }
    pendingJob = {id:value.job_id, docId:s.docId, accept, label:labels[op], generation:gen};
    updateProgress(0, null);
    if (activeTrace) await activeTrace.measure("job_start_to_result", () => waitJob());
    else await waitJob();
  }
  async function action(fn) {
    if (busy || resetInFlight) return;
    const gen = generation, session = state(), finish = beginOperation();
    const trace = createTrace(log, "workflow_action");
    activeTrace = trace;
    let failed = true;
    busy = true;
    moving = false;
    render();
    try {
      await trace.measure("engine_ready", () => ready());
      if (!session) throw new Error("Відкрийте фото");
      assertSession(session, gen);
      if (pendingJob) await waitJob();
      else await fn(session);
      failed = false;
    } catch (error) {
      if (gen !== generation) return;
      log("ЛЮДИ: " + error.message);
      notify(error.message + (pendingJob ? " Наступний клік продовжить очікування цього ж завдання." : ""));
    } finally {
      finish();
      if (gen === generation) { busy = false; if (!pendingJob) hideProgress(); render(); }
      trace.finish(failed); if (activeTrace === trace) activeTrace = null;
    }
  }

  /* ---------- Рендерінг ---------- */
  function renderMarkers() {
    const s = state(), area = $("workflowMarkers"), r = rect();
    markerTargets = [];
    const key = s ? `${s.docId}:${s.model}:${s.people().map(p => p.id).join(",")}` : "";
    if (key !== markerKey || !s || !r || !s.people().length) {
      markerNodes.forEach(node => { if (node && node.parentNode) node.parentNode.removeChild(node); });
      markerNodes = []; markerKey = key;
    }
    if (!s || !r) return;
    // Явні px замість 100%: UXP не завжди розраховує абсолютний flex-шар.
    const vp = viewport();
    if (!vp || !vp.w || !vp.h) return;
    // Frame dimensions remain controlled by layout CSS, not pinned to a previous viewport.
    // workflowMarkers IS the photo frame now; preserve its flex layout and photo children.
    if (s.phase === "auto" && !s.people().length) return;
    if (!s.people().length) return;
    const points = personMarkerPositions(s.people(), r, viewport(), 28, s.general ? [s.general] : []);
    s.people().forEach((p, i) => {
      const pos = points[i];
      if (!pos) { if (markerNodes[i]) markerNodes[i].style.display = "none"; return; }
      let b = markerNodes[i];
      if (b) {
        b.style.display = "block";
        b.style.left = `${Math.round(r.left + pos.x)}px`;
        b.style.top = `${Math.round(r.top + pos.y)}px`;
        b.disabled = busy || !!pendingJob || resetInFlight;
        b.setAttribute("aria-disabled", String(b.disabled));
        b.className = "person-marker" + (s.selected === i ? " selected" : "");
        b.style.color = b.style.borderColor = s.selected === i ? "#7ee787" : "#cfd4dd";
        markerTargets.push({index:i, docId:s.docId, x:Math.round(r.left+pos.x), y:Math.round(r.top+pos.y), w:28, h:28});
        return;
      }
      // Custom circle directly in the photo frame: no native button's gray skin.
      b = document.createElement("div");
      b.setAttribute("role", "button");
      b.setAttribute("tabindex", "0");
      b.setAttribute("data-person-index", String(i));
      b.setAttribute("data-marker-doc", String(s.docId));
      b.setAttribute("aria-label", `Людина ${i + 1}`);
      b.disabled = busy || !!pendingJob || resetInFlight;
      b.setAttribute("aria-disabled", String(b.disabled));
      b.className = "person-marker" + (s.selected === i ? " selected" : "");
      b.textContent = String(i + 1);
      b.title = `Людина ${i + 1}${PROFILE_LABELS[p.profile] ? " · " + PROFILE_LABELS[p.profile] : ""}`;
      b.style.width = "28px";
      b.style.height = "28px";
      b.style.left = `${Math.round(r.left + pos.x)}px`;
      b.style.top = `${Math.round(r.top + pos.y)}px`;
      // No native control; transparent fill and circular outline only.
      b.style.backgroundColor = "transparent";
      b.style.border = "1px solid #cfd4dd";
      b.style.color = s.selected === i ? "#7ee787" : "#cfd4dd";
      b.style.borderColor = s.selected === i ? "#7ee787" : "#cfd4dd";
      b.style.outline = "none";
      b.style.boxShadow = "none";
      b.addEventListener("keydown", event => {
        if (event.key === "Enter" || event.key === " ") {
          if (event.preventDefault) event.preventDefault();
          if (event.stopPropagation) event.stopPropagation();
          const current = state();
          if (current && current.docId === s.docId) select(i);
        }
      });
      // Down лише зупиняє панораму: без select, render та preventDefault.
      ["pointerdown", "mousedown"].forEach(type => b.addEventListener(type, event => {
        if (event.stopPropagation) event.stopPropagation();
      }));
      b.addEventListener("click", event => {
        if (event.stopPropagation) event.stopPropagation();
        const debug = $("workflowSelectionDebug");
        const received = `Кнопка ${i + 1}: click отримано`;
        if (debug) debug.textContent = received;
        log("ЦИФРИ: " + received);
        const current = state();
        // Відкидаємо стару кнопку іншого документа.
        const accepted = !!(current && current.docId === s.docId && select(i));
        const result = `${received}; вибір ${accepted ? "виконано" : "відхилено"}.`;
        if (debug) debug.textContent = result;
        log("ЦИФРИ: " + result);
      });
      markerTargets.push({index:i, docId:s.docId, x:Math.round(r.left+pos.x),
        y:Math.round(r.top+pos.y), w:28, h:28});
      markerNodes[i] = b;
      area.appendChild(b);
    });
  }

  function markerAt(point) {
    if (moving || !point) return null;
    const s = state();
    if (!s) return null;
    return markerTargets.find(p => p.docId === s.docId && point.x >= p.x && point.x <= p.x+p.w &&
      point.y >= p.y && point.y <= p.y+p.h) || null;
  }

  // Після розділення цифри постійні, незалежно від зуму та трисекундного відсотка.
  function showMarkers() { renderMarkers(); }

  const STATUS = {
    auto: "А · Авто-пошук: знайдені люди, зелена маска на всіх. Оберіть цифру, щоб працювати з людиною.",
    select: "Б/В · Обранна людина. Оберіть профіль або виправте маску у ласо.",
    retouch: "Людину підтверджено. Перевір маску шкіри й вибери спосіб у блоці Ретуш обличчя · тест у Photoshop."
  };

  function retouchStep(s) {
    const p=s && s.person();
    if(!p)return "Спочатку вибери людину або натисни Виділити шкіру · одна людина.";
    if(!s.hasProfile(p))return "Вибери профіль людини вручну, потім підтвердь маску.";
    if(!p.confirmed)return "Підтвердь маску людини перед тестовою ретушшю.";
    const skin=s.skinForSelected();
    if(!skin || skin.empty)return "Людину підтверджено. Натисни Виділити шкіру; для ретуші потрібна непорожня маска шкіри.";
    return "Маски готові до тесту. Вибери модель / спосіб і натисни Застосувати вибрану модель. Результат - окремий шар, ДО/ПІСЛЯ зверху.";
  }

  // Новий img на кожну іншу маску; не покладаємося на replaceChild у UXP.
  // Старий вузол ховаємо явно, навіть якщо його видалення мовчки не спрацювало.
  function setOverlay(mask, s) {
    const overlay = $("workflowOverlay");
    if (!overlay) return;
    const src = mask && mask.overlay ? "data:image/png;base64," + mask.overlay : null;
    const show = !!(src && s && s.visible);
    if (!src || (overlayNode === overlay && overlaySource === src)) {
      overlay.style.display = show ? "block" : "none";
      return;
    }
    let target = overlay;
    const parent = overlay.parentNode;
    try {
      if (!parent) throw new Error("Немає контейнера маски");
      const next = document.createElement("img");
      next.alt = "Маска вибраної людини";
      const trace = activeTrace, loadBegan = clock();
      if (trace && typeof next.addEventListener === "function") {
        let reported = false;
        const loaded = ok => { if (!reported) { reported = true; trace.record("overlay_image_load_event", clock()-loadBegan, {observed:ok}); } };
        next.addEventListener("load", () => loaded(true));
        next.addEventListener("error", () => loaded(false));
      }
      next.src = src;
      next.style.display = "none";
      parent.appendChild(next);
      if (next.parentNode !== parent) throw new Error("UXP не додав нове накладання");
      overlay.style.display = "none";
      overlay.id = "";
      next.id = "workflowOverlay";
      target = next;
      try { parent.removeChild(overlay); } catch (_) {}
    } catch (_) {
      overlay.id = "workflowOverlay";
      overlay.removeAttribute("src");
      overlay.src = src;
    }
    overlayNode = target;
    overlaySource = src;
    target.style.display = show ? "block" : "none";
  }

  function render() {
    const s = state(), p = s && s.person();
    const phase = s ? s.phase : "auto";
    const people = s ? s.people() : [];
    const hasGeneral = !!(s && s.general);
    const hasVariant = !!(s && s.variant());
    const single = !!(s && people.length === 1);
    const canRetouch = !!(s && s.canRetouch());

    if ($("workflowAdd")) $("workflowAdd").textContent = "Додати людину вручну";
    if ($("workflowEdit")) $("workflowEdit").textContent = people.length ? "Виправити маску людини · ласо" : "Виправити загальну маску · ласо";
    const cutoutMask = s && (s.people().length ? s.person() : s.general);
    if ($("cutoutLayerButton")) {
      $("cutoutLayerButton").disabled = busy || resetInFlight || !cutoutMask || !cutoutMask.mask || cutoutMask.empty;
      $("cutoutLayerButton").title = s && s.people().length
        ? "Окремий шар вибраної людини"
        : "Окремий шар за загальною маскою: до розділення вона може містити кількох людей";
    }

    const skin=s && s.skinForSelected();
    show("nativeRetouchGroup", true);
    ["retouchMode","retouchModeLocal","retouchModeAbpn","retouchModeSoft","retouchAmount","retouchConsent","retouchPickParser","retouchPickGenerator","retouchPickLocal"].forEach(id=>setEnabled(id,!busy && !pendingJob));
    // The SAME skin button exists before SAM/markers. A general mask is used
    // only when the user explicitly clicks its one-person-labelled action.
    const generalSkin = !!(hasGeneral && !hasVariant && s.general.mask && !s.general.empty);
    const personSkin = !!(p && !p.empty && (single || phase!=="auto"));
    const skinReady = generalSkin || personSkin;
    show("workflowSkin",true);
    show("workflowSkinModelLabel",true);
    if($("workflowSkin")) {
      $("workflowSkin").textContent=generalSkin ? "Виділити шкіру · одна людина" : "Виділити шкіру · Sapiens2";
      $("workflowSkin").title=generalSkin
        ? "Якщо на фото ОДНА людина, натисни тут: використати загальну маску і відразу виділити шкіру, без SAM та вибору цифри. Якщо людей кілька, спочатку Розділити людей."
        : (skinReady ? "Шкіра вибраної людини. Для єдиної людини вибір цифри не потрібен."
          : (hasVariant ? "Вибери цифру людини після розділення." : "Дочекайся непорожньої загальної маски BiRefNet."));
    }
    show("workflowSkinToggle",!!skin && phase!=="auto");
    show("workflowSkinEdit",!!skin && phase!=="auto");
    ["workflowSkin","workflowSkinModel"].forEach(id=>setEnabled(id,skinReady && !busy && !pendingJob && !resetInFlight));
    ["workflowSkinToggle","workflowSkinEdit"].forEach(id=>setEnabled(id,!busy && !pendingJob && !resetInFlight));
    if($("workflowSkinToggle"))$("workflowSkinToggle").textContent=s && s.skinVisible ? "Повернути маску людини" : "Показати шкіру · блакитне";
    show("workflowSkinInfo",!!p && phase!=="auto");
    if($("workflowSkinInfo"))$("workflowSkinInfo").textContent=skin
      ? (skin.empty ? "Автоматично шкіру не знайдено. Перевірте іншу модель або вхідну маску людини. " : "Шкіра: "+(skin.skin_info && skin.skin_info.model_name || "окрема маска")+". Блакитне — результат останнього запуску. ")+
        "Фото НЕ ретушується. Очі, брови й борода ще не захищені автоматично. Губи виключені класами моделі, це не окремий захист обличчя. «Шар виділеного» як і раніше вирізає людину, не шкіру."
      : "Sapiens2 1B або 0.4B: наявні ваги й середовище Skin Compare, без повторного встановлення. RGB усього кадру → шкіра тільки в межах вибраної людини. SAM і Sapiens2 працюють по черзі й вивантажуються після завдання; інші моделі — після 60 с простою. Без ретушування.";

    const nextStep = generalSkin
      ? "Одна людина: натисни Виділити шкіру. Кілька людей: спочатку Розділити людей."
      : (single && phase==="auto" ? "Єдина людина: натисни Виділити шкіру, вибір цифри не потрібен." : (phase==="retouch" ? retouchStep(s) : (s ? STATUS[phase] : STATUS.auto)));
    // Текст стану
    $(`workflowStatus`).textContent = busy
      ? "Працюю… Якщо відкрито ласо: Ctrl+S повертає маску у плагін, закриття — запитає про зміни."
      : nextStep;
    $(`stepsPill`).textContent = busy ? "Очікування моделі / ласо" : nextStep;

    /* --- Верхні кнопки роботи з масками: з'являються за станом --- */
    // Разділити людей — кнопка з'являється, якщо є загальна маска, але людей ще не розділено
    show("workflowSeparate", hasGeneral && !hasVariant && phase === "auto");
    // Виправити маску (ласо) — доступна, якщо є загальна маска (auto) або обранна людина (select)
    show("workflowEdit", hasGeneral && phase !== "retouch");
    // Вибрати (хто на фото — профіль) — обов'язково під час select/retouch
    show("subjectSelect", !!p);
    // Підтвердити людину (перехід до ретуші)
    show("workflowConfirm", !!p && phase === "select");

    // Кнопки перевірки кількості (add/remove) — з'являються на етапі select, якщо >1 людина
    show("workflowAdd", hasGeneral && (!people.length || phase === "select"));
    show("workflowRemove", hasVariant && people.length > 1 && phase === "select");
    show("workflowMove", hasVariant && !!p && phase === "select");

    const diagnostic = hasVariant && s.variant().diagnostics;
    const views = diagnostic && diagnostic.views || [];
    show("workflowDiagnostics", views.length > 0);
    const diagnosticSelect = $("workflowDiagnosticStage");
    if (diagnosticSelect && diagnosticSelect._views !== views) {
      diagnosticSelect.textContent = "";
      [{key:"", title:"Звичайна маска людини"}].concat(views).forEach(view => {
        const option = document.createElement("option");
        option.value = view.key; option.textContent = view.title;
        diagnosticSelect.appendChild(option);
      });
      diagnosticSelect._views = views;
    }
    if (diagnosticSelect) diagnosticSelect.value = s && s.diagnosticKey || "";
    const diagnosticView = views.find(view => view.key === s.diagnosticKey);
    const readout = diagnosticReadout(diagnostic, diagnosticView, people);
    [["workflowDiagnosticSummary", readout.summary], ["workflowDiagnosticLegend", diagnostic
      ? readout.legend + (views.some(view => view.key.indexOf("contact_") === 0)
        ? "" : " Контактних кадрів не заплановано.") : ""]].forEach(([id, text]) => {
      const element = $(id);
      if (element) {
        element.textContent = text;
        element.style.display = text ? "block" : "none";
      }
    });
    const review = hasVariant && s.variant().review;
    show("workflowReview", !!(review && review.overlay));
    if ($("workflowReview")) $("workflowReview").textContent = s && s.reviewVisible
      ? "Повернути маску людини" : "Показати пропуски / перетини";
    if ($("workflowCoverage")) $("workflowCoverage").textContent = hasVariant
      ? (review ? `Нерозподілено: ${review.unassigned_pixels} пікс.; перетин: ${review.overlap_pixels} пікс.${Number.isFinite(review.restored_pixels) ? ` Відновлено біля зовнішнього краю: ${review.restored_pixels} пікс.` : ""} ${Number.isFinite(review.contact_attempted) ? ` SAM-контакт: перевірено ${review.contact_attempted}, прийнято ${review.contact_accepted}; змінено ${review.contact_changed_pixels} пікс.` : ""} Перевірка: червоне — пропуски, жовте — перетини. Нуль пропусків не доводить правильність рук.`
        : "Після ручної зміни кількості перевірте маски кожної людини. Автоперерозподілу немає.") : "";

    if ($("workflowCoverage")) $("workflowCoverage").style.display = hasVariant ? "block" : "none";

    const addition = s && hasVariant && s.additionForSelected();
    const previewAddition = !!(addition && s.additionPreview);
    show("workflowPreviewAddition", !!addition && phase !== "auto");
    show("workflowApplyAddition", previewAddition && phase !== "auto");
    show("workflowUndoAddition", !!(hasVariant && s.variant().additionUndo));
    if ($("workflowPreviewAddition")) $("workflowPreviewAddition").textContent = previewAddition
      ? "Не застосовувати · повернути маску" : "Переглянути доповнення з рамки";
    if ($("workflowApplyAddition")) $("workflowApplyAddition").textContent = `Додати червоне людині №${s ? s.selected+1 : 1}`;
    const additionText = hasVariant && s.variant().additionError
      ? "Не вдалося підготувати доповнення. Основні маски збережено без змін; доповнення не застосовано."
      : addition && phase !== "auto"
      ? `Можна додати ${addition.added_pixels} пікс. оригіналу. Червоне — лише вільні пікселі загальної маски після фінальної композиції. Перевірте ВСІ червоні ділянки: модель не гарантує власника. Наявні пікселі людей не змінюються. До натискання «Додати» вирізання використовує стару маску.`
      : hasVariant && (s.variant().additions || []).length
        ? "Є доповнення з рамок. Оберіть цифру людини, щоб переглянути та підтвердити."
        : hasVariant && s.variant().additionUndo
          ? "Доповнення застосовано. Скасування доступне до наступної правки масок або кількості людей." : "";
    if ($("workflowAdditionInfo")) {
      $("workflowAdditionInfo").textContent = additionText;
      $("workflowAdditionInfo").style.display = additionText ? "block" : "none";
    }

    // Повернення до перевірки кількості
    show("workflowBack", hasVariant && phase !== "auto");

    // Скидання / скасування скидання
    show("workflowReset", hasGeneral);
    show("workflowCancelReset", resetFor === s && s);
    show("workflowResume", pendingJob && !busy);

    // Приховати все етапне меню, якщо маску немає
    const menuVisible = !!s && hasGeneral;
    ["workflowEdit", "workflowConfirm",
     "workflowAdd", "workflowRemove", "workflowMove", "workflowBack", "workflowPeople"].forEach(id => {
    });

    // Маска: тоггл видимості
    if ($("previewMaskButton")) {
      $(`previewMaskButton`).disabled = !hasGeneral;
      $(`previewMaskButton`).classList.toggle("mask-active", hasGeneral && s.visible);
    }
    // Кнопка «1 · Обличчя» (Загальна маска): недоступна, коли маску вже є.
    if ($("findFacesButton")) {
      $(`findFacesButton`).disabled = busy || !s || hasGeneral;
    }

    // Список людей (альтернатива цифрам, якщо цифри не вмітилися)
    const list = $("workflowPeople");
    clear(list);
    if (s && people.length) {
      people.forEach((person, i) => {
        const button = document.createElement("button");
        button.type = "button";
        const prof = PROFILE_LABELS[person.profile] ? ` · ${PROFILE_LABELS[person.profile]}` : "";
        const active = i === s.selected ? " (активна)" : "";
        button.textContent = `Людина ${i + 1}${prof}${person.confirmed ? " ✓" : ""}${active}`;
        button.className = "tool";
        button.disabled = busy;
        button.addEventListener("click", () => select(i));
        list.appendChild(button);
      });
    }

    // Накладання маски — через setOverlay (перестворення тегу при зміні src).
    setOverlay(s ? ((previewAddition ? addition : null) || diagnosticView || (s.reviewVisible && review && review.overlay ? review : (s.skinVisible && skin ? skin : s.displayMask()))) : null, s);

    // Профільний блок
    showProfile();
    layout();
  }

  function showProfile() {
    const s = state(), p = s && s.person();
    const profileVisible = !!(p && s.phase !== "auto");
    show("subjectGroup", profileVisible);
    if (!profileVisible) {
      const info = $("subjectInfo");
      if (info) info.textContent = "";
      return;
    }
    $(`subjectSelect`).value = p ? p.profile : "unknown";
    const label = PROFILE_LABELS[p.profile];
    $(`subjectInfo`).textContent = label
      ? `Людина ${s.selected + 1} · профіль: ${label} (вручну). Стартовий пресет застосовано; повзунки можна змінювати.`
      : `Людина ${s.selected + 1} · оберіть профіль вручну (жінка, чоловік, дитина) — застосується відповідний пресет.`;
  }

  function layout() {
    const r = rect(), overlay = $("workflowOverlay");
    if (r) {
      overlay.style.left = `${Math.round(r.left)}px`; overlay.style.top = `${Math.round(r.top)}px`;
      overlay.style.width = `${Math.round(r.width)}px`; overlay.style.height = `${Math.round(r.height)}px`;
    }
    renderMarkers();
  }

  function select(i) {
    if (busy || pendingJob) {
      log("ВИБІР ЛЮДИНИ: очікування завершення поточного завдання");
      notify("Дочекайтеся завершення поточного завдання або закрийте ласо.");
      return false;
    }
    const s = state();
    if (!s || !s.people()[i]) return false;
    if (s.selected === i && s.phase === "select" && s.visible && !s.reviewVisible && !s.diagnosticKey && !s.additionPreview && !s.skinVisible) return true;
    // Збій читання повзунків не повинен блокувати сам вибір людини.
    try { saveSettings(); } catch (error) { log("ЗБЕРЕЖЕННЯ НАЛАШТУВАНЬ: " + error.message); }
    s.select(i);
    s.visible = true; // клік по номеру має показати маску саме цієї людини
    render();
    try { Promise.resolve(syncSlidersForPerson(s.person())).catch(error => log("НАЛАШТУВАННЯ: " + error.message)); }
    catch (error) { log("НАЛАШТУВАННЯ: " + error.message); }
    log(`ВИБРАНО ЛЮДИНУ ${i + 1} · ${s.model} · маску перемкнено`);
    notify(`Обрано людину ${i + 1}`);
    return true;
  }

  function bind(id, fn) { $(id).addEventListener("click", () => action(fn)); }

  /* ---------- Дії ---------- */
  /* Крок А · Загальна маска BiRefNet: створює маску переднього плану (зелена на всіх).
     Без розділення людей — лише маску, без цифр. */
  async function runForeground(s) {
    if (!s.jpeg) {
      const captured = activeTrace
        ? await activeTrace.measure("capture_total", () => capture(s.docId, activeTrace))
        : await capture(s.docId);
      if (sessions.get(s.docId) !== s) return;
      Object.assign(s, captured);
    } else if (activeTrace) activeTrace.record("capture_cache", 0, {cache_hit:true});
    await job("foreground", s, {}, result => {
      s.setGeneral(result);
      if (result.empty) { s.markDetectFailed(); notify("Загальна маска порожня — натисніть «Виправити маску» для ласо."); return; }
      render();
      notify("Загальна маска готова. Одна людина: натисни Виділити шкіру. Кілька людей: спочатку Розділити людей.");
    });
  }

  /* Крок Б · Разділити людей: SAM 3.1 знаходить окремих людей в загальній масці.
     Після розділення з'являються цифри, які працюють (вибір людини). */
  async function runSeparate(s) {
    if (!s.general) { notify("Спершу створюйте загальну маску."); return; }
    await job("sam31", s, {mask:s.general.mask, diagnostics:true, box_experiment:true, addition_proposals:true}, inst => {
      s.confirmGeneral();
      s.addVariant("SAM31", inst);
      if(s.people().length===1) { s.select(0); syncSlidersForPerson(s.person()); }
      const readout = diagnosticReadout(inst.diagnostics, null, s.people());
      if (readout.summary) log("ПЕРЕВІРКА РАМОК: " + readout.summary);
      render();
      showMarkers(true);
      notify(inst.people.length===1
        ? "Знайдено одну людину: вибрано автоматично. Натисни Виділити шкіру, цифру вибирати не потрібно."
        : inst.people.length ? `SAM 3.1: знайдено ${inst.people.length}. Ліміт - 4. Перевірте кількість і руки; оберіть цифру. Якщо когось пропущено - додайте у ласо.`
        : "Людей не знайдено. Натисніть «Додати людину вручну» для ласо.");
    });
  }

  /* Авто-пошук: після відкриття фото самостійно створює загальну маску.
     Розділення людей — окремо, кнопкою «Разділити людей». */
  async function autoDetect(manual = false) {
    const s = state();
    if (manual && s) s.detectFailed = false;
    if (!s || s.general || s.detectFailed || busy || resetInFlight || !isOpen() || (api.engineReady && !api.engineReady())) return;
    const gen = generation, finish = beginOperation();
    const trace = createTrace(log, "foreground_auto");
    activeTrace = trace;
    let failed = true;
    busy = true;
    render();
    try {
      await trace.measure("engine_ready", () => ready());
      assertSession(s, gen);
      activity("Читання фото для маски…");
      if (pendingJob) await waitJob();
      else await runForeground(s);
      failed = false;
    } catch (error) {
      if (gen !== generation) return;
      s.markDetectFailed();
      log("АВТО-ПОШУК: " + error.message);
      notify("Авто-пошук не спрацював. Перевірте рушій і натисніть «Загальна маска», щоб повторити.");
    } finally {
      finish();
      if (gen === generation) { busy = false; if (!pendingJob) hideProgress(); render(); }
      trace.finish(failed); if (activeTrace === trace) activeTrace = null;
    }
  }

  /* Кнопка «Разділити людей»: розділяє загальну маску на окремих людей (SAM 3.1). */
  bind("workflowSeparate", async s => {
    if (!s) throw new Error("Відкрийте фото.");
    if (!s.general) { notify("Спершу створюйте загальну маску."); return; }
    if (s.variants.SAM31) { notify("Людей вже розділено. Щоб почати з нуля — «Скасувати всі дії»."); return; }
    await runSeparate(s);
  });

  bind("cutoutLayerButton", async s => {
    const person = s && (s.people().length ? s.person() : s.general);
    if (!person || !person.mask || person.empty) throw new Error("Оберіть людину з непорожньою маскою.");
    activity("Створення шару виділеної людини…");
    await api.cutout(s, person, s.people().length ? s.selected + 1 : "загальна маска");
    notify("Створено окремий шар людини з прозорим фоном. Зелена маска у шар не потрапляє.");
  });

  async function generateSkin(s) {
    if(!s)throw new Error("Відкрийте фото.");
    if(!s.variant()) {
      s.useGeneralAsSingle();syncSlidersForPerson(s.person());
    } else if(s.people().length===1 && s.phase==="auto") {
      s.select(0);syncSlidersForPerson(s.person());
    } else if(s.phase==="auto") {
      throw new Error("Після розділення кількох людей спочатку вибери цифру людини.");
    }
    const p=s.person();if(!p || p.empty)throw new Error("Оберіть людину з непорожньою маскою.");
    const before={id:p.id,mask:p.mask};saveSettings();
    const skinModel=$("workflowSkinModel") && $("workflowSkinModel").value || "sapiens2_1b";
    if(!["sapiens2_1b","sapiens2_04b"].includes(skinModel))throw new Error("Оберіть Sapiens2 1B або 0.4B.");
    await job("skin",s,{mask:p.mask,skin_model:skinModel},result=>{
      s.acceptSkin(result,before);
      log(`ШКІРА: людина ${s.selected+1}; ${result.skin_info && result.skin_info.model_name || skinModel}; CUDA; процес завершено, пам’ять моделі звільнено; окрема маска, без ретуші.`);
      notify("Sapiens2 завершила аналіз і вивантажена з пам’яті. Блакитне — окрема маска шкіри, без ретушування фото.");
    });
  }
  if($("workflowSkin"))bind("workflowSkin",generateSkin);
  if($("workflowSkinToggle"))bind("workflowSkinToggle",s=>s.toggleSkin());
  if($("workflowSkinEdit"))bind("workflowSkinEdit",async s=>{
    const p=s.person(),skin=s.skinForSelected();if(!p || !skin)throw new Error("Спершу виділіть шкіру.");
    const before={id:p.id,mask:p.mask};saveSettings();
    await job("skin_edit",s,{mask:skin.mask,limit:p.mask},result=>{
      if(!result.cancelled){s.acceptSkin(result,before);notify("Виправлено тільки шкіру; маска людини не змінена.");}
    });
  });

  /* В/Г · Виправити маску · ласо 1.9.8 (відкриває власне меню ласо) */
  bind("workflowEdit", async s => {
    const general = !s.people().length;
    const target = general ? s.general : s.person();
    if (general && s.variant()) {
      throw new Error("Для зміни загальної маски після розділення скиньте поточний сеанс; збережені маски людей не замінено.");
    }
    const before=s.people().map(p=>({id:p.id,mask:p.mask}));
    const joint=!general && s.people().length>=2 && s.people().length<=4;
    await job("edit", s, {mask:target.mask, limit:general ? null : s.general.mask,
      ...(joint ? {people_masks:before.map(p=>p.mask), selected:s.selected} :
        general ? {} : {other_masks:s.people().filter(p => p !== target).map(p => p.mask), review_overlay:true})}, result => {
      if (result.cancelled) return;
      // Редагування маски — явна дія користувача: навіть підтверджену маску
      // можна виправити (підтвердження не блокує явне виправлення).
      if (general) s.updateGeneral(result); else if(joint) s.editPeople(result,before); else s.editPerson(result);
      if (result.clipped) notify("Частини поза підтвердженою загальною маскою відсічено.");
      notify("Маска виправлена у ласо.");
    });
  });

  /* Вибрати профіль (хто на фото) */
  $(`subjectSelect`).addEventListener("change", event => {
    const s = state(), p = s && s.person();
    if (!p || busy) return;
    saveSettings();
    s.setProfile(event.target.value);
    if (event.target.value !== "unknown") {
      p.settings = profilePreset(event.target.value);
      restore(p.settings);
      log(`ПРОФІЛЬ: людина ${s.selected + 1} → ${event.target.value}`);
      notify(`Профіль «${PROFILE_LABELS[event.target.value]}» вибрано — пресет застосовано, повзунки можна змінити.`);
    }
    render();
  });

  /* Підтвердити людину → перехід до ретуші (кнопка з'являється в select) */
  bind("workflowConfirm", async s => {
    const p = s.person();
    if (!p) throw new Error("Виберіть людину.");
    saveSettings();
    try {
      s.confirmPerson();
      syncSlidersForPerson(s.person());
      notify(retouchStep(s));
    } catch (error) {
      notify(error.message);
    }
  });

  if ($("workflowDiagnosticStage")) $("workflowDiagnosticStage").addEventListener("change", event => {
    const s = state();
    if (!s || busy) return;
    s.additionPreview = false;
    s.skinVisible=false;
    s.diagnosticKey = event.target.value;
    s.reviewVisible = false;
    s.visible = true;
    render();
  });

  bind("workflowPreviewAddition", s => { s.previewAddition(); });
  bind("workflowApplyAddition", s => {
    saveSettings();
    const count = s.applyAddition();
    log(`ДОПОВНЕННЯ: людина ${s.selected+1}; додано ${count} пікс.; лише після підтвердження.`);
    notify("Доповнення застосовано. Перевірте маску; можна скасувати окремою кнопкою.");
  });
  bind("workflowUndoAddition", s => {
    saveSettings(); s.undoAddition();
    notify("Доповнення скасовано; попередню маску відновлено.");
  });
  bind("workflowReview", s => {
    s.skinVisible=false;
    s.additionPreview = false;
    s.diagnosticKey = "";
    if (!s.variant() || !s.variant().review || !s.variant().review.overlay) return;
    s.reviewVisible = !s.reviewVisible;
    s.visible = true;
    if (s.reviewVisible) notify("Червоне — нікому не призначені пікселі BiRefNet. Жовте — перетини масок. Це лише перевірка; вирізаний шар використовує маску вибраної людини.");
  });
  bind("workflowAdd", async s => {
    await job("edit", s, {blank:true, limit:s.general.mask}, result => {
      if (!result.cancelled) {
        if (!s.variant()) { s.confirmGeneral(); s.addVariant(s.model, {people:[]}); }
        s.addPerson(result);
        notify("Пропущену людину додано. За потреби переставте цифру та підтвердьте.");
      }
    });
  });
  bind("workflowRemove", s => {
    saveSettings();
    s.removePerson();
    syncSlidersForPerson(s.person());
    notify("Виявлення прибрано.");
  });
  bind("workflowBack", s => { saveSettings(); s.phase = "select"; s.variant().countConfirmed = false; });
  $(`workflowMove`).addEventListener("click", () => {
    if (busy) return;
    moving = !moving;
    render();
    if (moving) notify("Клацніть над головою, щоб поставити цифру.");
  });
  bind("workflowResume", async () => {});
  bind("workflowReset", async s => {
    if (resetFor !== s) {
      resetFor = s;
      notify("Увага: це видалить маски й ручні правки поточного сеансу з пам'яті. Підтвердьте ще раз або скасуйте.");
      return;
    }
    // No job is running inside this action, but release its cached photo.
    if(api.resetRetouch)await api.resetRetouch(s.docId);
    await release(null, s.photoId);
    const clean = new WorkflowState(s.docId); clean.detectFailed = true;
    sessions.set(s.docId, clean);
    resetFor = null;
    notify("Сеанс скинуто. Шари ретуші приховано, не видалено. Можна почати з нуля.");
  });
  $(`workflowCancelReset`).addEventListener("click", () => { resetFor = null; render(); });
  if ($("workflowLogButton")) $("workflowLogButton").addEventListener("click", () => {
    if (api.openLog) api.openLog();
  });

  // Запам'ятовуємо ручні налаштування одразу.
  document.querySelectorAll(".setting-slider").forEach(el => el.addEventListener("input", saveSettings));
  const mixEl = $(`mixSlider`);
  if (mixEl) mixEl.addEventListener("input", saveSettings);
  $(`presetSelect`).addEventListener("change", saveSettings);

  return {
    render, layout, showProfile, autoDetect, showMarkers,
    getState: () => state(),
    isBusy: () => busy || !!pendingJob,
    // Діагностика зберігається лише в панелі; вона не розгортає додаткове меню.
    reportMarkerInput(event, point, handled) {
      const vp = viewport();
      if (!handled && (!point || !vp || point.x < 0 || point.y < 0 || point.x > vp.w || point.y > vp.h)) return;
      const s = state(), debug = $("workflowSelectionDebug");
      const where = point ? `x ${Math.round(point.x)}, y ${Math.round(point.y)}` : "натискання кнопки без координат";
      const result = handled ? `цифру розпізнано; поточна людина ${s ? s.selected+1 : "—"}` : "цифру не розпізнано";
      const text = `${event.type || "Натискання"}: ${where}; ${result}.`;
      if (debug) debug.textContent = text;
      log("ЦИФРИ: " + text);
    },
    // Вибір за target працює і з клавіатурою / native-click без clientX.
    handleMarkerEvent(event) {
      if (event.type !== "click") return false;
      const s = state();
      if (!s) return false;
      for (let node = event.target; node; node = node.parentNode) {
        if (typeof node.getAttribute !== "function") continue;
        const index = node.getAttribute("data-person-index");
        if (index === null || index === undefined) continue;
        if (node.getAttribute("data-marker-doc") !== String(s.docId) || !/^\d+$/.test(index) ||
            !s.people()[Number(index)]) return false;
        moving = false;
        return select(Number(index));
      }
      return false;
    },
    // На down лише резервуємо коло від панорами; вибір — тільки на click.
    isMarkerPoint(point) { return !!markerAt(point); },
    pickMarker(point) {
      const target = markerAt(point);
      return target ? select(target.index) : false;
    },
    retouchSelected() { return action(async s=>{
      if(!api.retouch)throw new Error("Немає native ретуші у цій збірці");
      const gen=generation;
      const result=await api.retouch({session:s,run:async(op,extra)=>{
        let result;await job(op,s,extra,value=>{result=value;});assertSession(s,gen);return result;
      },validate:()=>assertSession(s,gen)});
      s.skinVisible=false;s.visible=false;
      notify(result.zero ? "ДО: сила 0%, нових шарів немає." : "ПІСЛЯ: окремий шар у Photoshop. Кнопка ДО/ПІСЛЯ перемикає цю людину.");
    }); },
    hasSessionMask() { const s = state(); return !!(s && s.general); },
    resetAll() {
      const s = state(), oldJob = pendingJob, previous = activeCompletion;
      const gen = ++generation;
      resetFor = null; moving = false; pendingJob = null;
      resetInFlight = true; busy = true;
      hideProgress(); render();
      return release(oldJob && oldJob.id, s && s.photoId).then(() => previous).then(async () => {
        if(gen!==generation)return false;
        if(s && api.resetRetouch)await api.resetRetouch(s.docId);
        if(s){const clean=new WorkflowState(s.docId);clean.detectFailed=true;sessions.set(s.docId,clean);}
        return true;
      }).catch(error => {
        log("СКАСУВАННЯ: " + error.message);
        notify("Скасування не завершено: " + error.message + ". Маски збережено; перевірте журнал.");
        return false;
      }).finally(() => { if (gen === generation) { resetInFlight = false; busy = false; render(); } });
    },
    toggleMask() { const s = state(); if (s && s.general) { s.visible = !s.visible; render(); } },
    sync() {
      const d = doc(), id = d ? d.id : null;
      if (api.documentIds) {
        const open = new Set(api.documentIds());
        sessions.forEach((session, key) => {
          if (!open.has(key)) {
            const job = pendingJob && pendingJob.docId === key ? pendingJob : null;
            if (job) pendingJob = null;
            release(job && job.id, session.photoId).catch(() => {}); sessions.delete(key);
          }
        });
      }
      if (!isOpen()) return;
      if (shownDoc !== id) {
        const wasSame = shownDoc === id;
        shownDoc = id; resetFor = null; moving = false;
        render();
        // При зміні документа або при першому відкритті — автоматичний пошук
        if (!wasSame && id) autoDetect();
      } else if (!busy && state() && !state().general) {
        autoDetect();
      }
    },
    place(point) {
      if (!moving || busy) return false;
      const s = state(), r = rect(), vp = viewport();
      if (!s || !s.person() || !r || !vp) return false;
      if (point.x < 14 || point.x > vp.w - 14 || point.y < 14 || point.y > vp.h - 14) return true;
      const markerRect = {x:point.x-r.left-14, y:point.y-r.top-14, w:28, h:28};
      if (point.y + 14 + 6 > r.top + s.person().head.y * r.height || markerHitsHead(point, s.people(), r, 28) ||
          markerTouchesMasks(markerRect, s.people().concat(s.general ? [s.general] : []), r)) {
        notify("Оберіть вільне місце над головою: коло не має торкатися маски жодної людини.");
        return true;
      }
      s.person().marker = {x:(point.x - r.left) / r.width, y:(point.y - r.top) / r.height};
      moving = false;
      render();
      return true;
    }
  };
}

module.exports = {createPeoplePanel, profilePreset, diagnosticReadout};
