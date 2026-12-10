const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const events = {}, buttonEvents = {}, oscillators = [];
const param = () => ({value:0, setTargetAtTime(value){this.value=value},setValueAtTime(value){this.value=value},exponentialRampToValueAtTime(value){this.value=value}, cancelScheduledValues(){}});
const node = () => ({connect(){}, disconnect(){}});
const button = {setAttribute(){}, addEventListener(type,fn){buttonEvents[type]=fn}};
class AudioContext {
  constructor(){ this.currentTime=1;this.state='running';this.destination={}; }
  createGain(){return {...node(),gain:param()};}
  createBiquadFilter(){return {...node(),frequency:param()};}
  createOscillator(){const o={...node(),frequency:param(),start(){},stop(){this.stopped=true}};oscillators.push(o);return o;}
}
const document={getElementById:()=>button, addEventListener(type,fn){events[type]=fn}, hidden:false};
const window={AudioContext};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../sound.js'),'utf8'),{window,document,Number,Map,Math,Array,String});
assert.equal(oscillators.length,0, 'audio must wait for a gesture');
events.pointerdown();
let units=[{team:'ally',type:'recon',variant:1,hp:75,moving:true},{team:'ally',type:'recon',variant:2,hp:75,moving:true},{team:'ally',type:'heavy',variant:1,hp:190,moving:true}];
window.DroneAudio.update(units,[],'ally',200,false);
assert.equal(oscillators.length,3);
assert.notEqual(oscillators[0].frequency.value,oscillators[1].frequency.value);
assert.notEqual(oscillators[0].type,oscillators[2].type);
units.forEach(u=>u.moving=false);window.DroneAudio.update(units,[],'ally',400,false);assert(oscillators.every(o=>o.stopped),'stationary drones are silent');
units.forEach(u=>u.moving=true);window.DroneAudio.update(units,[],'ally',600,false);
buttonEvents.click();
assert(oscillators.every(o=>o.stopped),'mute stops all engines');
window.DroneAudio.update(units,[],'ally',800,false);
assert.equal(oscillators.length,6,'no new voices when muted');
buttonEvents.click();
window.DroneAudio.update(units,[],'ally',1000,false);
assert.equal(oscillators.length,9,'unmute resumes sounds');
window.DroneAudio.playEffect('scout');window.DroneAudio.playEffect('explosion');assert.equal(oscillators.length,11,'different shot and explosion effects');assert.notEqual(oscillators[9].type,oscillators[10].type);
document.hidden=true;events.visibilitychange();assert(oscillators.every(o=>o.stopped));
console.log('Engine profiles, variants, gesture, mute and background: OK');
// Captured friendly resource sites run quietly; neutral/enemy sites stay silent.
document.hidden=false;events.pointerdown();let before=oscillators.length;
window.DroneAudio.update([],[],'ally',1400,false,[{kind:'gas',audible:false},{kind:'oil',audible:true},{kind:'coal',audible:true}]);
assert.equal(oscillators.length,before+2,'only friendly active resource types sound');
const resourceVoices=oscillators.slice(before);
window.DroneAudio.update([],[],'ally',1600,false,[{kind:'oil',audible:false}]);assert(resourceVoices.every(o=>o.stopped),'lost and neutral sites stop sounding');
window.DroneAudio.update([],[],'ally',1800,false,[{kind:'gas',audible:true}]);let resource=oscillators[oscillators.length-1];
window.DroneAudio.update([],[],'ally',2000,true,[{kind:'gas',audible:true}]);assert(resource.stopped,'game end stops site sound');
window.DroneAudio.update([],[],'ally',2200,false,[{kind:'gas',audible:true}]);resource=oscillators[oscillators.length-1];buttonEvents.click();assert(resource.stopped,'mute stops site sound');
console.log('Resource ownership, end and mute audio: OK');

buttonEvents.click();before=oscillators.length;window.DroneAudio.playEffect('hangar_door');assert.equal(oscillators.length,before+1,'hangar gate has a sound');buttonEvents.click();before=oscillators.length;window.DroneAudio.playEffect('hangar_door');assert.equal(oscillators.length,before,'gate sound respects mute');
console.log('Hangar gate sound and mute: OK');
