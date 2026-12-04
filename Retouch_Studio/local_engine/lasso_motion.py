"""Retouch Studio 2.0.33: preserve real motion samples in the integrated lasso.

Standalone Retouch_Lasso 1.9.8 is not modified. No changes to live-wire,
resolution, costs, anchor rules, or the 80-screen-pixel jump safety threshold.
"""
from collections import deque


def view_key(vp):
    return vp.cw, vp.ch, vp.zoom, vp.x0, vp.y0


def responsive_app(base):
    """Mixin for the existing Tk App; original solver receives every sample.

    Original App stores only the last motion before a frame, losing intermediate
    positions. A curved/fast movement may then look like one >80 px jump.
    Bounded buffering preserves those positions without inventing a straight
    interpolation or disabling deliberate pause-on-leave/pan/jump safeguards.
    """
    class ResponsiveApp(base):
        def __init__(self, *args, **kwargs):
            self._motion_samples = deque()
            super().__init__(*args, **kwargs)

        def _on_motion(self, event):
            super()._on_motion(event)
            if self._space or self._move is None or self.sess.paused:
                self._motion_samples.clear()
                return
            # Idle hover needs only one cursor update; never build an idle queue.
            if self.sess.state != self.sess.TRACING:
                self._motion_samples.clear()
                return
            token = (self.sess.start, self.sess.t_start)
            self._motion_samples.append((self._move, view_key(self.vp), token))
            if len(self._motion_samples) > 64:
                self._motion_samples.clear()
                self._move = None
                self.sess.pause("забагато необроблених рухів; контур збережено")

        def _flush_move(self):
            samples = list(self._motion_samples)
            self._motion_samples.clear()
            last, self._move = self._move, None
            # Original undo explicitly clears _move. Do not replay its queue.
            if last is None:
                return
            token = (self.sess.start, self.sess.t_start)
            if samples and any(trace != token for _, _, trace in samples):
                return  # Do not carry motion into, or pause, a new contour.
            if samples and any(view != view_key(self.vp) for _, view, _ in samples):
                self.sess.pause("змінився перегляд; рух не перенесено")
                return
            moves = [sample[0] for sample in samples]
            if not moves or moves[-1] != last:
                moves.append(last)  # Includes Ctrl press/release synthetic motion.
            self.sess.zoom = self.vp.zoom
            for u, v, ctrl in moves:
                x, y = self.vp.to_image(u, v)
                # Original move pauses on an actual >80px gap. Never bridge it.
                self.sess.move(x, y, straight=ctrl)
                if self.sess.paused:
                    break

        def _zoom(self, *args):
            self._flush_move()  # Use old coordinates before changing the view.
            return super()._zoom(*args)

        def _on_key(self, event):
            key = self._key(event)
            if key in ("Escape", "BackSpace", "Delete", "space") or (event.state & 4 and key in ("z", "y")):
                self._motion_samples.clear()
                self._move = None
            else:
                self._flush_move()
            return super()._on_key(event)

        def _on_key_release(self, event):
            self._flush_move()
            return super()._on_key_release(event)

        def _draw(self):
            # Same draw/update loop and PhotoImage reuse as the original App.
            # Only static photo+mask composition is cached, not the live line.
            self._pending = False
            if not hasattr(self, "vp"):
                return
            self._flush_move()
            from PIL import Image, ImageTk
            from lasso_core import build_pyramid
            from lasso_preview import PreviewCache
            if self.doc.version != self.mask_version:
                self.mask_pyr = build_pyramid(self.doc.cur)
                self.mask_version = self.doc.version
            if not hasattr(self, "_preview_cache"):
                self._preview_cache = PreviewCache()
            frame = self._preview_cache.render(self.vp, self.photo_pyr, self.mask_pyr,
                                                self.sess, self.opt, self.doc.version)
            im = Image.fromarray(frame)
            if self.tkimg is not None and (self.tkimg.width(), self.tkimg.height()) == im.size:
                self.tkimg.paste(im)
            else:
                self.tkimg = ImageTk.PhotoImage(im)
                self.canvas.itemconfig(self.img_id, image=self.tkimg)
            self._update_status()

    return ResponsiveApp
