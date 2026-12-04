/* 2.0.24 — незалежний від DOM стан. Контекстно-залежний сценарій:
   auto → виявлені люди з загальною масок (зеленою) + цифри → select
   (обрана людина) → retouch (стан підтвердження; саму ретуш не підключено).
   Маски SAM31 і правки зберігаються окремо. Жодна «глуха» кнопка: кнопки з'являються за станом. */

function intersects(a, b, pad = 0) {
  return a.x < b.x + b.w + pad && a.x + a.w + pad > b.x &&
         a.y < b.y + b.h + pad && a.y + a.h + pad > b.y;
}

/* Перевіряємо весь прямокутник кола з відступом, а не лише його центр.
   Клітини зайнятості консервативні: вони включають усі пікселі маски. */
function markerTouchesMasks(rect, masks, photo, gap = 6) {
  const r = {x:rect.x-gap, y:rect.y-gap, w:rect.w+2*gap, h:rect.h+2*gap};
  return masks.some(mask => {
    if (!mask || mask.empty) return false;
    const grid = mask.maskCoverage;
    if (!grid || !grid.cols || !grid.rows || !grid.width || !grid.height || !grid.cells) {
      // Для старої відповіді без сітки безпечніше не ставити цифру всередині фото.
      return !!mask.mask && intersects(r, {x:0, y:0, w:photo.width, h:photo.height});
    }
    const x0 = Math.max(0, Math.floor(r.x / photo.width * grid.cols) - 1);
    const x1 = Math.min(grid.cols - 1, Math.ceil((r.x+r.w) / photo.width * grid.cols) + 1);
    const y0 = Math.max(0, Math.floor(r.y / photo.height * grid.rows) - 1);
    const y1 = Math.min(grid.rows - 1, Math.ceil((r.y+r.h) / photo.height * grid.rows) + 1);
    for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) {
      if (grid.cells[y][x] !== "1") continue;
      const left = Math.floor(x*grid.width/grid.cols) / grid.width * photo.width;
      const right = Math.floor((x+1)*grid.width/grid.cols) / grid.width * photo.width;
      const top = Math.floor(y*grid.height/grid.rows) / grid.height * photo.height;
      const bottom = Math.floor((y+1)*grid.height/grid.rows) / grid.height * photo.height;
      if (intersects(r, {x:left, y:top, w:right-left, h:bottom-top})) return true;
    }
    return false;
  });
}

/* Шукаємо найближче вільне місце над головою; дозволяємо відсунути коло
   далі вбік або вгору, коли дитина сидить перед іншою людиною. */
