"use strict";
/* Model switching always starts from ONE immutable native snapshot, not from
   the previous retouch layer. Dependency-injected; real UXP QA still required. */
const {createRetouchImaging} = require("./retouch_imaging.js");
const MODES = {soft_local:"ModelScope Local + пом'якшення CPU", abpn:"ModelScope ABPN blend", soft:"Пом'якшення CPU (не AI)"};
function encode(bytes) {
  if (!(bytes instanceof Uint8Array)) throw new Error("Expected bytes");
  const abc="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"; let out="", block="";
  for(let i=0;i<bytes.length;i+=3){
    const a=bytes[i], b=bytes[i+1], c=bytes[i+2], n=(a<<16)|((b||0)<<8)|(c||0);
    block+=abc[(n>>>18)&63]+abc[(n>>>12)&63]+(i+1<bytes.length?abc[(n>>>6)&63]:"=")+(i+2<bytes.length?abc[n&63]:"=");
    if(block.length>=65536){out+=block;block="";}
  }
  return out+block;
}
function decode(text, size) {
  if(typeof text!=="string" || text.length!==4*Math.ceil(size/3) || /[^A-Za-z0-9+/=]/.test(text) || text.slice(0,-2).includes("=") || (size%3===1 ? !text.endsWith("==") : size%3===2 ? !text.endsWith("=") || text.endsWith("==") : text.includes("="))) throw new Error("Некоректний native результат");
  const abc="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/", out=new Uint8Array(size);let j=0;
  for(let i=0;i<text.length;i+=4){
    const n=(abc.indexOf(text[i])<<18)|(abc.indexOf(text[i+1])<<12)|((text[i+2]==="="?0:abc.indexOf(text[i+2]))<<6)|(text[i+3]==="="?0:abc.indexOf(text[i+3]));
    for(const shift of [16,8,0])if(j<size)out[j++]=(n>>>shift)&255;
  }
  return out;
}
function sameBasis(a,b){return a.length===b.length && a.every((v,i)=>v===b[i]);}
function createRetouchController(api) {
  const docs=new Map();let busy=false;
  function record(session) {
    const doc=api.currentDocument();
    if(!doc || doc.id!==session.docId || Number(doc.width)!==session.width || Number(doc.height)!==session.height ||
       (session.sourceBounds && (session.sourceBounds.left!==0 || session.sourceBounds.top!==0))) throw new Error("Маски/документ змінили геометрію. Почніть новий сеанс.");
    let r=docs.get(doc.id);
    if(!r){r={session,expected:api.history(doc),original:api.history(doc),source:null,people:new Map(),layers:new Set()};docs.set(doc.id,r);}
    if(r.source && r.session!==session)throw new Error("Сеанс масок скинуто після ретуші. Збережіть PSD і відкрийте оригінал новим документом для нового досліду.");
    if(!r.source && r.session!==session){r.session=session;r.expected=api.history(doc);r.original=r.expected;}
    if(!r.source && session.sourceHistory!==r.expected)throw new Error("Фото змінилося після пошуку маски. Почніть новий сеанс перед ретушшю.");
    if(api.history(doc)!==r.expected)throw new Error("Історія Photoshop змінилася поза ретушшю. Щоб не накопичувати ефект, збережіть PSD і відкрийте оригінал як новий документ.");
    return r;
  }
  const imaging=createRetouchImaging({...api,
    revision(doc){const r=docs.get(doc.id);if(!r || api.history(doc)!==r.expected)throw new Error("Оригінал змінився");return r.original;},
    createLayer:async(doc,name)=>api.createLayer(doc,name.replace("AI обличчя", "ретуш обличчя"))});
  function selected(session){const r=docs.get(session.docId);return r && r.session===session && r.people.get(session.person() && session.person().id);}
  return {
    async apply({session, mode, amount, consent, texture=.9, lines=.75, run, validate}) {
      if(busy)throw new Error("Ретуш уже виконується");
      if(!Object.prototype.hasOwnProperty.call(MODES,mode) || typeof amount!=="number" || !Number.isFinite(amount) || amount<0 || amount>1)throw new Error("Оберіть режим і силу 0..100%");
      if(amount>0 && mode==="soft_local" && consent!==true)throw new Error("Окремо дозвольте local синтез та підтвердьте умови ваг у блоці ретуші");
      const p=session.person(), skin=session.skinForSelected();
      if(!p || !skin || skin.empty || !session.canRetouch())throw new Error("Виділіть шкіру, виберіть профіль і підтвердьте людину");
      const peers=session.people().filter(x=>x.id!==p.id).map(x=>x.mask);
      const basis=[session,p.id,p.mask,skin.mask,...peers,mode,consent,texture,lines,session.retouchWeightRevision || 0];
      busy=true;let r, writing=false, layer=null;
      const check=()=>{
        validate();
        if(session.person()!==p || p.mask!==basis[2] || session.skinForSelected()!==skin || !sameBasis(peers,session.people().filter(x=>x.id!==p.id).map(x=>x.mask)))throw new Error("Маски людини/шкіри/сусідів змінилися. Застарілу ретуш не застосовано");
        const d=api.currentDocument();if(!d || d.id!==session.docId)throw new Error("Документ змінився");
        if(r && !writing && api.history(d)!==r.expected)throw new Error("Оригінал змінився під час обчислення");
      };
      try {
        r=record(session);check();
        const previous=r.people.get(p.id);
        if(amount===0){
          if(previous && previous.layer)await api.modal(async()=>{check();previous.layer.visible=false;r.expected=api.history(api.currentDocument());},"Ретуш · сила 0% = ДО");
          return {zero:true};
        }
        let cache=previous && sameBasis(previous.basis,basis) ? previous.cache : null;
        if(!cache){
          const plan=await run("retouch_prepare",{mode,consent,mask:p.mask,skin:skin.mask,peers});check();
          if(!Array.isArray(plan.roi) || plan.roi.length!==4 || !plan.roi.every(Number.isInteger) || !Array.isArray(plan.source_size) || plan.source_size[0]!==session.width || plan.source_size[1]!==session.height)throw new Error("Інша геометрія моделі");
          const [left,top,right,bottom]=plan.roi, width=right-left,height=bottom-top;
          if(left<0 || top<0 || right>session.width || bottom>session.height || Math.min(width,height)<128 || width*height>1500000)throw new Error("Неприпустима ROI моделі");
          if(!r.source){r.source=await imaging.capture();check();}
          if(r.source.colorProfile!=="sRGB IEC61966-2.1")throw new Error("Для тесту моделей потрібна окрема sRGB копія. Профіль оригіналу не змінено.");
          const roi={left,top,right,bottom}, pixels=r.source.readROI(roi);
          const common={mode,consent,width,height,depth:r.source.componentSize,profile:r.source.colorProfile,
            native:encode(new Uint8Array(pixels.buffer,pixels.byteOffset,pixels.byteLength))};
          const parsed=await run("retouch_parse",{...common,ownership:plan.ownership});check();
          const alpha=mode==="abpn" ? parsed.model_alpha : parsed.alpha;
          let target;
          if(mode==="soft_local"){
            const localAlpha=parsed.model_alpha;
            const holes=await run("retouch_detect",{...common,alpha:localAlpha});check();
            const result=await run("retouch_inpaint",{...common,alpha:localAlpha,holes:holes.holes});check();target=result.target;
          } else if(mode==="abpn"){
            const result=await run("retouch_blend",{...common,alpha});check();target=result.target;
          }
          cache={common,alpha,target,roi};
        }
        const rendered=await run("retouch_finish",{...cache.common,alpha:cache.alpha,target:cache.target,amount,texture,lines});check();
        const w=cache.roi.right-cache.roi.left,h=cache.roi.bottom-cache.roi.top;
        if(rendered.outside_unchanged!==true || !Number.isInteger(rendered.changed) || rendered.changed<0 || rendered.changed>w*h)throw new Error("Не підтверджено ізоляцію результату");
        if(!rendered.changed)throw new Error("За цієї сили видимих змін немає. Нового шару не створено.");
        const bytes=decode(rendered.rendered,w*h*3*(r.source.componentSize/8));
        const support=decode(rendered.support,w*h);
        const rgb=r.source.componentSize===16 ? new Uint16Array(bytes.buffer) : bytes;
        writing=true;
        // Writer validates the original revision before creating its own layer.
        layer=await imaging.writeNewLayer({source:r.source,roi:cache.roi,renderedRGB:rgb,effectAlpha:support,personId:p.id,amount,validateCurrent:check,
          onWritten(created){
            check();created.name=`Людина ${p.id} · ${MODES[mode]} · ${Math.round(amount*100)}%`;
            if(previous && previous.layer)previous.layer.visible=false;
            r.expected=api.history(api.currentDocument());
          }});
        if(!layer)throw new Error("Порожній результат ретуші");
        r.layers.add(layer.id);
        r.people.set(p.id,{basis,cache,layer,visible:true});
        return {changed:rendered.changed,mode,layerId:layer.id};
      } catch(error){
        if(layer)await api.modal(async()=>{try{await layer.delete();}finally{if(r)r.expected=api.history(api.currentDocument());}},"Ретуш · прибрати лише невдалий новий шар");
        else if(writing && r)r.expected=api.history(api.currentDocument());
        throw error;
      } finally {busy=false;}
    },
    async reset(docId) {
      if(busy)throw new Error("Дочекайтеся завершення ретуші перед скасуванням");
      const r=docs.get(docId);if(!r)return;
      busy=true;
      try {
        await api.modal(async()=>{
          const doc=api.currentDocument();
          if(!doc || doc.id!==docId)throw new Error("Документ змінився. Скасування не виконано");
          // Explicit cancellation hides only our own layers, including older
          // model variants. Never rewind history, delete layers or edit RGB.
          // Resolve live IDs: external Undo may have removed an owned layer.
          const hide=layers=>{for(const layer of Array.from(layers || [])){
            if(r.layers.has(layer.id))layer.visible=false;
            if(layer.layers)hide(layer.layers);
          }};
          hide(doc.layers);
        },"Ретуш · скасувати результати без видалення шарів");
        if(r.source)r.source.dispose();
        docs.delete(docId);
      } finally {busy=false;}
    },
    hasResult(session){return !!selected(session);},
    async compare(session){
      if(busy)throw new Error("Дочекайтеся ретуші");
      const r=record(session),p=selected(session);if(!p || !p.layer)throw new Error("Спершу застосуйте ретуш для цієї людини");
      await api.modal(async()=>{record(session);p.visible=!p.layer.visible;p.layer.visible=p.visible;r.expected=api.history(api.currentDocument());},"Ретуш · ДО / ПІСЛЯ");
      return p.visible;
    },
    closeMissing(ids){for(const [id,r] of docs)if(!ids.includes(id)){if(r.source)r.source.dispose();docs.delete(id);}},
    isBusy(){return busy;}
  };
}
module.exports={createRetouchController,MODES,encode,decode};
