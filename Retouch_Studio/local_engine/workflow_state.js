/* 2.0.2 — незалежний від DOM стан. Маски M/X і ручні правки зберігаються окремо. */

function intersects(a, b, pad = 0) {
  return a.x < b.x + b.w + pad && a.x + a.w + pad > b.x &&
         a.y < b.y + b.h + pad && a.y + a.h + pad > b.y;
}

function personMarkerPositions(people, photo, viewport, size = 26) {
  const gap = 6, placed = [], result = new Array(people.length).fill(null);
  const bounds = {x: -photo.left, y: -photo.top, w: viewport.w, h: viewport.h};
  const boxes = people.map(p => ({
    x: p.head.x * photo.width,
    y: p.head.y * photo.height,
    w: p.head.w * photo.width,
    h: p.head.h * photo.height,
  }));
  // Спершу враховуємо цифри, переставлені користувачем вручну.
  people.forEach((p, i) => {
    if (!p.marker) return;
    const r = {x: p.marker.x * photo.width - size / 2, y: p.marker.y * photo.height - size / 2, w: size, h: size};
    if (r.x >= bounds.x && r.y >= bounds.y && r.x + size <= bounds.x + bounds.w && r.y + size <= bounds.y + bounds.h &&
        !boxes.some(b => intersects(r, b, 2))) {
      result[i] = r;
      placed.push(r);
    }
  });
  boxes.forEach((box, i) => {
    if (result[i]) return;
    const cx = box.x + box.w / 2 - size / 2;
    const sideY = box.y + Math.min(box.h * 0.3, 22);
    const candidates = [
      {x: cx, y: box.y - size - gap},
      {x: box.x - size - gap, y: sideY},
      {x: box.x + box.w + gap, y: sideY},
      {x: box.x - size - gap, y: box.y - size - gap},
      {x: box.x + box.w + gap, y: box.y - size - gap},
    ];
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

function markerHitsHead(point, people, photo, size = 26) {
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
    this.phase = "initial";
    this.general = null;
    this.generalConfirmed = false;
    this.variants = {};
    this.model = "M";
    this.selected = 0;
    this.visible = true;
    this.nextId = 1;
  }
  variant() { return this.variants[this.model]; }
  people() { return this.variant() ? this.variant().people : []; }
  person() { return this.people()[this.selected] || null; }
  isSingleUnedited() {
    const p = this.person();
    return this.people().length === 1 && !!p && !p.manual && !p.edited;
  }
  displayMask() {
    if (!this.general) return null;
    if (this.phase === "general" || !this.person()) return this.general;
    if (this.isSingleUnedited()) return this.general;
    return this.person();
  }
  hasEdits(model) {
    const v = this.variants[model];
    if (!v) return false;
    return !!(v.countEdited || v.people.some(p => p.edited || p.manual || p.confirmed || p.profile !== "unknown" || p.marker));
  }
  setGeneral(result) {
    if (this.generalConfirmed) throw new Error("Для зміни підтвердженої загальної маски почніть новий сеанс.");
    this.general = result;
    this.phase = "general";
  }
  confirmGeneral() {
    if (!this.general || this.general.empty) throw new Error("Загальна маска порожня.");
    this.generalConfirmed = true;
    this.phase = "count";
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
  }
  choose(model) {
    if (!this.variants[model]) throw new Error("Результат ще не отримано.");
    this.model = model;
    this.selected = Math.max(0, Math.min(this.selected, this.people().length - 1));
    this.phase = this.variant().countConfirmed ? (this.person() && this.person().confirmed ? "skin-pending" : "person") : "count";
  }
  addPerson(result) {
    if (this.phase !== "count") throw new Error("Додавання доступне на етапі перевірки кількості.");
    if (result.empty) throw new Error("Маска нової людини порожня.");
    if (this.isSingleUnedited() && this.person().rawMask) {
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
  }
  removePerson() {
    if (this.phase !== "count") throw new Error("Видалення доступне на етапі перевірки кількості.");
    if (!this.people().length) throw new Error("Список виявлень уже порожній.");
    this.variant().countEdited = true;
    this.people().splice(this.selected, 1);
    this.selected = Math.max(0, Math.min(this.selected, this.people().length - 1));
  }
  confirmCount() {
    if (!this.people().length) throw new Error("Не залишилося людей. Додайте пропущену людину вручну.");
    const variant = this.variant();
    if (this.isSingleUnedited()) {
      // Етап В: для однієї людини окреме розділення не потрібне — беремо перевірену загальну маску.
      const g = this.general;
      Object.assign(this.person(), {mask: g.mask, overlay: g.overlay, width: g.width, height: g.height, empty: g.empty, confirmed: false});
    }
    variant.countConfirmed = true;
    this.phase = this.person().confirmed ? "skin-pending" : "person";
  }
  editPerson(result) {
    const person = this.person();
    if (!person) throw new Error("Виберіть людину.");
    const keepHead = person.head;
    Object.assign(person, result, {head: result.head || keepHead, confirmed: false, edited: true});
    this.phase = "person";
  }
  confirmPerson() {
    const person = this.person();
    if (!person || person.empty) throw new Error("Перевірте непорожню маску людини.");
    if (!["woman", "man", "child"].includes(person.profile)) throw new Error("Виберіть профіль людини вручну.");
    person.confirmed = true;
    this.phase = "skin-pending";
  }
}

module.exports = { WorkflowState, personMarkerPositions, markerHitsHead };
