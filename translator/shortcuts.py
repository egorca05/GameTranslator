"""Portable Qt shortcuts mapped to the Windows hotkey API."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence

HOTKEYS = {
    800: ("Ручной перевод: показать или скрыть", "Ctrl+F7"),
    801: ("Автоперевод: включить или поставить на паузу", "Ctrl+F8"),
    802: ("Выбрать область экрана", "Ctrl+F9"),
    803: ("Временно скрыть или показать подложки", "Ctrl+F10"),
}
DEFAULT_SHORTCUTS = {str(ident): default for ident, (_, default) in HOTKEYS.items()}
PORTABLE = QKeySequence.SequenceFormat.PortableText

_MODIFIERS = (
    (Qt.KeyboardModifier.AltModifier, 0x0001),
    (Qt.KeyboardModifier.ControlModifier, 0x0002),
    (Qt.KeyboardModifier.ShiftModifier, 0x0004),
)
_NAVIGATION = {
    Qt.Key.Key_Space: 0x20,
    Qt.Key.Key_PageUp: 0x21,
    Qt.Key.Key_PageDown: 0x22,
    Qt.Key.Key_End: 0x23,
    Qt.Key.Key_Home: 0x24,
    Qt.Key.Key_Left: 0x25,
    Qt.Key.Key_Up: 0x26,
    Qt.Key.Key_Right: 0x27,
    Qt.Key.Key_Down: 0x28,
    Qt.Key.Key_Insert: 0x2D,
    Qt.Key.Key_Delete: 0x2E,
}


def windows_shortcut(text: str) -> tuple[int, int] | None:
    if text == "":
        return None
    sequence = QKeySequence.fromString(text, PORTABLE)
    if sequence.count() != 1:
        raise ValueError("Введите одно сочетание клавиш.")
    combination = sequence[0]
    key = combination.key()
    modifiers = combination.keyboardModifiers()
    mask = sum(flag for qt_flag, flag in _MODIFIERS if modifiers & qt_flag)
    supported = Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    if modifiers & ~supported or key == Qt.Key.Key_F12:
        raise ValueError("Выберите сочетание без клавиш Win и F12.")
    if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F24:
        return mask, 0x70 + key - Qt.Key.Key_F1
    if mask:
        if Qt.Key.Key_A <= key <= Qt.Key.Key_Z or Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            return mask, int(key)
        if key in _NAVIGATION:
            return mask, _NAVIGATION[key]
    raise ValueError("Используйте F1–F24 или Ctrl, Alt, Shift с буквой, цифрой или клавишей навигации.")


def windows_bindings(shortcuts: dict[str, str]) -> dict[int, tuple[int, int]]:
    bindings = {}
    for ident, (label, _) in HOTKEYS.items():
        try:
            binding = windows_shortcut(shortcuts[str(ident)])
        except ValueError as error:
            raise ValueError(f"{label}. {error}") from error
        if binding is not None:
            if binding in bindings.values():
                raise ValueError("Назначьте разные сочетания для каждого действия.")
            bindings[ident] = binding
    return bindings


def load_shortcuts(raw) -> dict[str, str]:
    defaults = DEFAULT_SHORTCUTS.copy()
    if not isinstance(raw, dict):
        return defaults
    proposed = {key: raw.get(key, default) for key, default in defaults.items()}
    if any(not isinstance(text, str) for text in proposed.values()):
        return defaults
    try:
        windows_bindings(proposed)
    except ValueError:
        return defaults
    return proposed
