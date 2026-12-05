"use strict";
/* Experimental cache/ticket boundary, not connected to the released UI yet.
   No SAM/skin masks are modified, no inferred gender/age, no model references.
   Strength is separate from the model cache; person IDs, never list indices. */
const BASIS_KEYS = ["documentId", "sourceRevision", "personId", "personMask", "skinMask",
  "protectionRevision", "neighboursRevision", "roiRevision", "modelRevision", "colorProfile"];
function basis(input) {
  if (!input || !Number.isInteger(input.personId) || input.personId < 1) throw new Error("Некоректний ID людини");
  const out = {};
  for (const key of BASIS_KEYS) {
    if (input[key] === undefined || input[key] === null || input[key] === "") throw new Error("Неповна прив'язка: " + key);
    if (!["string", "number"].includes(typeof input[key]) ||
        (typeof input[key] === "number" && !Number.isFinite(input[key]))) throw new Error("Некоректна прив'язка: " + key);
    out[key] = input[key];
  }
  return Object.freeze(out);
}
function same(a, b) { return !!a && !!b && BASIS_KEYS.every(key => a[key] === b[key]); }
function amount(value) {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0 || value > 1) throw new Error("Сила має бути 0..1");
  return value;
}
function createRetouchState() {
  let generation = 0, serial = 0;
  const people = new Map(), tickets = new Map();
  const key = b => JSON.stringify([b.documentId, b.personId]);
  function rejectResult(result) {
    // A rejected asynchronous result owns buffers, not Photoshop layers. Release
    // those buffers, but do not dispose a result that is still in the cache.
    if (result && typeof result.dispose === "function" && ![...people.values()].some(p => p.result === result)) result.dispose();
  }
  function entry(b) {
    const id = key(b);
    if (!people.has(id)) people.set(id, {strength:0.35, basis:null, result:null});
    return people.get(id);
  }
  return {
    begin(input) {
      const b = basis(input), id = key(b);
      const ticket = Object.freeze({basis:b, generation, serial:++serial});
      tickets.set(id, ticket); // Supersedes older work for this person, not neighbours.
      return ticket;
    },
    accept(ticket, current, result) {
      const b = basis(current), id = key(b);
      if (!ticket || ticket.generation !== generation || tickets.get(id) !== ticket || !same(ticket.basis, b)) {
        rejectResult(result);
        throw new Error("Застарілу ретуш не застосовано");
      }
      if (!result || result.kind !== "native_face_result" || typeof result.dispose !== "function") {
        rejectResult(result);
        throw new Error("Некоректний результат ретуші");
      }
      const p = entry(b);
      if (p.result && p.result !== result) p.result.dispose();
      p.basis = b; p.result = result;
      tickets.delete(id);
      return result;
    },
    cached(input) {
      const b = basis(input), p = people.get(key(b));
      return p && same(p.basis, b) ? p.result : null;
    },
    setStrength(input, value) { const b = basis(input); entry(b).strength = amount(value); },
    strength(input) { return entry(basis(input)).strength; },
    cancel(input) { tickets.delete(key(basis(input))); },
    removePerson(documentId, personId) {
      const id = JSON.stringify([documentId, personId]), p = people.get(id);
      if (p && p.result) p.result.dispose();
      people.delete(id); tickets.delete(id);
    },
    closeDocument(documentId) {
      for (const id of [...new Set([...people.keys(), ...tickets.keys()])]) {
        const [doc, person] = JSON.parse(id);
        if (doc === documentId) this.removePerson(doc, person);
      }
    },
    reset() {
      generation++;
      tickets.clear();
      for (const p of people.values()) if (p.result) p.result.dispose();
      people.clear();
    }
  };
}
module.exports = {createRetouchState, basis, same};
