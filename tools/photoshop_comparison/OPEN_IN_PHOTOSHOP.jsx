#target photoshop
#include "comparison_core.js"
/* Existing PNG result -> NEW unsaved comparison document. No model execution.
   No source document, source image or existing PSD is written or flattened. */
(function () {
    var reportFile = File.openDialog("Вибери RESULT.txt з останньої УСПІШНОЇ папки results", "Text:*.txt", false);
    if (!reportFile) { return; }
    var originalDocuments = [], owned = [], comparison = null, success = false;
    var previousActive = app.documents.length ? app.activeDocument : null;
    var previousDialogs = app.displayDialogs, i;
    for (i = 0; i < app.documents.length; i++) { originalDocuments.push(app.documents[i].id); }
    function wasOpen(doc) {
        for (var n = 0; n < originalDocuments.length; n++) { if (originalDocuments[n] === doc.id) { return true; } }
        return false;
    }
    function read(file, encoding, count) {
        if (!file.exists || file.length > (encoding === "UTF-8" ? 262144 : 300000000)) { throw new Error("Немає файла або завеликий файл: " + file.name); }
        file.encoding = encoding;
        if (!file.open("r")) { throw new Error("Не вдалося прочитати: " + file.name); }
        try { return count ? file.read(count) : file.read(); }
        finally { file.close(); }
    }
    function px(value) { return typeof value === "number" ? value : value.as("px"); }
    function checkDoc(doc, expected, profile) {
        if (doc.mode !== DocumentMode.RGB || doc.bitsPerChannel !== BitsPerChannelType.EIGHT ||
            px(doc.width) !== expected.width || px(doc.height) !== expected.height || doc.layers.length !== 1) {
            throw new Error("Потрібен незмінений RGB8 PNG: " + expected.name);
        }
        if (!doc.colorProfileName || (profile && doc.colorProfileName !== profile)) { throw new Error("Профілі PNG не збігаються. Автоконвертація скриптом вимкнена."); }
    }
    function openInput(file, expected, profile) {
        var doc = app.open(file);
        if (wasOpen(doc)) {
            if (doc.saved !== true) { throw new Error("Закрий без змін або збережи вже відкритий " + expected.name + " перед повтором."); }
        } else { owned.push(doc); }
        checkDoc(doc, expected, profile);
        return doc;
    }
    function putCrop(source, name, group, plan) {
        app.activeDocument = source;
        var layer = source.layers[0].duplicate(comparison, ElementPlacement.PLACEATBEGINNING);
        app.activeDocument = comparison;
        if (layer.isBackgroundLayer) { layer.isBackgroundLayer = false; }
        if (group) { layer.move(group, ElementPlacement.INSIDE); }
        var b = layer.bounds;
        if (px(b[2]) - px(b[0]) !== plan.roiWidth || px(b[3]) - px(b[1]) !== plan.roiHeight) {
            throw new Error("Photoshop змінив розмір crop; масштабування не застосовується.");
        }
        layer.translate(new UnitValue(plan.left - px(b[0]), "px"), new UnitValue(plan.top - px(b[1]), "px"));
        b = layer.bounds;
        if (px(b[0]) !== plan.left || px(b[1]) !== plan.top) { throw new Error("Не вдалося точно розмістити ROI."); }
        layer.name = name; layer.opacity = 100; layer.blendMode = BlendMode.NORMAL;
        comparison.activeLayer = layer;
        return layer;
    }
    try {
        var plan = RetouchPhotoComparisonCore.plan(read(reportFile, "UTF-8")), files = [], spec, file;
        // Validate ALL headers before opening/creating any Photoshop document.
        for (i = 0; i < plan.files.length; i++) {
            spec = plan.files[i]; file = new File(reportFile.parent.fsName + "/" + spec.name);
            RetouchPhotoComparisonCore.checkDimensions(spec, RetouchPhotoComparisonCore.pngInfo(read(file, "BINARY", 33)));
            files.push(file);
        }
        app.displayDialogs = DialogModes.NO;
        var full = openInput(files[0], plan.files[0], null), profile = full.colorProfileName;
        var before = openInput(files[1], plan.files[1], profile);
        var after35 = openInput(files[2], plan.files[2], profile);
        var after70 = openInput(files[3], plan.files[3], profile);
        app.activeDocument = full;
        comparison = full.duplicate("Retouch - ДО / ПІСЛЯ - Photo Test " + plan.version, false);
        app.activeDocument = comparison;
        comparison.flatten(); // NEW copy only. FULL_70 and user's documents stay intact.
        if (comparison.activeLayer.isBackgroundLayer) { comparison.activeLayer.isBackgroundLayer = false; }
        // FULL_70 is original outside the ROI (validated test isolation check).
        // Restore BEFORE inside ROI, producing a complete original baseline.
        var restored = putCrop(before, "Відновлення оригіналу", null, plan);
        restored.merge();
        var base = comparison.activeLayer; base.name = "ДО - оригінал"; base.allLocked = true;
        var group = comparison.layerSets.add();
        group.name = "РЕТУШ - око групи: ДО / ПІСЛЯ"; group.opacity = 100; group.blendMode = BlendMode.NORMAL;
        var layer35 = putCrop(after35, "ПІСЛЯ 35% - готовий результат", group, plan);
        var layer70 = putCrop(after70, "ПІСЛЯ 70% - готовий результат", group, plan);
        group.visible = false; layer35.visible = false; layer70.visible = true;
        comparison.layerComps.add("01 - ДО", "Оригінал без ретуші", true, true, true);
        group.visible = true; layer35.visible = true; layer70.visible = false;
        comparison.layerComps.add("02 - ПІСЛЯ 35%", "Розрахований результат 35%, без повторного opacity", true, true, true);
        layer35.visible = false; layer70.visible = true;
        comparison.layerComps.add("03 - ПІСЛЯ 70%", "Розрахований результат 70%, без повторного opacity", true, true, true);
        comparison.activeLayer = group;
        success = true;
    } catch (error) {
        alert("Порівняння не створено.\n" + error.message + "\n\nВибирай RESULT.txt та PNG з ОДНІЄЇ успішної папки. Оригінал не перезаписано.");
    } finally {
        if (!success && comparison) { try { comparison.close(SaveOptions.DONOTSAVECHANGES); } catch (ignored) {} }
        for (i = owned.length - 1; i >= 0; i--) { try { owned[i].close(SaveOptions.DONOTSAVECHANGES); } catch (ignoredInput) {} }
        app.displayDialogs = previousDialogs;
        try {
            if (success) { app.activeDocument = comparison; app.refresh(); }
            else if (previousActive) { app.activeDocument = previousActive; }
        } catch (ignoredActive) {}
    }
    if (success) {
        alert("Готово: новий документ ДО / ПІСЛЯ.\n\nОко групи РЕТУШ: вимкнено = ДО, увімкнено = ПІСЛЯ.\n35% / 70%: Вікно > Композиції шарів (Window > Layer Comps), вибери 02 або 03 і застосуй.\n\nЦе вже порахований результат, не новий AI-запуск. За потреби збережи новий документ як PSD. Вхідні файли не змінено.");
    }
}());
