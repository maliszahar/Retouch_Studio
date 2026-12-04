"""Retouch Studio 2.0.30: one-frame static preview cache for integrated lasso.

Overlay drawing below is from Retouch_Lasso 1.9.8 lasso_core.render (by malysh).
It is kept pixel-identical; photo/mask warp and tint are reused between motions.
Only display pixels are cached; solver/mask/RGB are never changed.
"""
import cv2
import numpy as np
from lasso_core import LassoSession, MODE_REMOVE, _warp_level, _warp_patch, _polyline


class PreviewCache:
    def __init__(self):
        self.key = None
        self.background = None
        self.sources = None
        self.builds = 0

    def render(self, vp, photo_pyr, mask_pyr, sess, opt, mask_version):
        sources = (photo_pyr, mask_pyr)
        same_sources = self.sources is not None and all(a is b for a,b in zip(sources, self.sources))
        key = (vp.cw, vp.ch, vp.zoom, vp.x0, vp.y0, mask_version, opt.mask_display, opt.tint_opacity)
        if not same_sources or key != self.key:
            canvas = _warp_level(photo_pyr, vp, (45, 45, 45))
            m = _warp_level(mask_pyr, vp, 0)
            if opt.mask_display == "tint":
                a = (m.astype(np.float32) / 255.0 * max(0.0, min(1.0, opt.tint_opacity)))[..., None]
                canvas = (canvas * (1 - a) + np.float32([0, 255, 0]) * a).astype(np.uint8)
            elif opt.mask_display == "outline":
                b = (m >= 128).astype(np.uint8)
                edge = (b ^ cv2.erode(b, np.ones((3, 3), np.uint8))).astype(bool)
                canvas[edge] = (0, 230, 255)
            self.background, self.sources, self.key = canvas, sources, key
            self.builds += 1
        # Drawing overlays must never contaminate the cached static background.
        canvas = self.background.copy()
        return draw_overlays(canvas, vp, sess, opt)


def draw_overlays(canvas, vp, sess, opt):
    pv = sess.preview
    if pv is not None:
        ch = _warp_patch(pv.changed.astype(np.uint8) * 255, pv.x0, pv.y0, vp)
        a = (ch.astype(np.float32) / 255.0 * 0.6)[..., None]
        col = np.float32([0, 200, 255]) if hasattr(pv, "transfer_target") else (np.float32([255, 30, 30]) if pv.mode == MODE_REMOVE else np.float32([0, 200, 255]))
        canvas = (canvas * (1 - a) + col * a).astype(np.uint8)

    # Draw approved session outlines behind the active yellow/magenta contour.
    # A contour is only an edit boundary, not necessarily the current mask edge.
    if opt.show_completed:
        for contour_id, index in sess.active_contours():
            op, path = sess.log[index], sess.completed_paths[index]
            selected = opt.selected_contour == contour_id
            colour = (255, 255, 255) if selected else ((0, 200, 255) if "transfer_target" in op else ((255, 110, 110) if op["mode"] == MODE_REMOVE else (80, 210, 255)))
            _polyline(canvas, path, vp, colour, 2 if selected else 1, closed=True)


    thick = 2 if vp.zoom >= 2 else 1
    for sg in sess.segments:
        _polyline(canvas, sg.path, vp, (255, 215, 0) if sg.kind != "straight" else (255, 150, 0), thick)
    if sess.closing is not None:
        _polyline(canvas, sess.closing.path, vp, (255, 215, 0) if sess.closing.kind == "close-magnet" else (255, 150, 0), thick)
    if sess.live is not None:
        _polyline(canvas, sess.live, vp, (255, 60, 255) if sess.live_kind == "auto" else (255, 150, 0), thick)
    if opt.show_trail and sess.trail:
        for q in np.rint(vp.to_screen(sess.trail)).astype(int):
            cv2.circle(canvas, tuple(q), 1, (200, 200, 200), -1)
    for i, q in enumerate(np.rint(vp.to_screen(sess.anchors())).astype(int) if sess.start else []):
        if i == 0:
            cv2.circle(canvas, tuple(q), int(sess.s.close_screen), (0, 0, 0), 3, cv2.LINE_AA)
            cv2.circle(canvas, tuple(q), int(sess.s.close_screen), (0, 255, 120), 1, cv2.LINE_AA)
        else:
            cv2.rectangle(canvas, (q[0] - 2, q[1] - 2), (q[0] + 2, q[1] + 2), (0, 0, 0), -1)
            cv2.rectangle(canvas, (q[0] - 1, q[1] - 1), (q[0] + 1, q[1] + 1), (255, 255, 255), -1)
    if sess.paused and sess.anchor is not None:
        q = tuple(np.rint(vp.to_screen([sess.anchor])[0]).astype(int))
        rr = int(sess.s.resume_screen)
        cv2.circle(canvas, q, rr, (0, 0, 0), 4, cv2.LINE_AA)
        cv2.circle(canvas, q, rr, (255, 140, 0), 2, cv2.LINE_AA)
    if opt.show_corridor and sess.cursor is not None and sess.state != LassoSession.PREVIEW and not sess.paused:
        c = tuple(np.rint(vp.to_screen([sess.cursor])[0]).astype(int))
        r = int(round(sess.s.width_screen))
        cv2.circle(canvas, c, r, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.circle(canvas, c, r, (255, 255, 255), 1, cv2.LINE_AA)
    return canvas
