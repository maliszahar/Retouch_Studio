/* 2.0.25 — connection/launch state only. Polling NEVER launches a process. */
class EngineConnection {
  constructor(now = () => Date.now()) {
    this.now = now;
    this.observed = false;
    this.health = null;
    this.compatible = false;
    this.hadReady = false;
    this.launchAt = null;
    this.launchError = null;
    this.dispatching = false;
    this.initializingAt = null;
  }
  observe(health, compatible) {
    this.observed = true;
    this.health = health || null;
    this.compatible = !!compatible;
    if (health) {
      if (health.ready || health.startupError || !compatible) this.launchAt = null;
      this.launchError = null;
      if (health.ready && compatible && !health.startupError) this.hadReady = true;
      if (!health.ready && !health.startupError && compatible) {
        if (this.initializingAt === null) this.initializingAt = this.now();
      } else this.initializingAt = null;
    } else this.initializingAt = null;
  }
  view() {
    const base = {showStart:false, canStart:false, launching:false};
    if (!this.observed) return {...base, state:'checking', label:'Перевіряю рушій…'};
    if (this.health) {
      if (!this.compatible) return {...base, state:'mismatch', label:'Оновіть рушій'};
      if (this.health.startupError) return {...base, state:'error', label:'Помилка рушія'};
      if (this.health.ready) return {...base, state:'ready', label:'Маски: CPU'};
      const stalled = this.initializingAt !== null && this.now()-(this.launchAt === null ? this.initializingAt : this.launchAt) >= (this.launchAt === null ? 60000 : 150000);
      return {...base, state:stalled?'stalled':'starting', label:stalled?'Запуск затягнувся':'Рушій готується…'};
    }
    if (this.launchAt !== null && this.now()-this.launchAt < 150000) {
      return {...base, state:'launching', label:'Очікую рушій…', showStart:true, launching:true};
    }
    const timedOut = this.launchAt !== null;
    return {...base, state:'offline', label:this.hadReady?'Рушій вимкнено':'Рушій не запущено',
      showStart:true, canStart:!this.dispatching,
      error:this.launchError || (timedOut?'Рушій не відповів за 150 с. Перевірте реєстрацію запуску та engine_launcher.log у папці local_engine.':null)};
  }
  async launch(openExternal, changed = () => {}) {
    if (!this.view().canStart || this.dispatching) return false;
    this.dispatching = true;
    this.launchAt = this.now();
    this.launchError = null;
    changed();
    try {
      // Constant, not a path/command supplied by a server or document.
      const error = await openExternal('retouchstudio://start');
      // UXP can resolve with a non-empty error string rather than reject.
      if (typeof error === 'string' && error.trim()) throw new Error(error);
      return true; // only OS dispatch, NOT proof the engine is running
    } catch (error) {
      this.launchAt = null;
      this.launchError = 'Не вдалося передати запуск Windows. Один раз запустіть REGISTER_START_BUTTON.bat з папки рушія.';
      throw error;
    } finally {
      this.dispatching = false;
      changed();
    }
  }
}
// A separate explicit launch loop; ordinary health polling never calls shell.
async function waitForEngine({probe, connection, now = () => Date.now(),
    sleep = ms => new Promise(resolve => setTimeout(resolve, ms))}) {
  const deadline = (connection.launchAt === null ? now() : connection.launchAt) + 150000;
  while (now() < deadline) {
    const tick = now();
    await probe(Math.min(750, deadline - tick));
    const state = connection.view().state;
    if (state === 'ready') return true;
    if (state === 'mismatch' || state === 'error') return false;
    const delay = Math.min(750 - (now() - tick), deadline - now());
    if (delay > 0) await sleep(delay);
  }
  return false;
}
// One attempt per visible opening, NOT per health poll or focus event. A shell
// dialog can return focus; that must never trigger a recursive launch/error loop.
class PanelEngineActivation {
  constructor({probe, connection, launch, onError = () => {}}) {
    this.probe = probe;
    this.connection = connection;
    this.launch = launch;
    this.onError = onError;
    this.epoch = 0;
    this.handled = false;
    this.pending = null;
  }
  hide() { this.epoch++; this.handled = false; }
  show() {
    if (this.handled) return this.pending || Promise.resolve(false);
    this.handled = true;
    const epoch = this.epoch;
    this.pending = (async () => {
      try {
        await this.probe();
        // A hidden panel, a reachable/initializing server or a previous launch
        // may not start a process. startEngineFromPanel also has its own lock.
        if (epoch !== this.epoch || !this.connection.view().canStart) return false;
        await this.launch();
        return true;
      } catch (error) {
        this.onError(error);
        return false;
      }
    })();
    return this.pending;
  }
}
module.exports = {EngineConnection, waitForEngine, PanelEngineActivation};
