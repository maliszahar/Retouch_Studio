# -*- coding: utf-8 -*-
"""Retouch Studio 1.9.8: optional, reversible organization; never delete files."""
from pathlib import Path
import os
import stat
import tkinter as tk
from tkinter import messagebox

ARCHIVE = "Retouch_OLD_TESTS"
# Only exact known old-test directories. No wildcard and no walk into folders.
OLD_TESTS = (
    "Retouch_Studio_1.8.8", "Retouch_Studio_1.9.7",
    "ВИПРАВЛЕННЯ_SAM_1.8.7", "ВИПРАВЛЕННЯ_ТЕСТУ_1.8.1",
    "ДІАГНОСТИКА_МОДЕЛЕЙ_1.7.7", "ДІАГНОСТИКА_МОДЕЛЕЙ_1.7.8",
    "ПОРІВНЯННЯ_МОДЕЛЕЙ_1.8.0", "ТЕСТ_DFINE_1.8.3",
    "ТЕСТ_MASK2FORMER_1.8.4", "ТЕСТ_MASK2FORMER_1.8.5",
    "ТЕСТ_SAM_POSE_1.8.6", "ТЕСТ_МАСКИ_1.7.9",
    "ТЕСТ_RF_SAM2_1.8.8", "ТЕСТ_КЛІКУ_SAM2_1.8.9",
    "ТЕСТ_РОЗУМНОЇ_ГУМКИ_1.9.0", "ТЕСТ_МАГНІТНОГО_КРАЮ_1.9.1",
    "ТЕСТ_ЖИВОГО_ЛАСО_1.9.2", "ТЕСТ_ЛАСО_1.9.4",
    "ТЕСТ_ЛАСО_1.9.5", "ТЕСТ_ЛАСО_1.9.6", "ТЕСТ_ЛАСО_1.9.7",
)


def is_link(path):
    """Avoid moving Windows junctions / symlinks or following archive links."""
    try:
        st = path.lstat()
        return stat.S_ISLNK(st.st_mode) or bool(getattr(st, 'st_file_attributes', 0) & 0x400)
    except FileNotFoundError:
        return False


def plan(root):
    root = Path(root)
    if not (root / 'Retouch_Studio_1.9.3' / '2_LASSO.bat').is_file():
        raise ValueError('Не знайдено Retouch_Studio_1.9.3\\2_LASSO.bat поруч із Retouch_Lasso. Нічого не переміщено.')
    target = root / ARCHIVE
    if is_link(target) or (target.exists() and not target.is_dir()):
        raise ValueError('Папка для старих тестів є посиланням або файлом. Нічого не переміщено.')
    candidates, skipped = [], []
    for name in OLD_TESTS:
        src, dst = root / name, target / name
        if not src.exists() and not is_link(src):
            continue
        if is_link(src) or not src.is_dir() or dst.exists() or is_link(dst):
            skipped.append(name)
        else:
            candidates.append(name)
    return candidates, skipped


def move_folders(root, candidates):
    root = Path(root)
    # Recheck preconditions immediately before moving; never merge or overwrite.
    current, _ = plan(root)
    allowed = set(current)
    names = [n for n in candidates if n in allowed and n in OLD_TESTS]
    if not names:
        return [], [], [n for n in candidates if n not in allowed]
    archive = root / ARCHIVE
    archive.mkdir(exist_ok=True)
    if is_link(archive) or not archive.is_dir():
        raise ValueError('Папка для старих тестів небезпечна. Нічого більше не переміщено.')
    moved, errors, skipped = [], [], []
    for name in names:
        src, dst = root / name, archive / name
        if is_link(archive) or is_link(src) or not src.is_dir() or dst.exists() or is_link(dst):
            skipped.append(name)
            continue
        try:
            # Same parent filesystem: a rename moves the folder, no copy/delete.
            os.rename(src, dst)
            moved.append(name)
        except OSError as exc:
            errors.append(f'{name}: {exc}')
    skipped.extend(n for n in candidates if n not in allowed)
    return moved, errors, skipped


def main():
    root = Path(__file__).absolute().parent.parent
    window = tk.Tk()
    window.withdraw()
    try:
        names, skipped = plan(root)
        if not names:
            detail = '\n'.join(skipped) if skipped else 'Знайомих старих папок поруч немає.'
            messagebox.showinfo('Прибирання 1.9.8', 'Нічого не переміщено.\n' + detail, parent=window)
            return
        listing = '\n'.join('• ' + n for n in names)
        skipped_text = '\n\nБуде пропущено (вже є в архіві або посилання):\n' + '\n'.join(skipped) if skipped else ''
        question = (f'Перемістити ці папки у {ARCHIVE}?\n\n{listing}{skipped_text}\n\n'
                    'НІЧОГО НЕ ВИДАЛЯЄМО. Увесь вміст залишиться в папках. '
                    'Плагін, Retouch_Studio_1.9.3 і Retouch_Lasso не переміщуємо. '
                    'Старі тести після перенесення можуть потребувати повернення на старе місце для запуску.\n\n'
                    'Натисніть «Так», лише якщо погоджуєтесь на весь список.')
        if not messagebox.askyesno('Прибирання 1.9.8 — підтвердження', question, default=messagebox.NO, parent=window):
            messagebox.showinfo('Прибирання 1.9.8', 'Скасовано. Нічого не переміщено.', parent=window)
            return
        moved, errors, changed = move_folders(root, names)
        msg = 'Переміщено в ' + ARCHIVE + ':\n' + ('\n'.join(moved) if moved else '(немає)')
        if skipped or changed:
            msg += '\n\nПропущено:\n' + '\n'.join(skipped + changed)
        if errors:
            msg += '\n\nНе вдалося перемістити:\n' + '\n'.join(errors) + '\nЗакрийте програми і спробуйте знову.'
        msg += '\n\nФайли не видалялися; щоб повернути тест, перемістіть його папку назад.'
        messagebox.showinfo('Прибирання 1.9.8 — результат', msg, parent=window)
    except (ValueError, OSError) as exc:
        messagebox.showerror('Прибирання 1.9.8', str(exc), parent=window)
    finally:
        window.destroy()


if __name__ == '__main__':
    main()
