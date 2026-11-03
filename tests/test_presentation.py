import unittest

from translator.presentation import Typewriter, utf16_length


class TypewriterTests(unittest.TestCase):
    def test_text_is_revealed_using_elapsed_time(self):
        writer = Typewriter(speed=10)
        writer.set_targets(["Привет, мир!"], now=0)
        self.assertEqual(writer.visible, [1])
        writer.advance(now=.5)
        self.assertEqual(writer.visible, [6])
        self.assertTrue(writer.running)
        writer.advance(now=10)
        self.assertEqual(writer.visible, [len("Привет, мир!")])
        self.assertFalse(writer.running)

    def test_appending_a_block_and_final_result_do_not_restart_typing(self):
        writer = Typewriter(speed=10)
        first = "Первый переведённый абзац."
        writer.set_targets([first], now=0)
        writer.advance(now=.5)
        writer.set_targets([first, "Второй абзац"], now=.5)
        self.assertEqual(writer.visible, [6,1])
        writer.advance(now=.8)
        counts = list(writer.visible)
        writer.set_targets([first, "Второй абзац"], now=.8)
        self.assertEqual(writer.visible, counts)

    def test_disabling_effect_finishes_immediately_and_clearing_stops(self):
        writer = Typewriter(speed=10)
        writer.set_targets(["Длинная реплика"], now=0)
        writer.configure(False, 100, now=.2)
        self.assertFalse(writer.running)
        self.assertEqual(writer.visible, [len("Длинная реплика")])
        writer.clear()
        writer.advance(now=30)
        self.assertEqual(writer.targets, [])
        self.assertFalse(writer.running)

    def test_qt_indices_handle_emoji_and_cyrillic(self):
        self.assertEqual(utf16_length("А😀Б"), 4)
        self.assertEqual(utf16_length("Привет"), 6)
