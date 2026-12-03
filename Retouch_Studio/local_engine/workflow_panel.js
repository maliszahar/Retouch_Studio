/* 2.0.13 — контекстно-залежна панель перевірки масок.
   Жодна «глуха» кнопка: кнопки з'являються/прибираються за станом.
   Ні запису пікселів, ні прямокутних зон. */
const { WorkflowState, personMarkerPositions, markerHitsHead, markerTouchesMasks } = require("./workflow_state.js");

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

function createPeoplePanel(api) {
  const {$, doc, clear, notify, log, rect, viewport, capture, ready, endpoint,
    snapshot, restore, timeout} = api;
  const activity = api.activity || (() => {});
  const sessions = new Map();
  let busy = false, moving = false, shownDoc = null, resetFor = null;
  let pendingJob = null;
  let overlaySource = null, overlayNode = null;
  let markerTargets = [];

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
    const response = await timeout(fetch(`${endpoint()}${path}`, {method:"POST",
      headers:{"Content-Type":"text/plain"}, body:JSON.stringify(payload)}), 30000, "Рушій не відповів за 30 с");
    const data = JSON.parse(await timeout(response.text(), 30000, "Не отримано відповідь рушія"));
    if (!response.ok || !data.ok) throw new Error(data.error || "Запит відхилено");
    return data;
  }
  async function uploadPhoto(s) {
    if (!s.photoId) {
      s.photoId = "p" + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
    }
    const jpeg = s.jpeg || "";
    const total = Math.max(1, Math.ceil(jpeg.length / (2 * 1024 * 1024)));
    for (let i = 0; i < total; i++) {
      const chunk = jpeg.slice(i * 2 * 1024 * 1024, (i + 1) * 2 * 1024 * 1024);
      const value = await post("/workflow/photo_chunk", {photo_id:s.photoId, index:i, total:total, chunk});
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
      activity(pendingJob.label);
      const value = await post("/workflow/poll", {job_id:pendingJob.id});
      if (value.state === "error") {
        pendingJob = null;
        hideProgress();
        throw new Error(value.error);
      }
      if (value.state === "done") {
        const current = pendingJob;
        pendingJob = null;
        hideProgress();
        current.accept(value.result);
        return;
      }
      if (typeof value.progress === "number") updateProgress(value.progress, value.elapsed);
      await new Promise(resolve => setTimeout(resolve, 900));
    }
  }
  async function job(op, s, extra, accept) {
    const labels = {foreground:"Пошук загальної маски · BiRefNet…",
      instances:`Розділення людей · RTMDet ${extra.model || "M"}…`, edit:"Редагування маски · ласо…"};
    activity(labels[op] || "Обробка…");
    updateProgress(0, null);
    await uploadPhoto(s);
    const value = await post("/workflow/start", {op, photo_id:s.photoId, ...extra});
    pendingJob = {id:value.job_id, accept, label:labels[op]};
    updateProgress(0, null);
    await waitJob();
  }
  async function action(fn) {
    if (busy) return;
    busy = true;
    moving = false;
    render();
    try {
      await ready();
      if (pendingJob) await waitJob();
      else await fn(state());
    } catch (error) {
      log("ЛЮДИ: " + error.message);
      notify(error.message + (pendingJob ? " Наступний клік продовжить очікування цього ж завдання." : ""));
    } finally { busy = false; if (!pendingJob) hideProgress(); render(); }
  }

  /* ---------- Рендерінг ---------- */
  function renderMarkers() {
    const s = state(), area = $("workflowMarkers"), r = rect();
    clear(area);
    markerTargets = [];
    if (!s || !r) return;
    // Явні px замість 100%: UXP не завжди розраховує абсолютний flex-шар.
    const vp = viewport();
    if (!vp || !vp.w || !vp.h) return;
    area.style.width = Math.round(vp.w) + "px";
    area.style.height = Math.round(vp.h) + "px";
    area.style.display = "block";
    if (s.phase === "auto" && !s.people().length) return;
    if (!s.people().length) return;
    const points = personMarkerPositions(s.people(), r, viewport(), 28, s.general ? [s.general] : []);
    s.people().forEach((p, i) => {
      const pos = points[i];
      if (!pos) return; // якщо немає місця поза головою — цифра доступна у списку
      // Форма 2.0.3–2.0.4: пряма native-кнопка, цифра на самій кнопці.
      const b = document.createElement("button");
      b.type = "button";
      b.setAttribute("data-person-index", String(i));
      b.setAttribute("data-marker-doc", String(s.docId));
      b.setAttribute("aria-label", `Людина ${i + 1}`);
      b.disabled = busy || !!pendingJob;
      b.className = "person-marker" + (s.selected === i ? " selected" : "");
      b.textContent = String(i + 1);
      b.title = `Людина ${i + 1}${PROFILE_LABELS[p.profile] ? " · " + PROFILE_LABELS[p.profile] : ""}`;
      b.style.width = "28px";
      b.style.height = "28px";
      b.style.left = `${Math.round(r.left + pos.x)}px`;
      b.style.top = `${Math.round(r.top + pos.y)}px`;
      // Прозоре оформлення; фактичний native-стан перевіряється у Photoshop.
      b.style.backgroundColor = "transparent";
      b.style.border = "1px solid #cfd4dd";
      b.style.color = s.selected === i ? "#7ee787" : "#cfd4dd";
      b.style.borderColor = s.selected === i ? "#7ee787" : "#cfd4dd";
      b.style.outline = "none";
      b.style.boxShadow = "none";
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
    retouch: "Г · Ретушувати можна: обранна людина підтверджена. Натисніть «Применити»."
  };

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
    const hasBoth = !!(s && s.variants.M && s.variants.X);
    const single = !!(s && people.length === 1);
    const canRetouch = !!(s && s.canRetouch());

    if ($("cutoutLayerButton")) $("cutoutLayerButton").disabled = busy || !p || !p.mask || p.empty;

    // Текст стану
    $(`workflowStatus`).textContent = busy
      ? "Працюю… Якщо відкрито ласо: Ctrl+S повертає маску у плагін, закриття — запитає про зміни."
      : (s ? STATUS[phase] : "А · Авто-пошук: знайдені люди, зелена маска на всіх.");
    $(`stepsPill`).textContent = busy ? "Очікування моделі / ласо" : (s ? STATUS[phase] : STATUS.auto);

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
    show("workflowAdd", hasVariant && phase === "select");
    show("workflowRemove", hasVariant && people.length > 1 && phase === "select");
    show("workflowMove", hasVariant && !!p && phase === "select");

    // Перехід до другої моделі
    show("workflowSecond", hasGeneral && !hasBoth && phase !== "retouch");
    if ($("workflowModels")) $(`workflowModels`).style.display = hasBoth ? "block" : "none";
    show("workflowChooseM", hasBoth, false);
    show("workflowChooseX", hasBoth, false);
    // Вказувати, що у вибраній моделі є ручні правки (щоб не перегублювати працю)
    if (hasBoth) {
      if ($("workflowChooseM")) $(`workflowChooseM`).textContent = "Вибрати RTMDet M" + (s.hasEdits("M") ? " · є ручні правки" : "");
      if ($("workflowChooseX")) $(`workflowChooseX`).textContent = "Вибрати RTMDet X" + (s.hasEdits("X") ? " · є ручні правки" : "");
    }

    // Повернення до перевірки кількості
    show("workflowBack", hasVariant && phase !== "auto");

    // Скидання / скасування скидання
    show("workflowReset", hasGeneral);
    show("workflowCancelReset", resetFor === s && s);
    show("workflowResume", pendingJob && !busy);

    // Приховати все етапне меню, якщо маску немає
    const menuVisible = !!s && hasGeneral;
    ["workflowEdit", "workflowConfirm", "workflowSecond", "workflowModels",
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
    setOverlay(s ? s.displayMask() : null, s);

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
    if (s.selected === i && s.phase === "select" && s.visible) return true;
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
      const captured = await capture(s.docId);
      Object.assign(s, captured);
    }
    await job("foreground", s, {}, result => {
      if (result.empty) { s.markDetectFailed(); notify("Загальна маска порожня — зробіть її вручну у ласо."); return; }
      s.setGeneral(result);
      render();
      notify("Загальна маска готова — зелена маска на всіх. Натисніть «Разділити людей».");
    });
  }

  /* Крок Б · Разділити людей: RTMDet M знаходить окремих людей в загальній масці.
     Після розділення з'являються цифри, які працюють (вибір людини). */
  async function runSeparate(s) {
    if (!s.general) { notify("Спершу створюйте загальну маску."); return; }
    await job("instances", s, {mask:s.general.mask, model:"M"}, inst => {
      s.confirmGeneral();
      s.addVariant("M", inst);
      render();
      showMarkers(true);
      notify(inst.people.length
        ? `Разділено ${inst.people.length} людини. Оберіть цифру, щоб працювати з людиною.`
        : "Людей не знайдено. Оберіть «Загальна маска», щоб зробити маску вручну.");
    });
  }

  /* Авто-пошук: після відкриття фото самостійно створює загальну маску.
     Розділення людей — окремо, кнопкою «Разділити людей». */
  async function autoDetect() {
    const s = state();
    if (!s || s.general || busy || (api.engineReady && !api.engineReady())) return;
    busy = true;
    render();
    try {
      await ready();
      activity("Читання фото для маски…");
      await runForeground(s);
    } catch (error) {
      s.markDetectFailed();
      log("АВТО-ПОШУК: " + error.message);
      notify("Авто-пошук не спрацював — натисніть «Загальна маска», щоб зробити маску вручну.");
    } finally { busy = false; if (!pendingJob) hideProgress(); render(); }
  }

  /* Кнопка «Разділити людей»: розділяє загальну маску на окремих людей (RTMDet M). */
  bind("workflowSeparate", async s => {
    if (!s) throw new Error("Відкрийте фото.");
    if (!s.general) { notify("Спершу створюйте загальну маску."); return; }
    if (s.variants.M) { notify("Людей вже розділено. Щоб почати з нуля — «Скасувати всі дії»."); return; }
    await runSeparate(s);
  });

  bind("cutoutLayerButton", async s => {
    const person = s && s.person();
    if (!person || !person.mask || person.empty) throw new Error("Оберіть людину з непорожньою маскою.");
    activity("Створення шару виділеної людини…");
    await api.cutout(s, person, s.selected + 1);
    notify("Створено окремий шар людини з прозорим фоном. Зелена маска у шар не потрапляє.");
  });

  /* В/Г · Виправити маску · ласо 1.9.8 (відкриває власне меню ласо) */
  bind("workflowEdit", async s => {
    const general = s.phase === "auto";
    const target = general ? s.general : s.displayMask();
    await job("edit", s, {mask:target.mask, limit:general ? null : s.general.mask}, result => {
      if (result.cancelled) return;
      // Редагування маски — явна дія користувача: навіть підтверджену маску
      // можна виправити (підтвердження не блокує явне виправлення).
      if (general) s.updateGeneral(result); else s.editPerson(result);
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
      notify(s.canRetouch()
        ? "Людина підтверджена — ретуш можливий. Налаштуйте повзунки і натисніть «Применити»."
        : "Оберіть профіль людини, щоб включити ретуш.");
    } catch (error) {
      notify(error.message);
    }
  });

  /* Спробувати другу модель RTMDet X */
  bind("workflowSecond", async s => {
    saveSettings();
    const hadEditsM = s.hasEdits("M");
    await job("instances", s, {mask:s.general.mask, model:"X"}, result => {
      s.addVariant("X", result);
      s.choose("X");
    });
    syncSlidersForPerson(s.person());
    notify(hadEditsM
      ? "Показано RTMDet X окремо. Ваші ручні правки в RTMDet M збережено — перемикайте моделі кнопками без втрат."
      : "Показано RTMDet X. Порівняйте з RTMDet M кнопками вибору моделі та залиште кращий варіант.");
  });
  ["M", "X"].forEach(model => bind("workflowChoose" + model, s => {
    saveSettings();
    s.choose(model);
    syncSlidersForPerson(s.person());
    notify("Вибрана модель RTMDet " + model);
  }));
  bind("workflowAdd", async s => {
    await job("edit", s, {blank:true, limit:s.general.mask}, result => {
      if (!result.cancelled) {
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
  bind("workflowReset", s => {
    if (resetFor !== s) {
      resetFor = s;
      notify("Увага: це видалить маски й ручні правки поточного сеансу з пам'яті. Підтвердьте ще раз або скасуйте.");
      return;
    }
    sessions.set(s.docId, new WorkflowState(s.docId));
    resetFor = null;
    notify("Сеанс скинуто — можете почати з нуля.");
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
    hasSessionMask() { const s = state(); return !!(s && s.general); },
    resetAll() {
      // 2.0.13: закриття × або «Скасувати всі дії» — чисте скидання сеансу.
      sessions.forEach((s, id) => sessions.set(id, new WorkflowState(id)));
      resetFor = null; moving = false; pendingJob = null;
      hideProgress();
      render();
    },
    toggleMask() { const s = state(); if (s && s.general) { s.visible = !s.visible; render(); } },
    sync() {
      const d = doc(), id = d ? d.id : null;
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

module.exports = {createPeoplePanel, profilePreset};
