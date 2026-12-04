/* Retouch Studio 2.0.27 — UXP panel show, not DOM focus or boot timing. */
class PanelLifecycle {
  constructor({open, activate, hide, onError = () => {}, defer = fn => Promise.resolve().then(fn)}) {
    this.open = open;
    this.activate = activate;
    this.onHide = hide;
    this.onError = onError;
    this.defer = defer;
    this.domReady = false;
    this.visible = false;
    this.epoch = 0;
    this.scheduledEpoch = null;
  }
  ready() { this.domReady = true; this.schedule(); }
  show() {
    if (!this.visible) this.epoch++;
    this.visible = true;
    this.schedule();
    // Do not return photo/HTTP promises: manifest v5 hooks have a 300ms deadline.
  }
  hide() {
    this.visible = false;
    this.epoch++;
    this.scheduledEpoch = null;
    this.onHide();
  }
  schedule() {
    if (!this.domReady || !this.visible || this.scheduledEpoch === this.epoch) return;
    const epoch = this.epoch;
    this.scheduledEpoch = epoch;
    this.defer(() => {
      if (!this.visible || this.epoch !== epoch) return;
      // Even a rejected engine launch must leave the UI usable for diagnostics.
      for (const action of [this.activate, this.open]) {
        try { Promise.resolve(action()).catch(this.onError); }
        catch (error) { this.onError(error); }
      }
    });
  }
}
function registerPanelLifecycle(entrypoints, panelId, lifecycle) {
  if (!entrypoints || typeof entrypoints.setup !== 'function') return false;
  // Called once by main.js. Only a native UXP panel show requests opening.
  entrypoints.setup({panels:{[panelId]:{
    show(rootNode, data) { lifecycle.show(); },
    hide(rootNode, data) { lifecycle.hide(); }
  }}});
  return true;
}
module.exports = {PanelLifecycle, registerPanelLifecycle};
