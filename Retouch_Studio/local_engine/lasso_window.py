"""Retouch Studio 2.0.31: maximize integrated lasso before its initial photo fit.

Use normal OS maximization, not borderless fullscreen: close/save controls and
sidebar remain available. Original App._first_fit runs after startup and fits
the entire photograph into the actual canvas, keeping its aspect ratio.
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
    # Include the final save/transfer bars in layout before the existing 50 ms
    # App._first_fit callback reads canvas dimensions. No recurring auto-fit:
    # the user's later wheel zoom, pan and trace must not be reset.
    root.update_idletasks()
    return True
