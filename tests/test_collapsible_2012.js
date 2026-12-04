/* Only explicit UXP collapse state; no browser-native details behavior. */
const assert = require('assert');
const {initCollapsibles} = require('../Retouch_Studio/local_engine/collapsible_ui.js');
const bodies = [{style:{}}, {style:{}}];
const buttons = bodies.map((body,i) => ({
  attrs:{'data-collapse-target':String(i),'aria-expanded':i ? 'true' : 'false'},
  textContent:'Меню '+(i ? '−' : '+'),events:{},
  getAttribute(k){return this.attrs[k];},setAttribute(k,v){this.attrs[k]=v;},
  addEventListener(type,fn){(this.events[type] ||= []).push(fn);},
  click(){this.events.click.forEach(fn=>fn());}
}));
const doc={querySelectorAll:()=>buttons,getElementById:id=>bodies[Number(id)]};
initCollapsibles(doc);
assert.strictEqual(bodies[0].style.display,'none');
assert.strictEqual(bodies[1].style.display,'block');
buttons[0].click();assert.strictEqual(bodies[0].style.display,'block');
buttons[1].click();assert.strictEqual(bodies[1].style.display,'none');
// Collapsing a parent never resets its child controls or their state.
bodies[0].sliderValue=73;
buttons[0].click();buttons[0].click();assert.strictEqual(bodies[0].sliderValue,73);
initCollapsibles(doc);assert.strictEqual(buttons[0].events.click.length,1);
buttons[0].click();assert.strictEqual(bodies[0].style.display,'none');
assert.strictEqual(buttons[0].attrs['aria-expanded'],'false');
console.log('2.0.12: explicit collapse click, reopen, independent bodies and values OK');
