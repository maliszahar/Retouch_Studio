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
  let context = null, master = null, voices = new Map(), enabled = true, lastUpdate = -Infinity;
  function label() {
    button.textContent = enabled ? '🔊 ЗВУК: УВІМК.' : '🔇 ЗВУК: ВИМК.';
    button.setAttribute('aria-pressed', String(enabled));
    button.setAttribute('aria-label', enabled ? 'Вимкнути звук дронів' : 'Увімкнути звук дронів');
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
  function update(units, selected, team, timestamp, ended) {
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
    for (const key of voices.keys()) if (!active.has(key)) removeVoice(key);
    for (const [key, group] of active) {
      const voice = voices.get(key) || createVoice(key, profiles[group.type], group.variant);
      const target = Math.min(0.12, (group.moving ? 0.065 : 0.035) + Math.min(group.count-1,3)*0.008);
      voice.gain.gain.setTargetAtTime(target, context.currentTime, 0.1);
      voice.osc.frequency.setTargetAtTime(profiles[group.type].pitch + (group.variant-1)*4 + (group.moving ? 12 : 0), context.currentTime, 0.12);
    }
  }
  button.addEventListener('click', () => {
    enabled = !enabled; label();
    if (enabled) { unlock(); lastUpdate = -Infinity; }
    else if (context) { for (const key of voices.keys()) removeVoice(key); }
  });
  // Create/resume only from a user gesture (required by Android/iOS browsers).
  document.addEventListener('pointerdown', unlock, {passive:true});
  document.addEventListener('keydown', unlock);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden && context) for (const key of voices.keys()) removeVoice(key);
  });
  if (!Audio) { button.disabled = true; button.textContent = 'ЗВУК НЕДОСТУПНИЙ'; }
  else label();
  window.DroneAudio = {update};
})();
