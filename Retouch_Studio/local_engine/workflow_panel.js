/* 2.0.2 — панель перевірки масок. Ні запису пікселів, ні прямокутних зон. */
const { WorkflowState, personMarkerPositions, markerHitsHead } = require("./workflow_state.js");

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
  const sessions = new Map();
  let busy = false, moving = false, shownDoc = null, resetFor = null;
  let pendingJob = null;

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
    restore(p.settings || profilePreset("woman"));
  }
  function showProfile() {
    const s = state(), p = s && s.person();
    const show = !!(p && s.phase !== "general" && s.phase !== "initial");
    $("subjectGroup").style.display = show ? "block" : "none";
    $("subjectSelect").disabled = busy || !show;
    $("subjectSelect").value = p ? p.profile : "unknown";
    $("subjectInfo").style.display = "block";
    if (!show) {
      $("subjectInfo").textContent = "";
      return;
    }
    const label = PROFILE_LABELS[p.profile];
    $("subjectInfo").textContent = label
      ? `Людина ${s.selected + 1} · профіль: ${label} (вручну). Стартовий пресет застосовано; повзунки можна змінювати.`
      : `Людина ${s.selected + 1} · оберіть профіль вручну (жінка, чоловік, дитина) — застосується відповідний пресет.`;
  }
  async function post(path, payload) {
    const response = await timeout(fetch(`${endpoint()}${path}`, {method:"POST",
      headers:{"Content-Type":"text/plain"}, body:JSON.stringify(payload)}), 30000, "Рушій не відповів за 30 с");
    const data = JSON.parse(await timeout(response.text(), 30000, "Не отримано відповідь рушія"));
    if (!response.ok || !data.ok) throw new Error(data.error || "Запит відхилено");
    return data;
  }
  async function waitJob() {
    // Після мережевої помилки ID зберігається: наступний клік продовжує опитування,
    // а НЕ запускає ще одне вікно ласо і НЕ перезаписує правки.
    while (pendingJob) {
      const value = await post("/workflow/poll", {job_id:pendingJob.id});
      if (value.state === "error") { pendingJob = null; throw new Error(value.error); }
      if (value.state === "done") {
        const current = pendingJob;
        pendingJob = null;
        current.accept(value.result);
        return;
      }
      await new Promise(resolve => setTimeout(resolve, 900));
    }
  }
  /* 2.0.2: фото шлемо частинами (≤2 МБ баз64), а не одним великим POST —
     UXP може «Network request failed» на великій тілі, особливо якщо на
     порту 8765 старий рушій. photo_id прив'язує завдання до знімку в пам'яті
     рушія; сам JPEG нікуди на диск не пишемо. */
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
  async function job(op, s, extra, accept) {
    await uploadPhoto(s);
    const value = await post("/workflow/start", {op, photo_id:s.photoId, ...extra});
    pendingJob = {id:value.job_id, accept};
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
    } finally { busy = false; render(); }
  }
  function renderMarkers() {
    const s = state(), area = $("workflowMarkers"), r = rect();
    clear(area);
    if (!s || !r || s.phase === "initial" || s.phase === "general" || !s.people().length) return;
    const points = personMarkerPositions(s.people(), r, viewport(), 26);
    s.people().forEach((p, i) => {
      const pos = points[i];
      if (!pos) return; // якщо немає місця поза головою — цифра доступна у списку праворуч
      const b = document.createElement("button");
      b.type = "button";
      b.className = "face-chip" + (s.selected === i ? " selected" : "");
      b.textContent = String(i + 1);
      b.title = `Людина ${i + 1}${PROFILE_LABELS[p.profile] ? " · " + PROFILE_LABELS[p.profile] : ""}`;
      b.style.left = `${Math.round(r.left + pos.x)}px`;
      b.style.top = `${Math.round(r.top + pos.y)}px`;
      b.style.borderWidth = "0";
      b.style.outline = "none";
      b.style.boxShadow = "none";
      ["pointerdown", "mousedown"].forEach(e => b.addEventListener(e, event => event.stopPropagation()));
      b.addEventListener("click", () => select(i));
      b.disabled = busy;
      area.appendChild(b);
    });
  }
  function render() {
    const s = state(), p = s && s.person();
    const hasGeneral = !!(s && s.general), hasVariant = !!(s && s.variant());
    const hasBoth = !!(s && s.variants.M && s.variants.X);
    const phase = s ? s.phase : "initial";
    const single = !!(s && s.people().length === 1);
    const texts = {
      initial:"А · Створіть загальну маску BiRefNet. Вона виділяє передній план і може захопити предмети чи фон.",
      general:"А · Перевірте загальну маску, за потреби виправте у ласо 1.9.8, потім натисніть «Далі».",
      count: single
        ? `Б/В · Виявлено 1 людину (RTMDet ${s.model}). Розділення не потрібне — збережено перевірену загальну маску. Якщо нікого не пропущено, натисніть «Далі».`
        : `Б · Виявлено: ${s ? s.people().length : 0} (RTMDet ${s ? s.model : "M"}). Перевірте цифри біля голів, додайте пропущених або приберіть зайві виявлення.`,
      person: single
        ? "В · Одна людина: маску взято з перевіреної загальної маски (можна підправити у ласо). Оберіть профіль і підтвердьте."
        : `Г · Людина ${s ? s.selected + 1 : 1} із ${s ? s.people().length : 0} (RTMDet ${s ? s.model : "M"}). Перевірте чужі руки й пальці, підправте у ласо, оберіть профіль і підтвердьте.`,
      "skin-pending":`Маску та профіль людини ${s ? s.selected + 1 : 1} підтверджено ✓. Етап Д (виділення шкіри цієї людини та запис шарів ретуші) ще попереду — ретуш поки заблокована. Можна перейти до іншої цифри.`
    };
    $("workflowStatus").textContent = busy ? "Працюю… Якщо відкрито ласо: Ctrl+S повертає маску у плагін, закриття — запитає про зміни." : texts[phase];
    $("stepsPill").textContent = busy ? "Очікування моделі / ласо" : texts[phase];
    const show = (id, visible, enabled) => {
      const el = $(id);
      if (!el) return;
      el.style.display = visible ? "block" : "none";
      el.disabled = busy || !enabled;
    };
    show("workflowStart", phase === "initial", !!s);
    if ($("findFacesButton")) {
      $("findFacesButton").disabled = busy || !s || hasGeneral;
    }
    show("workflowEdit", hasGeneral && phase !== "initial", phase === "general" || (phase !== "count" && !!p));
    show("workflowNext", phase !== "initial" && phase !== "skin-pending", phase === "general" || phase === "count" || hasVariant);
    $("workflowNext").textContent = phase === "general"
      ? "Далі · загальну маску перевірено"
      : phase === "count"
        ? (single ? "Далі · на фото 1 людина" : "Далі · кількість людей правильна")
        : "Підтвердити маску вибраної людини";
    show("workflowSecond", hasVariant && !hasBoth && (!single || phase === "count"), !!s && !s.variants.X);
    if ($("workflowModels")) $("workflowModels").style.display = hasBoth ? "block" : "none";
    show("workflowChooseM", hasBoth, !!(s && s.variants.M));
    show("workflowChooseX", hasBoth, !!(s && s.variants.X));
    if (hasBoth) {
      $("workflowChooseM").textContent = `Модель RTMDet M${s.hasEdits("M") ? " (є ручні правки)" : ""}${s.model === "M" ? " · вибрана" : ""}`;
      $("workflowChooseX").textContent = `Модель RTMDet X${s.hasEdits("X") ? " (є ручні правки)" : ""}${s.model === "X" ? " · вибрана" : ""}`;
    }
    show("workflowAdd", hasVariant && phase === "count", true);
    show("workflowRemove", hasVariant && phase === "count", !!p);
    show("workflowMove", hasVariant && !!p, true);
    $("workflowMove").textContent = moving ? "Скасувати переставляння цифри" : "Переставити цифру · клік поза головою";
    show("workflowBack", hasVariant && phase !== "count", true);
    $("workflowResume").style.display = pendingJob && !busy ? "block" : "none";
    $("workflowReset").textContent = resetFor === s && s ? "Так · скинути маски цього сеансу" : "Новий сеанс · зі скиданням масок";
    $("workflowCancelReset").style.display = resetFor === s && s ? "block" : "none";
    $("workflowReset").disabled = busy || !!pendingJob || !hasGeneral;
    $("previewMaskButton").disabled = !hasGeneral;
    $("previewMaskButton").classList.toggle("mask-active", hasGeneral && s.visible);
    if ($("showHide")) {
      $("showHide").disabled = !hasGeneral;
      $("showHide").classList.toggle("active", hasGeneral && s.visible);
    }
    const list = $("workflowPeople");
    clear(list);
    if (s && phase !== "general" && phase !== "initial") {
      s.people().forEach((person, i) => {
        const button = document.createElement("button");
        button.type = "button";
        const prof = PROFILE_LABELS[person.profile] ? ` · ${PROFILE_LABELS[person.profile]}` : "";
        button.textContent = `Людина ${i + 1}${prof}${person.confirmed ? " ✓" : ""}${i === s.selected ? " (активна)" : ""}`;
        button.className = "tool";
        button.disabled = busy;
        button.addEventListener("click", () => select(i));
        list.appendChild(button);
      });
    }
    const mask = s ? s.displayMask() : null;
    const overlay = $("workflowOverlay");
    if (mask && mask.overlay) {
      const src = "data:image/png;base64," + mask.overlay;
      if (overlay.getAttribute("src") !== src) overlay.src = src;
    }
    overlay.style.display = mask && s.visible ? "block" : "none";
    showProfile();
    layout();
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
    if (busy) return;
    const s = state();
    if (!s || !s.people()[i]) return;
    saveSettings();
    s.selected = i;
    if (s.variant().countConfirmed) s.phase = s.person().confirmed ? "skin-pending" : "person";
    syncSlidersForPerson(s.person());
    render();
  }
  function bind(id, fn) { $(id).addEventListener("click", () => action(fn)); }
  bind("workflowStart", async s => {
    if (!s) throw new Error("Відкрийте фото.");
    if (s.general) {
      notify("Загальна маска вже створена. Щоб почати з нуля, натисніть «Новий сеанс · зі скиданням масок».");
      return;
    }
    if (!s.jpeg) {
      const captured = await capture(s.docId);
      Object.assign(s, captured);
    }
    await job("foreground", s, {}, result => s.setGeneral(result));
  });
  bind("workflowNext", async s => {
    if (s.phase === "general") {
      if (!s.general || s.general.empty) throw new Error("Загальна маска порожня.");
      await job("instances", s, {mask:s.general.mask, model:"M"}, result => {
        s.confirmGeneral();
        s.addVariant("M", result);
      });
      return; // кількість завжди потребує перегляду користувачем
    }
    if (s.phase === "count") {
      s.confirmCount();
      syncSlidersForPerson(s.person());
    } else if (s.phase === "person") {
      saveSettings();
      s.confirmPerson();
    }
  });
  bind("workflowEdit", async s => {
    const general = s.phase === "general", target = general ? s.general : s.displayMask();
    await job("edit", s, {mask:target.mask, limit:general ? null : s.general.mask}, result => {
      if (result.cancelled) return;
      if (general) s.setGeneral(result); else s.editPerson(result);
      if (result.clipped) notify("Частини поза підтвердженою загальною маскою відсічено.");
    });
  });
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
  }));
  bind("workflowAdd", async s => {
    await job("edit", s, {blank:true, limit:s.general.mask}, result => {
      if (!result.cancelled) {
        s.addPerson(result);
        notify("Пропущену людину додано. За потреби переставте цифру та підтвердьте кількість.");
      }
    });
  });
  bind("workflowRemove", s => {
    saveSettings();
    s.removePerson();
    syncSlidersForPerson(s.person());
  });
  bind("workflowBack", s => { saveSettings(); s.phase = "count"; s.variant().countConfirmed = false; });
  $("workflowMove").addEventListener("click", () => {
    if (busy) return;
    moving = !moving;
    render();
    if (moving) notify("Клацніть над головою або збоку (не на голові чи обличчі), щоб поставити цифру.");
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
  });
  $("workflowCancelReset").addEventListener("click", () => { resetFor = null; render(); });
  $("subjectSelect").addEventListener("change", event => {
    const s = state(), p = s && s.person();
    if (!p || busy) return;
    p.profile = event.target.value;
    p.confirmed = false;
    if (s.phase === "skin-pending") s.phase = "person";
    if (p.profile === "unknown") {
      p.settings = null;
      render();
      return;
    }
    p.settings = profilePreset(p.profile);
    restore(p.settings);
    log(`ПРОФІЛЬ: людина ${s.selected + 1} → ${p.profile}`);
    notify(`Профіль «${PROFILE_LABELS[p.profile]}» вибрано — пресет застосовано, повзунки можна змінити вручну.`);
    render();
  });
  // Запам'ятовуємо ручні налаштування одразу, також перед зміною документа Photoshop.
  document.querySelectorAll(".setting-slider").forEach(el => el.addEventListener("input", saveSettings));
  $("mixSlider").addEventListener("input", saveSettings);
  $("presetSelect").addEventListener("change", saveSettings);
  return {
    render, layout, showProfile,
    hasSessionMask() { const s = state(); return !!(s && s.general); },
    toggleMask() { const s = state(); if (s && s.general) { s.visible = !s.visible; render(); } },
    sync() {
      const d = doc(), id = d ? d.id : null;
      if (shownDoc !== id) { shownDoc = id; resetFor = null; moving = false; render(); }
    },
    place(point) {
      if (!moving || busy) return false;
      const s = state(), r = rect(), vp = viewport();
      if (!s || !s.person() || !r || !vp) return false;
      if (point.x < 13 || point.x > vp.w - 13 || point.y < 13 || point.y > vp.h - 13) return true;
      if (markerHitsHead(point, s.people(), r, 26)) {
        notify("Не ставте цифру на голову чи обличчя — клацніть трохи вище або збоку.");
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
