"""Retouch Studio 2.0.32: maximize integrated lasso before its initial photo fit.

Use normal OS maximization, not borderless fullscreen: close/save controls and
sidebar remain available. Original App._first_fit is deferred until the mapped canvas geometry settles,
then fits the entire photograph while keeping its aspect ratio.
"""


def maximize_window(root):
    """Windows first, then an alternative WM hint. Never force normal state.

    Maximization is a window-manager request; a failure must not prevent editing.
    This helper has no Tk import so its ordering/fallback can be tested headlessly.
    """
    try:
        root.state("zoomed")
    except Exception:
        try:
            root.attributes("-zoomed", True)
        except Exception:
            root.update_idletasks()
            return False
    # Request layout of the final save/transfer bars. This alone does NOT prove
    # Windows has delivered the final canvas geometry: initial_fit_app waits
    # for mapping and quiet Configure events before the one-time fit.
    root.update_idletasks()
    return True


def initial_fit_app(base):
    """Fit once AFTER mapped canvas geometry settles, not on the old 50ms timer.

    Tk/Windows may deliver the maximized canvas size later than window creation.
    Fitting its 1x1 placeholder (clamped to 100x100 by App) makes a tiny photo;
    later Configure preserves that tiny zoom. Debounce ONLY during startup.
    Any intentional interaction cancels pending automatic fit permanently.
    """
    import time

    class InitialFitApp(base):
        def __init__(self, *args, **kwargs):
            self._initial_fit_pending = True
            self._initial_fit_job = None
            self._initial_fit_size = None
            self._initial_fit_started = time.monotonic()
            self._initial_fit_checks = 0
            super().__init__(*args, **kwargs)

        def _cancel_fit_job(self):
            job, self._initial_fit_job = self._initial_fit_job, None
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass  # Already dispatched, or window has been destroyed.

        def _stop_initial_fit(self):
            self._initial_fit_pending = False
            self._cancel_fit_job()

        def _queue_initial_fit(self):
            if not self._initial_fit_pending or not hasattr(self, 'vp'):
                return
            self._cancel_fit_job()
            self._initial_fit_size = (self.canvas.winfo_width(), self.canvas.winfo_height())
            self._initial_fit_job = self.root.after(150, self._fit_when_ready)

        def _first_fit(self):
            # Receives the original App's 50ms callback; never fit a placeholder.
            self._queue_initial_fit()

        def _on_configure(self, event):
            super()._on_configure(event)
            self._queue_initial_fit()

        def _fit_when_ready(self):
            self._initial_fit_job = None
            if not self._initial_fit_pending:
                return
            self._initial_fit_checks += 1
            mapped = self.canvas.winfo_ismapped()
            size = (self.canvas.winfo_width(), self.canvas.winfo_height())
            ready = mapped and size[0] >= 200 and size[1] >= 150
            settled = size == self._initial_fit_size and time.monotonic() - self._initial_fit_started >= .3
            if not ready or not settled:
                if self._initial_fit_checks >= 20:
                    self._stop_initial_fit()  # Hidden/unavailable window: no endless timer.
                    return
                self._queue_initial_fit()
                return
            self._stop_initial_fit()  # Later resize/zoom must NOT trigger another fit.
            super()._first_fit()
            if self.sess.state == self.sess.IDLE:
                self.sess.message = 'Фото вписано у вікно. Клікніть на краю й ведіть курсор; колесо — масштаб.'

        def _on_click(self, event):
            self._stop_initial_fit()
            return super()._on_click(event)

        def _zoom(self, *args):
            self._stop_initial_fit()
            return super()._zoom(*args)

        def _pan_start(self, event):
            self._stop_initial_fit()
            return super()._pan_start(event)

        def _on_key(self, event):
            self._stop_initial_fit()
            return super()._on_key(event)

        def _pan_move(self, event):
            self._stop_initial_fit()
            return super()._pan_move(event)

    return InitialFitApp
