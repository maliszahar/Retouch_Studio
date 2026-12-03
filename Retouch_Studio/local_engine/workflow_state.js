/* 2.0.8 — незалежний від DOM стан. Контекстно-залежний сценарій:
   auto → виявлені люди з загальною масок (зеленою) + цифри → select
   (обранна людина) → retouch (рetouch можливий). Маски M/X і правки
   зберігаються окремо. Жодна «глуха» кнопка: кнопки з'являються за станом. */

function intersects(a, b, pad = 0) {
  return a.x < b.x + b.w + pad && a.x + a.w + pad > b.x &&
         a.y < b.y + b.h + pad && a.y + a.h + pad > b.y;
}

/* Цифри лише над головами. Якщо зверху немає місця у видимій області,
   не накладаємо коло на людину: її можна вибрати у списку панелі. */
function personMarkerPositions(people, photo, viewport, size = 28) {
  const gap = 6, placed = [], result = new Array(people.length).fill(null);
  const bounds = {x: -photo.left, y: -photo.top, w: viewport.w, h: viewport.h};
  const boxes = people.map(p => ({
    x: p.head.x * photo.width,
    y: p.head.y * photo.height,
    w: p.head.w * photo.width,
    h: p.head.h * photo.height,
  }));
  people.forEach((p, i) => {
    if (!p.marker) return;
    const r = {x: p.marker.x * photo.width - size / 2, y: p.marker.y * photo.height - size / 2, w: size, h: size};
    if (r.y + size + gap <= boxes[i].y && r.x >= bounds.x && r.y >= bounds.y && r.x + size <= bounds.x + bounds.w && r.y + size <= bounds.y + bounds.h &&
        !boxes.some(b => intersects(r, b, 2)) && !placed.some(b => intersects(r, b, 2))) {
      result[i] = r;
      placed.push(r);
    }
  });
  boxes.forEach((box, i) => {
    if (result[i]) return;
    const cx = box.x + box.w / 2 - size / 2;
    // Спершу прямо над головою; за потреби трохи вище/вбік, але не на голову.
    const candidates = [];
    for (let row = 0; row < people.length + 1; row++) {
      const y = box.y - size - gap - row * (size + gap);
      for (const dx of [0, -(size + gap), size + gap]) candidates.push({x: cx + dx, y});
    }
    for (const c of candidates) {
      const r = {x: c.x, y: c.y, w: size, h: size};
      if (r.x < bounds.x || r.y < bounds.y || r.x + size > bounds.x + bounds.w || r.y + size > bounds.y + bounds.h) continue;
      if (boxes.some(b => intersects(r, b, 2)) || placed.some(b => intersects(r, b, 2))) continue;
      result[i] = r;
      placed.push(r);
      break;
    }
  });
  return result;
}

function markerHitsHead(point, people, photo, size = 28) {
  const r = {x: point.x - photo.left - size / 2, y: point.y - photo.top - size / 2, w: size, h: size};
  return people.some(p => intersects(r, {
    x: p.head.x * photo.width,
    y: p.head.y * photo.height,
    w: p.head.w * photo.width,
    h: p.head.h * photo.height,
  }, 2));
}

