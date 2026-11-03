import tempfile
import unittest
import zipfile
from pathlib import Path

from translator.core import Block, LatestJob, StableText, cache_key, group_lines, similar_reading, repair_game_ocr
from translator.model import safe_extract


class PipelineTests(unittest.TestCase):
    def test_pixel_font_g_repairs_words_and_preserves_case(self):
        self.assertEqual(repair_game_ocr("Durin9 the 9AME: LOADIN9, li9ht, up9radin9."),
                         "During the GAME: LOADING, light, upgrading.")

    def test_pixel_font_repairs_do_not_change_numbers_or_unknown_codes(self):
        text="9 99 9/10 9.5 X9 G9 Stage9 ID_Durin9 9xyz"
        self.assertEqual(repair_game_ocr(text),text)

    def test_latest_pending_replaces_old_and_invalidates_inflight(self):
        jobs = LatestJob()
        jobs.invalidate((1, 1))
        jobs.put((1, 1), ["old"])
        token, _ = jobs.take()
        jobs.invalidate((1, 2))
        jobs.put((1, 2), ["new"])
        self.assertFalse(jobs.is_current(token))
        self.assertEqual(jobs.take(), ((1, 2), ["new"]))
        jobs.put((1, 1), ["late old"])
        self.assertIsNone(jobs.pending)
        jobs.close()
        self.assertIsNone(jobs.take())

    def test_typewriter_waits_then_empty_removes_old_result(self):
        s = StableText(2, hold_seconds=1)
        self.assertEqual(s.observe(("O",), now=0), (False, False, 0))
        self.assertEqual(s.observe(("Open",), now=.3), (False, False, 0))
        self.assertEqual(s.observe(("Open",), now=.6), (True, True, 1))
        self.assertEqual(s.observe(("Open",), now=.9), (False, False, 1))
        self.assertEqual(s.observe((), now=1.0), (False, False, 1))
        self.assertEqual(s.observe((), now=2.1), (True, False, 2))

    def test_one_bad_frame_cannot_cancel_a_valid_job(self):
        s = StableText(1, hold_seconds=1)
        self.assertEqual(s.observe(("Open the door",), now=0), (True, True, 1))
        for bad in [(), ("random background object",)]:
            self.assertEqual(s.observe(bad, now=.3), (False, False, 1))
            self.assertEqual(s.observe(("Open the door",), now=.6), (False, False, 1))
        self.assertEqual(s.signature, ("Open the door",))

    def test_ocr_typos_do_not_starve_but_persistent_edits_are_committed(self):
        s = StableText(1)
        original = ("Open the door and find the key.",)
        typo = ("Open the d0or and find the key.",)
        # Changes to digits are deliberately not considered equivalent.
        self.assertFalse(similar_reading(original, typo))
        typo = ("Open the doer and find the key.",)
        self.assertTrue(similar_reading(original, typo))
        s.observe(original, now=0)
        for i, text in enumerate([typo, original, typo, original, typo, original], 1):
            self.assertEqual(s.observe(text, now=i*.3), (False, False, 1))
        for t in [2.1, 2.4]:
            self.assertEqual(s.observe(typo, now=t), (False, False, 1))
        self.assertEqual(s.observe(typo, now=2.7), (True, True, 2))
        self.assertTrue(s.keep_display)

    def test_short_answers_numbers_and_negations_remain_distinct(self):
        for old, new in [("Yes", "No"), ("Collect 10 coins near the gate.", "Collect 11 coins near the gate."),
                         ("You can open the front door now.", "You cannot open the front door now.")]:
            with self.subTest(old=old):
                self.assertFalse(similar_reading((old,), (new,)))
                s = StableText(1)
                s.observe((old,), now=0)
                self.assertEqual(s.observe((new,), now=.3), (False, False, 1))
                self.assertEqual(s.observe((new,), now=.6), (True, True, 2))
                self.assertFalse(s.keep_display)

    def test_partial_line_loss_uses_hold_period(self):
        s = StableText(1, hold_seconds=1)
        full = ("Open the front door and find the key.",)
        partial = ("Open the front door",)
        s.observe(full, now=0)
        self.assertEqual(s.observe(partial, now=.2), (False, False, 1))
        self.assertEqual(s.observe(partial, now=.5), (False, False, 1))
        self.assertEqual(s.observe(full, now=.8), (False, False, 1))
        s.observe(partial, now=1.0)
        self.assertEqual(s.observe(partial, now=2.1), (True, True, 2))

    def test_random_scene_fragments_cannot_keep_old_dialogue_forever(self):
        s = StableText(1, hold_seconds=1)
        s.observe(("Open the front door",), now=0)
        s.observe(("random tree",), now=.1)
        s.observe(("different sky",), now=.6)
        self.assertEqual(s.observe(("water object",), now=1.2), (True, False, 2))
        self.assertEqual(s.signature, ())

    def test_initial_near_identical_readings_can_confirm_one_another(self):
        s = StableText(2)
        s.observe(("Open the doer and find the key.",), now=0)
        self.assertEqual(s.observe(("Open the door and find the key.",), now=.3), (True, True, 1))
        self.assertEqual(s.signature, ("Open the door and find the key.",))

    def test_wrapped_dialogue_merges_but_columns_do_not(self):
        blocks = [Block("Open the door", 20, 20, 170, 22),
                  Block("and find the key.", 20, 47, 190, 22),
                  Block("Inventory", 400, 47, 110, 22)]
        grouped = group_lines(blocks)
        self.assertEqual(len(grouped), 2)
        self.assertEqual(grouped[0].text, "Open the door and find the key.")
        self.assertEqual(grouped[0].h, 49)
        self.assertEqual(len(group_lines(blocks, False)), 3)

    def test_cache_respects_punctuation_case_and_model(self):
        self.assertEqual(cache_key("Open  door", "a", 1), cache_key("Open door", "a", 1))
        for text, model, beam in [("Open door?", "a", 1), ("Open door", "b", 1),
                                  ("Open door", "a", 2), ("open door", "a", 1)]:
            self.assertNotEqual(cache_key("Open door", "a", 1), cache_key(text, model, beam))

    def test_archive_rejects_path_traversal_before_extraction(self):
        for unsafe in ("../escape", "/escape", "C:/escape", "model\\escape"):
            with self.subTest(path=unsafe), tempfile.TemporaryDirectory() as tmp:
                p = Path(tmp)
                with zipfile.ZipFile(p / "model.zip", "w") as z:
                    z.writestr("safe.txt", "fine")
                    z.writestr(unsafe, "bad")
                with self.assertRaises(ValueError):
                    safe_extract(p / "model.zip", p / "out")
                self.assertFalse((p / "out" / "safe.txt").exists())


if __name__ == "__main__":
    unittest.main()
