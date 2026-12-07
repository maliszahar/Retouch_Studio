"use strict";
/* Native-depth UXP boundary for the experimental retouch stage.
   Dependency-injected for contract tests. No UI hooks; never reads JPEG, never
   writes existing layers. Source snapshot must precede any effect layer.
   Float/HDR and transparent sources fail explicitly rather than flatten silently. */
function createRetouchImaging({imaging, modal, currentDocument, createLayer, revision, isRGBDocument, normalBlendMode}) {
  const snapshots = new WeakSet();
  const MAX_PIXELS = 40000000, TILE = 512;
  function docCheck(expected) {
    const doc = currentDocument();
    if (!doc || typeof isRGBDocument !== "function" || !isRGBDocument(doc) || doc.id !== expected.id || Number(doc.width) !== expected.width || Number(doc.height) !== expected.height) {
      throw new Error("Документ/розмір змінився; ретуш скасовано");
    }
    return doc;
  }
  function geometry(doc) {
    const out = {id:doc.id, width:Number(doc.width), height:Number(doc.height)};
    if (![out.width, out.height].every(v => Number.isInteger(v) && v > 0) || out.width*out.height > MAX_PIXELS) {
      throw new Error("Потрібен документ до 40 Мп");
    }
    return out;
  }
  function bounds(b, source) {
    if (!b || ![b.left,b.top,b.right,b.bottom].every(Number.isInteger) || b.left < 0 || b.top < 0 ||
        b.right <= b.left || b.bottom <= b.top || b.right > source.width || b.bottom > source.height) {
      throw new Error("Некоректна native геометрія ROI");
    }
    return {left:b.left,top:b.top,right:b.right,bottom:b.bottom};
  }
  function checkImage(image, data, w, h, depth) {
    if (image.width !== w || image.height !== h || ![3,4].includes(image.components) ||
        ![8,16].includes(image.componentSize) || (depth && image.componentSize !== depth) ||
        !(data instanceof (image.componentSize === 16 ? Uint16Array : Uint8Array)) || data.length !== w*h*image.components) {
      throw new Error("Photoshop повернув іншу геометрію/глибину; RGB 8/16 only");
    }
  }
  return {
    async capture() {
      const doc = currentDocument();
      if (!doc) throw new Error("Відкрийте фото");
      if (typeof isRGBDocument !== "function" || !isRGBDocument(doc)) throw new Error("Цей етап підтримує лише RGB документ; CMYK/Lab не конвертуються автоматично");
      const spec = geometry(doc), sourceRevision = revision(doc);
      if (sourceRevision === undefined || sourceRevision === null || sourceRevision === "") throw new Error("Немає ревізії оригіналу");
      let pixels = null, depth = null, profile = null;
      await modal(async () => {
        for (let y=0; y<spec.height; y+=TILE) for (let x=0; x<spec.width; x+=TILE) {
          const active = docCheck(spec);
          if (revision(active) !== sourceRevision) throw new Error("Оригінал змінився під час читання");
          const w = Math.min(TILE,spec.width-x), h = Math.min(TILE,spec.height-y);
          const b = {left:x,top:y,right:x+w,bottom:y+h};
          let image;
          try {
            const result = await imaging.getPixels({documentID:spec.id, sourceBounds:b,
              colorSpace:"RGB", componentSize:-1, applyAlpha:false});
            image = result.imageData;
            const data = await image.getData({chunky:true, fullRange:true});
            checkImage(image,data,w,h,depth);
            if (!result.sourceBounds || ["left","top","right","bottom"].some(k => result.sourceBounds[k] !== b[k])) {
              throw new Error("Зміщені/обрізані пікселі оригіналу");
            }
            if (!pixels) {
              depth = image.componentSize; profile = image.colorProfile;
              if (!profile) throw new Error("Немає колірного профілю RGB");
              pixels = new (depth === 16 ? Uint16Array : Uint8Array)(spec.width*spec.height*3);
            } else if (image.colorProfile !== profile) throw new Error("Колірний профіль змінився");
            const maximum = depth === 16 ? 65535 : 255;
            for (let row=0; row<h; row++) for (let col=0; col<w; col++) {
              const src = (row*w+col)*image.components, dest = ((y+row)*spec.width+x+col)*3;
              if (image.components === 4 && data[src+3] !== maximum) throw new Error("Прозорий оригінал поки не підтримано; його не буде зведено автоматично");
              pixels[dest]=data[src]; pixels[dest+1]=data[src+1]; pixels[dest+2]=data[src+2];
            }
          } finally { if (image) image.dispose(); }
        }
        if (revision(docCheck(spec)) !== sourceRevision) throw new Error("Оригінал змінився під час читання");
      }, "Retouch Studio · native оригінал");
      // Pixel storage is private. Every consumer gets a copy, never the cache.
      let alive = true;
      const snapshot = Object.freeze({...spec, componentSize:depth, colorProfile:profile, sourceRevision,
        readROI(box) {
          if (!alive) throw new Error("Оригінал уже звільнено");
          const b = bounds(box,spec), w = b.right-b.left, h = b.bottom-b.top;
          const out = new pixels.constructor(w*h*3);
          for (let row=0; row<h; row++) {
            const start = ((b.top+row)*spec.width+b.left)*3;
            out.set(pixels.subarray(start,start+w*3),row*w*3);
          }
          return out;
        },
        dispose() { pixels = null; alive = false; snapshots.delete(snapshot); }
      });
      snapshots.add(snapshot);
      return snapshot;
    },
    async writeNewLayer({source, roi, renderedRGB, effectAlpha, personId, amount, validateCurrent, onWritten}) {
      if (normalBlendMode === undefined || normalBlendMode === null) throw new Error("Потрібна Photoshop constants.BlendMode.NORMAL");
      if (!source || !snapshots.has(source)) throw new Error("Немає живого native оригіналу цього сеансу");
      const b = bounds(roi,source), w=b.right-b.left, h=b.bottom-b.top;
      if (typeof amount !== "number" || !Number.isFinite(amount) || amount < 0 || amount > 1 ||
          !Number.isInteger(personId) || personId < 1 || typeof validateCurrent !== "function") throw new Error("Некоректний результат/сила");
      const Type = source.componentSize === 16 ? Uint16Array : Uint8Array;
      if (![8,16].includes(source.componentSize) || !(renderedRGB instanceof Type) || renderedRGB.length !== w*h*3 ||
          !(effectAlpha instanceof Uint8Array) || effectAlpha.length !== w*h) throw new Error("Некоректні native RGB/alpha");
      validateCurrent(); docCheck(source);
      // Zero must not create a layer/history step. No hidden strength=1 default.
      if (amount === 0 || !effectAlpha.some(v=>v>0)) return null;
      // Own copies: callers cannot change pixels while an awaited write runs.
      const rgb = renderedRGB.slice(), alpha = effectAlpha.slice();
      return modal(async () => {
        validateCurrent();
        const doc = docCheck(source);
        if (revision(doc) !== source.sourceRevision) throw new Error("Документ змінився після зняття native оригіналу");
        const before = new Set();
        const visit = layers => { for (const layer of Array.from(layers || [])) { before.add(layer.id); if (layer.layers) visit(layer.layers); } };
        visit(doc.layers);
        const layer = await createLayer(doc, `Людина ${personId} · AI обличчя · тест ${Math.round(amount*100)}%`);
        // createLayer must be the app's verified-new-layer helper. Independently
        // reject an existing layer, and NEVER delete it on that error path.
        const after = new Set();
        const collect = layers => { for (const item of Array.from(layers || [])) { after.add(item.id); if (item.layers) collect(item.layers); } };
        collect(doc.layers);
        if (!layer || !Number.isInteger(layer.id) || before.has(layer.id) || !after.has(layer.id)) throw new Error("Не підтверджено новий шар; запис заборонено");
        try {
          // A group can change compositing through opacity/blending/styles. Do
          // not silently place this first-stage result inside an arbitrary group.
          if (!Array.from(doc.layers).some(item=>item.id===layer.id)) throw new Error("Новий шар опинився у групі; потрібен перевірений top-level writer");
          layer.visible=false; layer.opacity=100; layer.blendMode=normalBlendMode;
          for (let y=0; y<h; y+=TILE) for (let x=0; x<w; x+=TILE) {
            validateCurrent(); docCheck(source);
            const tw=Math.min(TILE,w-x), th=Math.min(TILE,h-y), rgba=new Type(tw*th*4);
            let any = false;
            for (let row=0; row<th; row++) for (let col=0; col<tw; col++) {
              const src=(y+row)*w+x+col, dst=(row*tw+col)*4;
              if (!alpha[src]) continue;
              any = true;
              rgba[dst]=rgb[src*3]; rgba[dst+1]=rgb[src*3+1]; rgba[dst+2]=rgb[src*3+2];
              // renderedRGB ALREADY includes soft alpha & strength from native I.
              // Binary support here avoids applying feather/strength twice.
              rgba[dst+3]=source.componentSize===16 ? 65535 : 255;
            }
            if (!any) continue;
            let image;
            try {
              image = await imaging.createImageDataFromBuffer(rgba,{width:tw,height:th,components:4,
                colorSpace:"RGB",colorProfile:source.colorProfile,fullRange:true});
              await imaging.putPixels({documentID:source.id,layerID:layer.id,imageData:image,
                targetBounds:{left:b.left+x,top:b.top+y},replace:false});
            } finally { if (image) image.dispose(); }
          }
          validateCurrent(); docCheck(source);
          layer.visible=true;
          if (onWritten) await onWritten(layer);
          return layer;
        } catch (error) {
          try { await layer.delete(); }
          catch (_) { try { layer.visible=false; } catch (_) {} }
          throw error;
        }
      }, "Retouch Studio · окремий native шар обличчя");
    }
  };
}
module.exports = {createRetouchImaging};
