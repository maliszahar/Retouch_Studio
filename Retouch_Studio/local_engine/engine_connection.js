/* 2.0.15 — connection/launch state only. Polling NEVER launches a process. */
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
      this.launchAt = null;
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
      const stalled = this.initializingAt !== null && this.now()-this.initializingAt >= 60000;
      return {...base, state:stalled?'stalled':'starting', label:stalled?'Запуск затягнувся':'Рушій готується…'};
    }
    if (this.launchAt !== null && this.now()-this.launchAt < 45000) {
      return {...base, state:'launching', label:'Очікую рушій…', showStart:true, launching:true};
    }
    const timedOut = this.launchAt !== null;
    return {...base, state:'offline', label:this.hadReady?'Рушій вимкнено':'Рушій не запущено',
      showStart:true, canStart:!this.dispatching,
      error:this.launchError || (timedOut?'Рушій не відповів за 45 с. Перевірте реєстрацію запуску та журнал рушія.':null)};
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
module.exports = {EngineConnection};
