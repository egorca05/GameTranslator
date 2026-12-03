import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from translator.gui import MainWindow
from translator.shortcuts import DEFAULT_SHORTCUTS, load_shortcuts, windows_bindings, windows_shortcut


class ShortcutPreferencesTests(unittest.TestCase):
    def test_modifiers_navigation_and_disabled_action(self):
        self.assertEqual(windows_shortcut("Ctrl+Shift+A"), (0x0006, 0x41))
        self.assertEqual(windows_shortcut("Alt+Left"), (0x0001, 0x25))
        self.assertEqual(windows_shortcut("F7"), (0, 0x76))
        self.assertIsNone(windows_shortcut(""))
        with self.assertRaises(ValueError):
            windows_shortcut("Ctrl+F12")
        with self.assertRaises(ValueError):
            windows_shortcut("A")

    def test_duplicate_bindings_and_legacy_settings(self):
        duplicates = dict(DEFAULT_SHORTCUTS, **{"801": "Ctrl+F7"})
        with self.assertRaises(ValueError):
            windows_bindings(duplicates)
        self.assertEqual(load_shortcuts(duplicates), DEFAULT_SHORTCUTS)
        self.assertEqual(load_shortcuts(None), DEFAULT_SHORTCUTS)
        self.assertEqual(load_shortcuts({"801": ""})["801"], "")


class SettingsDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.environment = patch.dict(os.environ, {"GAME_TRANSLATOR_DATA": self.temp.name})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.window = MainWindow(demo=True)
        self.addCleanup(self.window.close)

    def test_save_hotkeys_and_load_them_in_a_new_window(self):
        window = self.window
        window.open_settings()
        window.fill_shortcut_edits(dict(DEFAULT_SHORTCUTS, **{"800": "Ctrl+Shift+K", "803": ""}))
        window.save_and_close_settings()
        self.assertFalse(window.settings_dialog.isVisible())
        self.assertEqual(window.shortcuts["800"], "Ctrl+Shift+K")
        self.assertEqual(window.shortcuts["803"], "")
        other = MainWindow(demo=True)
        try:
            self.assertEqual(other.shortcuts, window.shortcuts)
        finally:
            other.close()

    def test_failed_windows_registration_reports_error_and_restores_on_cancel(self):
        window = self.window
        window.demo = False
        window.registered_ids = tuple(windows_bindings(DEFAULT_SHORTCUTS))
        with patch("translator.gui.unregister_hotkeys") as unregister, \
                patch("translator.gui.register_hotkeys", side_effect=([800], [])) as register:
            window.open_settings()
            window.fill_shortcut_edits(dict(DEFAULT_SHORTCUTS, **{"800": "Ctrl+Shift+K"}))
            window.save_and_close_settings()
            self.assertTrue(window.settings_dialog.isVisible())
            self.assertIn("Ctrl+Shift+K", window.shortcut_error.text())
            self.assertEqual(window.shortcuts, DEFAULT_SHORTCUTS)
            window.settings_dialog.reject()
            self.assertEqual(register.call_args.args[0], windows_bindings(DEFAULT_SHORTCUTS))
            self.assertEqual([call.args[0] for call in unregister.call_args_list],
                             [(800, 801, 802, 803), (801, 802, 803)])
