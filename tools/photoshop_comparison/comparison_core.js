/* ES3-compatible data validation for Photoshop ExtendScript. No eval or I/O. */
var RetouchPhotoComparisonCore = (function () {
    var has = Object.prototype.hasOwnProperty;
    function fail(message) { throw new Error(message); }
    function array(value) { return Object.prototype.toString.call(value) === "[object Array]"; }
    function integer(value) { return typeof value === "number" && isFinite(value) && Math.floor(value) === value; }
    function equal(a, b) {
        if (!array(a) || !array(b) || a.length !== b.length) { return false; }
        for (var i = 0; i < a.length; i++) { if (a[i] !== b[i]) { return false; } }
        return true;
    }
    function parseJSON(text) {
        if (typeof text !== "string" || text.length > 262144) { fail("RESULT.txt: invalid size"); }
        if (text.charCodeAt(0) === 65279) { text = text.substring(1); }
        var i = 0, tokens = 0;
        function white() { while (/[\x20\x09\x0a\x0d]/.test(text.charAt(i)) && i < text.length) { i++; } }
        function string() {
            var out = "", c, e, hex, escapes = {'"':'"', '\\':'\\', '/':'/', b:'\b', f:'\f', n:'\n', r:'\r', t:'\t'};
            if (text.charAt(i++) !== '"') { fail("RESULT.txt: expected string"); }
            while (i < text.length) {
                c = text.charAt(i++);
                if (c === '"') { return out; }
                if (c.charCodeAt(0) < 32) { fail("RESULT.txt: control character"); }
                if (c === "\\") {
                    e = text.charAt(i++);
                    if (e === "u") {
                        hex = text.substr(i, 4);
                        if (!/^[0-9a-fA-F]{4}$/.test(hex)) { fail("RESULT.txt: invalid Unicode escape"); }
                        out += String.fromCharCode(parseInt(hex, 16)); i += 4;
                    } else if (has.call(escapes, e)) { out += escapes[e]; }
                    else { fail("RESULT.txt: invalid escape"); }
                } else { out += c; }
            }
            fail("RESULT.txt: unterminated string");
        }
        function value(depth) {
            if (depth > 64 || ++tokens > 100000) { fail("RESULT.txt: nesting/token limit"); }
            white(); var c = text.charAt(i), out, key, match;
            if (c === '"') { return string(); }
            if (c === "{" || c === "[") {
                var object = c === "{", end = object ? "}" : "]";
                out = object ? {} : []; i++; white();
                if (text.charAt(i) === end) { i++; return out; }
                while (true) {
                    white();
                    if (object) {
                        key = string();
                        if (key === "__proto__" || key === "prototype" || key === "constructor" || has.call(out, key)) {
                            fail("RESULT.txt: unsafe or duplicate key");
                        }
                        white(); if (text.charAt(i++) !== ":") { fail("RESULT.txt: expected colon"); }
                        out[key] = value(depth + 1);
                    } else { out.push(value(depth + 1)); }
                    white(); c = text.charAt(i++);
                    if (c === end) { return out; }
                    if (c !== ",") { fail("RESULT.txt: expected separator"); }
                }
            }
            if (text.substr(i, 4) === "true") { i += 4; return true; }
            if (text.substr(i, 5) === "false") { i += 5; return false; }
            if (text.substr(i, 4) === "null") { i += 4; return null; }
            match = /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/.exec(text.substring(i));
            if (!match) { fail("RESULT.txt: invalid value"); }
            i += match[0].length; out = Number(match[0]);
            if (!isFinite(out)) { fail("RESULT.txt: non-finite number"); }
            return out;
        }
        var result = value(0); white();
        if (i !== text.length) { fail("RESULT.txt: trailing data"); }
        return result;
    }
    function plan(text) {
        var r = parseJSON(text), pre = null, finalStage = null, i, s;
        if (!r || r.tool !== "Retouch Photo Test" || r.status !== "success" ||
            r.selection_confirmed !== true || r.all_child_exits_confirmed !== true || r.photos_used !== true) {
            fail("Потрібен успішний RESULT.txt. Відхилений тест не має готової ретуші.");
        }
        if (typeof r.version !== "string" || !/^\d+\.\d+\.\d+$/.test(r.version)) { fail("Invalid test version"); }
        if (!array(r.stages) || r.stages.length < 2 || r.stages.length > 16) { fail("Invalid stages"); }
        for (i = 0; i < r.stages.length; i++) {
            s = r.stages[i];
            if (!s || s.status !== "success" || s.child_exit_confirmed !== true) { fail("Incomplete test stage"); }
            if (s.stage === "preflight") { if (pre) { fail("Duplicate preflight"); } pre = s; }
        }
        finalStage = r.stages[r.stages.length - 1];
        if (!pre || finalStage.stage !== "soften" || !finalStage.checks) { fail("Потрібен Photo Test із завершеним CPU softening."); }
        var checks = ["zero_strength_bitwise", "outside_effect_bitwise_35", "outside_effect_bitwise_70", "outside_mother_roi_bitwise", "below_roi_bitwise"];
        for (i = 0; i < checks.length; i++) { if (finalStage.checks[checks[i]] !== true) { fail("Failed isolation check: " + checks[i]); } }
        var size = pre.photo_size, roi = r.roi;
        if (!array(size) || size.length !== 2 || !integer(size[0]) || !integer(size[1]) ||
            size[0] < 1 || size[1] < 1 || size[0] * size[1] > 40000000) { fail("Invalid photo dimensions"); }
        if (!array(roi) || roi.length !== 4 || !equal(roi, pre.approved_roi) || !equal(roi, finalStage.roi)) { fail("ROI mismatch"); }
        for (i = 0; i < 4; i++) { if (!integer(roi[i])) { fail("Non-integer ROI"); } }
        if (roi[0] < 0 || roi[1] < 0 || roi[2] > size[0] || roi[3] > size[1] ||
            roi[2] <= roi[0] || roi[3] <= roi[1] || (roi[2] - roi[0]) * (roi[3] - roi[1]) > 4000000) { fail("Invalid ROI bounds"); }
        var w = roi[2] - roi[0], h = roi[3] - roi[1];
        return {version:r.version, width:size[0], height:size[1], left:roi[0], top:roi[1], roiWidth:w, roiHeight:h,
            files:[{name:"FULL_70.png", width:size[0], height:size[1]},
                   {name:"BEFORE.png", width:w, height:h},
                   {name:"MOTHER_35.png", width:w, height:h},
                   {name:"MOTHER_70.png", width:w, height:h}]};
    }
    function pngInfo(bytes) {
        if (typeof bytes !== "string" || bytes.length < 33) { fail("Truncated PNG header"); }
        function octet(n) { return bytes.charCodeAt(n) & 255; }
        var signature = [137,80,78,71,13,10,26,10], i;
        for (i = 0; i < 8; i++) { if (octet(i) !== signature[i]) { fail("Not a PNG file"); } }
        function uint(n) { return ((octet(n) * 256 + octet(n+1)) * 256 + octet(n+2)) * 256 + octet(n+3); }
        if (uint(8) !== 13 || bytes.substr(12,4) !== "IHDR") { fail("Invalid PNG IHDR"); }
        if (octet(24) !== 8 || octet(25) !== 2 || octet(26) !== 0 || octet(27) !== 0 || octet(28) !== 0) {
            fail("Потрібні оригінальні RGB8 PNG із тесту, не JPEG/gray/16-bit export.");
        }
        return {width:uint(16), height:uint(20)};
    }
    function checkDimensions(expected, actual) {
        if (actual.width !== expected.width || actual.height !== expected.height) { fail("Розмір PNG не збігається: " + expected.name); }
    }
    return {parseJSON:parseJSON, plan:plan, pngInfo:pngInfo, checkDimensions:checkDimensions};
}());
if (typeof module !== "undefined" && module.exports) { module.exports = RetouchPhotoComparisonCore; }