class WorkflowState {
  constructor(docId) {
    this.docId = docId;
    /* phase: "auto" — виявлені люди, загальна маска (зелена) на всіх,
       цифри з сірими кружками. "select" — обранна людина, можна
       редагувати маску / обирати профіль. "retouch" — ретуш можливий
       (обранна одна людина або на фото одна людина). */
    this.phase = "auto";
    this.general = null;          // загальна маска BiRefNet (зелена на всіх)
    this.generalConfirmed = false;
    this.variants = {};           // {M: {...}, X: {...}}
    this.model = "M";
    this.selected = 0;
    this.visible = true;          // тоггл зеленої маски
    this.nextId = 1;
    this.detectFailed = false;    // автоматичний пошук не спрацював → кнопка «Загальна маска»
  }
  variant() { return this.variants[this.model]; }
  people() { return this.variant() ? this.variant().people : []; }
  person() { return this.people()[this.selected] || null; }
  /* Ретуш можливий: обранна людина підтверджена і її профіль вибрано,
      ІЛЬ є єдина людина на фото (для неї загальна маска = маску людини). */
  canRetouch() {
    const people = this.people();
    if (!people.length) return false;
    if (people.length === 1) return !!this.person() && this.person().confirmed && this.hasProfile(this.person());
    const p = this.person();
    return !!p && p.confirmed && this.hasProfile(p);
  }
  hasProfile(p) { return !!p && ["woman", "man", "child"].includes(p.profile); }
  isSingle() { return this.people().length === 1; }
  displayMask() {
    if (!this.general) return null;
    // Після розділення людей (є variant з people) — показуємо маску вибраної людини,
    // а не загальну маску на всіх. Загальна маска видна лише до розділення.
    const people = this.people();
    if (people.length && this.person()) {
      return this.person();
    }
    // До розділення або якщо людей не знайдено — загальна маска (зелена на всіх).
    return this.general;
  }
  hasEdits(model) {
    const v = this.variants[model];
    if (!v) return false;
    return !!(v.countEdited || v.people.some(p => p.edited || p.manual || p.confirmed || p.profile !== "unknown" || p.marker));
  }
  setGeneral(result) {
    if (this.generalConfirmed) throw new Error("Для зміни підтвердженої загальної маски почніть новий сеанс.");
    this.general = result;
    this.detectFailed = false;
    this.phase = "auto";
  }
  /* Явна виправка підтвердженої маски (користувач натиснув «Виправити маску»):
     підтвердження не блокує, але маску можна змінити. */
  updateGeneral(result) {
    this.general = result;
    this.detectFailed = false;
    this.phase = "auto";
  }
  markDetectFailed() { this.detectFailed = true; }
  confirmGeneral() {
    if (!this.general || this.general.empty) throw new Error("Загальна маска порожня.");
    this.generalConfirmed = true;
  }
  addVariant(model, result) {
    if (!this.generalConfirmed) throw new Error("Спершу підтвердіть загальну маску.");
    if (this.variants[model]) throw new Error("Результат цієї моделі вже збережено; повторний запуск не замінює правки.");
    this.variants[model] = {
      people: result.people.map(p => ({
        ...p,
        rawMask: {mask: p.mask, overlay: p.overlay, width: p.width, height: p.height, empty: p.empty},
        id: this.nextId++,
        profile: "unknown",
        settings: null,
        confirmed: false,
      })),
      countConfirmed: false,
      countEdited: false,
    };
    /* Після додавання варіанта залишаємося в «auto»: зелена маска на всіх
       людини + цифри. Перейти в «select» — лише при кліку по цифрі. */
    this.phase = "auto";
  }
  choose(model) {
    if (!this.variants[model]) throw new Error("Результат ще не отримано.");
    this.model = model;
    this.selected = Math.max(0, Math.min(this.selected, this.people().length - 1));
    this.phase = this.people().length ? "select" : "auto";
  }
  select(i) {
    if (i < 0 || i >= this.people().length) return;
    this.selected = i;
    this.phase = "select";
  }
  addPerson(result) {
    if (!this.generalConfirmed) throw new Error("Спершу підтвердіть загальну маску.");
    if (result.empty) throw new Error("Маска нової людини порожня.");
    if (this.isSingle() && this.person() && this.person().rawMask) {
      Object.assign(this.person(), this.person().rawMask);
    }
    this.variant().countEdited = true;
    this.people().push({
      ...result,
      head: result.head || {x: 0.45, y: 0.2, w: 0.1, h: 0.1},
      id: this.nextId++,
      profile: "unknown",
      settings: null,
      confirmed: false,
      manual: true,
    });
    this.selected = this.people().length - 1;
    this.phase = "select";
  }
  removePerson() {
    if (!this.people().length) throw new Error("Список виявлень уже порожній.");
    this.variant().countEdited = true;
    this.people().splice(this.selected, 1);
    this.selected = Math.max(0, Math.min(this.selected, this.people().length - 1));
    this.phase = this.people().length ? "select" : "auto";
  }
  editPerson(result) {
    const person = this.person();
    if (!person) throw new Error("Виберіть людину.");
    const keepHead = person.head;
    Object.assign(person, result, {head: result.head || keepHead, confirmed: false, edited: true});
    this.phase = "select";
  }
  confirmPerson() {
    const person = this.person();
    if (!person || person.empty) throw new Error("Перевірте непорожню маску людини.");
    if (!["woman", "man", "child"].includes(person.profile)) throw new Error("Виберіть профіль людини вручну.");
    /* Етап В: для однієї людини маску взяти з перевіреної загальної маски
       (BiRefNet + правки ласо), якщо людину ще не витискано вручну. */
    if (this.isSingle() && !person.edited && this.general) {
      const g = this.general;
      Object.assign(person, {mask: g.mask, overlay: g.overlay, width: g.width, height: g.height, empty: g.empty});
    }
    person.confirmed = true;
    /* Після підтвердження: ретуш можливий, якщо є профіль (або єдина людина). */
    this.phase = this.canRetouch() ? "retouch" : "select";
  }
  setProfile(profile) {
    const person = this.person();
    if (!person) throw new Error("Виберіть людину.");
    person.profile = profile;
    person.confirmed = false;
    if (this.phase === "retouch") this.phase = "select";
    if (profile !== "unknown" && this.canRetouch()) this.phase = "retouch";
  }
  reset() {
    this.phase = "auto";
    this.general = null;
    this.generalConfirmed = false;
    this.variants = {};
    this.model = "M";
    this.selected = 0;
    this.visible = true;
    this.detectFailed = false;
  }
}

module.exports = { WorkflowState, personMarkerPositions, markerHitsHead };
