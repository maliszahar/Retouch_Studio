"""SAM31 Safe Test 1.0.1 - retain startup errors when launched with pythonw."""
from pathlib import Path
import traceback

if __name__ == '__main__':
    try:
        import tkinter as tk
        from gui import App
        root = tk.Tk()
        App(root)
        root.mainloop()
    except Exception:
        folder = Path(__file__).resolve().parent / 'results'
        folder.mkdir(exist_ok=True)
        log = folder / 'startup_error.log'
        log.write_text(traceback.format_exc(), encoding='utf-8')
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, 'Не вдалося відкрити SAM31 Safe Test 1.0.1.\n' + str(log), 'Помилка запуску', 16)
        raise
