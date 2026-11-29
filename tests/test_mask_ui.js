// Стара прямокутна маска видалена і не викликається панеллю.
const assert=require('assert'),fs=require('fs'),path=require('path');
const root=path.join(__dirname,'../Retouch_Studio/local_engine');
const js=fs.readFileSync(path.join(root,'main.js'),'utf8');
const html=fs.readFileSync(path.join(root,'index.html'),'utf8');
const py=fs.readFileSync(path.join(root,'server.py'),'utf8');
assert(!js.includes('/preview_mask') && !py.includes('def preview_mask_reply'));
assert(html.includes('id="previewMaskButton" class="tool" disabled'));
assert(!html.includes('id="faceOverlay"'));
console.log('OK: попередній перегляд маски за прямокутником видалено');
