/* Retouch Studio 2.0.18 — local numeric timing journal, no image/path payloads. */
function clock() {
  return typeof performance !== "undefined" && typeof performance.now === "function" ? performance.now() : Date.now();
}
let serial = 0;
const FIELDS = new Set(["width", "height", "bytes", "count", "input_side", "cpu", "cache_hit", "failed", "observed", "chars"]);
function createTrace(log, op) {
  const id = "t" + Date.now().toString(36) + "_" + (++serial), began = clock();
  const totals = {};
  function record(stage, ms, fields) {
    if (typeof stage !== "string" || !/^[a-zA-Z0-9_.]{1,80}$/.test(stage) || !Number.isFinite(ms) || ms < 0) return;
    const row = {v:"2.0.18", trace:id, op, stage, ms:Math.round(ms*1000)/1000,
      elapsed_ms:Math.round((clock()-began)*1000)/1000};
    Object.keys(fields || {}).forEach(key => {
      const value = fields[key];
      if (FIELDS.has(key) && (typeof value === "boolean" || (typeof value === "number" && Number.isFinite(value)))) row[key] = value;
    });
    try { log("[RS_PERF] " + JSON.stringify(row)); } catch (_) { /* telemetry never breaks workflow */ }
  }
  record("begin", 0);
  return {id, record,
    async measure(stage, fn, fields) {
      const start = clock(); let failed = true;
      try { const result = await fn(); failed = false; return result; }
      finally { record(stage, Math.max(0, clock()-start), {...fields, failed}); }
    },
    http(route, stage, ms, chars) {
      const key = route + "." + stage;
      if (!totals[key]) totals[key] = {ms:0, count:0, chars:0};
      totals[key].ms += Math.max(0, ms); totals[key].count++; totals[key].chars += chars || 0;
    },
    finish(failed) {
      Object.keys(totals).forEach(key => record("http." + key, totals[key].ms, totals[key]));
      record("operation_total", Math.max(0, clock()-began), {failed:!!failed});
    }
  };
}
module.exports = {clock, createTrace};