function personMarkerPositions(people, photo, viewport, size = 28, exclusions = []) {
  const gap = 6, step = size + gap, placed = [], result = new Array(people.length).fill(null);
  const bounds = {x:-photo.left, y:-photo.top, w:viewport.w, h:viewport.h};
  const masks = people.concat(exclusions);
  const boxes = people.map(p => ({x:p.head.x*photo.width, y:p.head.y*photo.height,
    w:p.head.w*photo.width, h:p.head.h*photo.height}));
  const free = r => r.x >= bounds.x && r.y >= bounds.y &&
    r.x+size <= bounds.x+bounds.w && r.y+size <= bounds.y+bounds.h &&
    !boxes.some(b => intersects(r,b,2)) && !placed.some(b => intersects(r,b,gap)) &&
    !markerTouchesMasks(r,masks,photo,gap);
  boxes.forEach((box, i) => {
    const cx = box.x+box.w/2-size/2, y = box.y-size-gap;
    if (people[i].marker) {
      const m = people[i].marker;
      const r = {x:m.x*photo.width-size/2, y:m.y*photo.height-size/2, w:size, h:size};
      if (r.y+size+gap <= box.y && free(r)) { result[i]=r; placed.push(r); return; }
    }
    const candidates = [];
    for (let row = 0; y-row*step >= bounds.y; row++) {
      for (let col = 0; col <= Math.ceil(bounds.w/step); col++) {
        for (const sign of col ? [-1,1] : [1]) {
          const dx = col*step*sign, dy = row*step;
          candidates.push({x:cx+dx, y:y-dy, w:size, h:size, distance:dx*dx+dy*dy});
        }
      }
      // Край вікна теж кандидат: вузька вільна смуга може не збігтися із сіткою пошуку.
      for (const x of [bounds.x, bounds.x+bounds.w-size]) candidates.push({x,y:y-row*step,
        w:size,h:size,distance:(x-cx)**2+(row*step)**2});
    }
    candidates.sort((a,b) => a.distance-b.distance);
    const chosen = candidates.find(free);
    if (chosen) { result[i]=chosen; placed.push(chosen); }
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
       цифри у прозорих колах. "select" — обранна людина, можна
       редагувати маску / обирати профіль. "retouch" — ретуш можливий
       (обранна одна людина або на фото одна людина). */
    this.phase = "auto";
    this.general = null;          // загальна маска BiRefNet (зелена на всіх)
    this.generalConfirmed = false;
    this.variants = {};           // {SAM31: {...}}; legacy keys still readable by state tests
    this.model = "SAM31";
    this.selected = 0;
    this.reviewVisible = false;
    this.diagnosticKey = "";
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
    if (Object.keys(this.variants).length) throw new Error("Загальна маска вже має похідні маски людей. Скиньте сеанс перед її заміною.");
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
    if (!Object.keys(this.variants).length) this.model = model;
    this.variants[model] = {
      review: result.review || null,
      diagnostics: result.diagnostics || null,
      people: result.people.map(p => ({
        ...p,
        rawMask: {mask: p.mask, overlay: p.overlay, width: p.width, height: p.height, empty: p.empty, maskCoverage:p.maskCoverage},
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
    this.reviewVisible = false;
    this.diagnosticKey = "";
    if (!this.variants[model]) throw new Error("Результат ще не отримано.");
    this.model = model;
    this.selected = Math.max(0, Math.min(this.selected, this.people().length - 1));
    this.phase = this.people().length ? "select" : "auto";
  }
  select(i) {
    this.reviewVisible = false;
    this.diagnosticKey = "";
    if (i < 0 || i >= this.people().length) return;
    this.selected = i;
    this.phase = "select";
  }
  addPerson(result) {
    this.reviewVisible = false;
    this.diagnosticKey = "";
    if (!this.generalConfirmed) throw new Error("Спершу підтвердіть загальну маску.");
    if (result.empty) throw new Error("Маска нової людини порожня.");
    if (this.model !== "SAM31" && this.isSingle() && this.person() && !this.person().edited && this.person().rawMask) {
      Object.assign(this.person(), this.person().rawMask);
    }
    this.variant().diagnostics = null;
    this.variant().review = null; // Changed membership: do not show stale coverage counts.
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
    this.reviewVisible = false;
    this.diagnosticKey = "";
    if (!this.people().length) throw new Error("Список виявлень уже порожній.");
    this.variant().diagnostics = null;
    this.variant().review = null; // Changed membership: do not show stale coverage counts.
    this.variant().countEdited = true;
    this.people().splice(this.selected, 1);
    this.selected = Math.max(0, Math.min(this.selected, this.people().length - 1));
    this.phase = this.people().length ? "select" : "auto";
  }
  editPerson(result) {
    this.reviewVisible = false;
    this.diagnosticKey = "";
    const person = this.person();
    if (!person) throw new Error("Виберіть людину.");
    const keepHead = person.head;
    this.variant().diagnostics = null;
    this.variant().review = result.review || null;
    Object.assign(person, result, {head: result.head || keepHead, confirmed: false, edited: true});
    this.phase = "select";
  }
  confirmPerson() {
    const person = this.person();
    if (!person || person.empty) throw new Error("Перевірте непорожню маску людини.");
    if (!["woman", "man", "child"].includes(person.profile)) throw new Error("Виберіть профіль людини вручну.");
    /* Legacy ONNX compatibility only. SAM31: one detection may omit someone,
       so confirmation MUST NOT replace that mask with the whole general mask. */
    if (this.model !== "SAM31" && this.isSingle() && !person.edited && !person.manual && this.general) {
      const g = this.general;
      Object.assign(person, {mask: g.mask, overlay: g.overlay, width: g.width, height: g.height, empty: g.empty, maskCoverage:g.maskCoverage});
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
    this.model = "SAM31";
    this.selected = 0;
    this.reviewVisible = false;
    this.diagnosticKey = "";
    this.visible = true;
    this.detectFailed = false;
  }
}

module.exports = { WorkflowState, personMarkerPositions, markerHitsHead, markerTouchesMasks };
