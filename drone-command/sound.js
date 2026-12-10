/* Small procedural engine soundscape; no external audio files or network required. */
(function () {
  'use strict';
  const profiles = {
    recon:  {pitch: 178, waveform: 'sine',     tone: 1700},
    scout:  {pitch: 136, waveform: 'triangle', tone: 1200},
    heavy:  {pitch: 73,  waveform: 'sawtooth', tone: 440},
    bomber: {pitch: 91,  waveform: 'triangle', tone: 650},
    medic:  {pitch: 151, waveform: 'sine',     tone: 900}
  };
  const Audio = window.AudioContext || window.webkitAudioContext;
  const button = document.getElementById('soundToggle');
  let context = null, master = null, voices = new Map(), enabled = true, lastUpdate = -Infinity, activeEffects = 0;const lastEffect = new Map();
  function label() {
    button.textContent = enabled ? '🔊' : '🔇';
    button.title = enabled ? 'Вимкнути звук' : 'Увімкнути звук';
    button.setAttribute('aria-pressed', String(enabled));
    button.setAttribute('aria-label', enabled ? 'Вимкнути звук гри' : 'Увімкнути звук гри');
  }
  function unlock() {
    if (!enabled || !Audio || document.hidden) return;
    try {
      if (!context) {
        context = new Audio();
        master = context.createGain();
        master.gain.value = 0.14;
        master.connect(context.destination);
      }
      if (context.state === 'suspended') context.resume().catch(() => {});
    } catch (_) { button.textContent = 'ЗВУК НЕДОСТУПНИЙ'; button.disabled = true; }
  }
  function removeVoice(key) {
    const v = voices.get(key);
    if (!v) return;
    // Fade before stopping to avoid clicks when drones die or selection changes.
    const now = context.currentTime;
    v.gain.gain.cancelScheduledValues(now);
    v.gain.gain.setTargetAtTime(0, now, 0.04);
    v.osc.stop(now + 0.25);
    v.osc.onended = () => { v.osc.disconnect(); v.filter.disconnect(); v.gain.disconnect(); };
    voices.delete(key);
  }
  function createVoice(key, profile, variant) {
    const osc = context.createOscillator(), filter = context.createBiquadFilter(), gain = context.createGain();
    osc.type = profile.waveform;
    osc.frequency.value = profile.pitch + (variant - 1) * 4;
    filter.type = 'lowpass'; filter.frequency.value = profile.tone;
    gain.gain.value = 0;
    osc.connect(filter); filter.connect(gain); gain.connect(master); osc.start();
    const voice = {osc, filter, gain}; voices.set(key, voice); return voice;
  }
  function update(units, selected, team, timestamp, ended, points=[]) {
    if (!context || !enabled || document.hidden || !Number.isFinite(timestamp) || timestamp - lastUpdate < 180) return;
    lastUpdate = timestamp;
    const own = ended ? [] : units.filter(u => u.team === team && u.hp > 0 && u.moving && profiles[u.type]);
    const chosen = selected.filter(u => own.includes(u));
    // A selected squad is easier to listen to. Otherwise mix up to four distinct
    // types/variants of the player's drones, keeping sound levels bounded.
    const audible = chosen.length ? chosen : own;
    const groups = new Map();
    for (const u of audible) {
      const variant = Math.max(1, Math.min(10, Number(u.variant) || 1));
      const key = u.type + ':' + variant;
      if (!groups.has(key)) groups.set(key, {type:u.type, variant, count:0, moving:false});
      const g = groups.get(key); g.count++; g.moving ||= !!u.moving;
    }
    const active = new Map(Array.from(groups).slice(0,4));
    // One quiet voice per operating resource type, only for visible friendly ownership.
    const resourceProfiles={gas:{pitch:85,waveform:'sine',tone:380},oil:{pitch:55,waveform:'triangle',tone:250},coal:{pitch:67,waveform:'sawtooth',tone:210}};
    if(!ended)for(const p of points){if(!p.audible||!resourceProfiles[p.kind])continue;const key='resource:'+p.kind;if(!active.has(key))active.set(key,{type:key,variant:1,count:1,resource:true})} 
    for (const key of voices.keys()) if (!active.has(key)) removeVoice(key);
    for (const [key, group] of active) {
      const profile=group.resource?resourceProfiles[group.type.slice(9)]:profiles[group.type];
      const voice = voices.get(key) || createVoice(key, profile, group.variant);
      const target = group.resource?0.025:Math.min(0.12, (group.moving ? 0.065 : 0.035) + Math.min(group.count-1,3)*0.008);
      voice.gain.gain.setTargetAtTime(target, context.currentTime, 0.1);
      voice.osc.frequency.setTargetAtTime(profile.pitch + (group.variant-1)*4 + (group.moving ? 12 : 0), context.currentTime, 0.12);
    }
  }
  function playEffect(kind,variant=1,subtype='') {
    if (!context || !enabled || document.hidden || context.state !== 'running' || activeEffects >= 8) return;
    const sounds = {
      recon: {freq:760, end:320, time:.11, type:'sine', volume:.18},
      scout: {freq:430, end:115, time:.16, type:'square', volume:.15},
      heavy: {freq:190, end:48, time:.30, type:'sawtooth', volume:.24},
      bomber: {freq:115, end:38, time:.35, type:'triangle', volume:.26},
      turret: {freq:280, end:75, time:.20, type:'square', volume:.20},
      explosion: {freq:105, end:30, time:.55, type:'sawtooth', volume:.42},
      resource_alert: {freq:660, end:880, time:.22, type:'sine', volume:.22},
      hangar_door: {freq:125, end:68, time:.85, type:'sawtooth', volume:.16}
    };
    const p = sounds[kind]; if (!p) return;
    const now = context.currentTime;
    if (now - (lastEffect.get(kind) ?? -Infinity) < (kind === 'explosion' ? .10 : .07)) return;
    lastEffect.set(kind, now); activeEffects++;
    const osc=context.createOscillator(), gain=context.createGain(), filter=context.createBiquadFilter();
    const variation=Math.max(0,Math.min(9,(Number(variant)||1)-1))*10;
    const weight=kind==='explosion'?({heavy:-22,bomber:-12,recon:35,scout:18,medic:27}[subtype]||0):0;
    osc.type=p.type; osc.frequency.setValueAtTime(p.freq+variation+weight,now); osc.frequency.exponentialRampToValueAtTime(p.end,now+p.time);
    filter.type='lowpass'; filter.frequency.value=kind==='explosion'?500:1400;
    gain.gain.setValueAtTime(p.volume,now); gain.gain.exponentialRampToValueAtTime(.001,now+p.time);
    osc.connect(filter); filter.connect(gain); gain.connect(master); osc.start(now); osc.stop(now+p.time+.02);
    osc.onended=()=>{activeEffects--;osc.disconnect();filter.disconnect();gain.disconnect()};
  }
  button.addEventListener('click', () => {
    enabled = !enabled; label();
    if (enabled) { unlock(); if(master)master.gain.setTargetAtTime(.14,context.currentTime,.03); lastUpdate = -Infinity; }
    else if (context) { master.gain.setTargetAtTime(0,context.currentTime,.03); for (const key of voices.keys()) removeVoice(key); }
  });
  // Create/resume only from a user gesture (required by Android/iOS browsers).
  document.addEventListener('pointerdown', unlock, {passive:true});
  document.addEventListener('keydown', unlock);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden && context) for (const key of voices.keys()) removeVoice(key);
  });
  if (!Audio) { button.disabled = true; button.textContent = 'ЗВУК НЕДОСТУПНИЙ'; }
  else label();
  window.DroneAudio = {update,playEffect};
})();
