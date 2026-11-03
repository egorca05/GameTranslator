"""Headless GUI integration: QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests."""
import os
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from translator.core import Block, StableText
from translator.gui import MainWindow


class DisplayLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_data = os.environ.get("GAME_TRANSLATOR_DATA")
        os.environ["GAME_TRANSLATOR_DATA"] = self.temp.name
        self.window = MainWindow(demo=True)
        self.window.active = True
        self.window.session = 10
        self.window.stable = StableText(1, hold_seconds=1.0)
        self.window.overlay.region = QRect(0, 0, 700, 250)
        self.clock = 100.0

    def tearDown(self):
        self.window.close()
        self.app.processEvents()
        if self.old_data is None:
            os.environ.pop("GAME_TRANSLATOR_DATA", None)
        else:
            os.environ["GAME_TRANSLATOR_DATA"] = self.old_data
        self.temp.cleanup()

    def observe(self, text, x=20, dt=.3):
        self.clock += dt
        blocks = [Block(text, x, 20, 320, 30)] if text else []
        self.window.on_observed(10, blocks, 50, self.clock)

    def test_late_translation_cannot_replace_new_dialogue(self):
        self.observe("Old dialogue")
        old, _ = self.window.jobs.take()
        self.observe("New dialogue")
        self.assertTrue(self.window.jobs.is_current(old))
        self.assertIsNone(self.window.jobs.pending)
        self.observe("New dialogue")
        new, _ = self.window.jobs.take()
        self.window.on_translated(old, ["Старая реплика"], 100, 0)
        self.assertFalse(self.window.overlay.translations)
        self.window.on_translated(new, ["Новая реплика"], 100, 0)
        self.assertEqual(self.window.overlay.translations, ["Новая реплика"])

    def test_movement_reuses_result_and_disappearance_clears_it(self):
        self.observe("Open the door")
        token, _ = self.window.jobs.take()
        self.window.on_translated(token, ["Открой дверь"], 100, 0)
        self.observe("Open the door", x=80)
        self.assertEqual(self.window.overlay.blocks[0].x, 80)
        self.assertIsNone(self.window.jobs.pending)
        self.observe("")
        self.assertTrue(self.window.overlay.translations)
        self.observe("", dt=1.1)
        self.assertFalse(self.window.overlay.translations)
        self.window.on_translated(token, ["Поздний ответ"], 100, 0)
        self.assertFalse(self.window.overlay.translations)

    def test_dropouts_keep_layout_values_and_inflight_job(self):
        self.observe("Open the door and find the key.")
        token, _ = self.window.jobs.take()
        self.window.on_translated(token, ["Открой дверь и найди ключ."], 100, 0)
        for text in ["", "random background fragment", "Open the doer and find the key.",
                     "Open the door and find the key."]:
            self.observe(text)
            self.assertEqual(self.window.overlay.translations, ["Открой дверь и найди ключ."])
            self.assertTrue(self.window.jobs.is_current(token))
            self.assertIsNone(self.window.jobs.pending)
        self.assertEqual(self.window.blocks[0].text, "Open the door and find the key.")

    def test_persistent_minor_correction_swaps_without_blank_overlay(self):
        self.observe("Open the doer and find the key.")
        token, _ = self.window.jobs.take()
        self.window.on_translated(token, ["Прежний перевод"], 100, 0)
        for _ in range(3):
            self.observe("Open the door and find the key.")
            self.assertEqual(self.window.overlay.translations, ["Прежний перевод"])
        new, _ = self.window.jobs.take()
        self.assertNotEqual(token, new)
        self.window.on_translated(token, ["Поздний старый ответ"], 100, 0)
        self.assertEqual(self.window.overlay.translations, ["Прежний перевод"])
        self.window.on_translated(new, ["Новый перевод"], 100, 0)
        self.assertEqual(self.window.overlay.translations, ["Новый перевод"])

    def test_translation_finishes_during_one_missing_frame(self):
        self.observe("Open the door")
        token, _ = self.window.jobs.take()
        self.observe("")
        self.window.on_translated(token, ["Открой дверь"], 100, 0)
        self.assertEqual(self.window.overlay.translations, ["Открой дверь"])
        self.observe("Open the door")
        self.assertEqual(self.window.overlay.translations, ["Открой дверь"])

    def test_capture_loss_pauses_and_rejects_late_result(self):
        self.observe("Open the door")
        token, _ = self.window.jobs.take()
        self.window.last_observation = time.monotonic() - 9
        self.window.check_capture_health()
        self.assertFalse(self.window.active)
        self.window.on_translated(token, ["Поздний ответ"], 100, 0)
        self.assertFalse(self.window.overlay.translations)

    def test_one_shot_ignores_background_changes_and_retains_translation(self):
        self.window.one_shot = True
        self.observe("OPTICAL DEVICE THAT FOCUSES LIGHT")
        token, texts = self.window.jobs.take()
        self.assertTrue(self.window.shot_received)
        self.observe("random moving object", dt=4)
        self.observe("", dt=4)
        self.assertTrue(self.window.jobs.is_current(token))
        self.assertIsNone(self.window.jobs.pending)
        self.window.on_translated(token, ["Оптическое устройство, фокусирующее свет"], 300, 0)
        self.window.last_observation = time.monotonic()-60
        self.window.check_capture_health()
        self.assertTrue(self.window.active)
        self.assertEqual(self.window.overlay.translations, ["Оптическое устройство, фокусирующее свет"])
        self.window.pause()
        self.assertFalse(self.window.overlay.translations)

    def test_one_shot_empty_image_reports_no_text_and_stops(self):
        self.window.one_shot = True
        self.observe("")
        self.assertFalse(self.window.active)
        self.assertIsNone(self.window.jobs.pending)
        self.assertIn("Текст не найден", self.window.status_label.text())

    def test_large_pixel_snapshot_gets_time_to_finish_ocr(self):
        self.window.one_shot = True
        self.window.last_observation = time.monotonic()-10
        self.window.check_capture_health()
        self.assertTrue(self.window.active)
        self.window.last_observation = time.monotonic()-31
        self.window.check_capture_health()
        self.assertFalse(self.window.active)

    def test_partial_translation_appears_before_whole_page_is_ready(self):
        blocks = [Block("First paragraph",20,20,300,40),Block("Second paragraph",20,100,300,40)]
        self.window.on_observed(10,blocks,50,self.clock)
        token,_ = self.window.jobs.take()
        self.window.on_translation_stage(token,1,2)
        self.assertIn("1/2",self.window.overlay.status_message)
        self.window.on_partial(token,["Первый абзац"],100,0)
        self.assertEqual(self.window.overlay.translations,["Первый абзац"])
        self.assertEqual(self.window.values,["Первый абзац"])
        self.assertTrue(self.window.overlay.writer.running)
        self.window.on_partial(token,["Первый абзац","Второй абзац"],200,0)
        self.window.on_translated(token,["Первый абзац","Второй абзац"],200,0)
        self.assertEqual(self.window.overlay.translations,["Первый абзац","Второй абзац"])
        self.assertEqual(self.window.overlay.status_message,"")

    def test_late_progress_and_animation_cannot_reappear_after_pause(self):
        self.observe("Open the door")
        token,_ = self.window.jobs.take()
        self.window.on_partial(token,["Открой дверь"],100,0)
        self.assertTrue(self.window.overlay.writer.running)
        self.window.pause()
        self.window.on_translation_stage(token,1,1)
        self.window.on_partial(token,["Старый ответ"],100,0)
        self.window.overlay.animate()
        self.assertEqual(self.window.overlay.translations,[])
        self.assertEqual(self.window.overlay.status_message,"")
        self.assertFalse(self.window.overlay.animation_timer.isActive())

    def test_minor_correction_retains_unfinished_tail_until_its_block_is_ready(self):
        old = [Block("Open the doer and find the key.",20,20,300,40),
               Block("The bridge has collapsed.",20,100,300,40)]
        self.window.on_observed(10,old,50,self.clock)
        token,_ = self.window.jobs.take()
        self.window.on_translated(token,["Первый прежний","Второй прежний"],100,0)
        new = [Block("Open the door and find the key.",20,20,300,40),old[1]]
        for _ in range(3):
            self.clock += .3
            self.window.on_observed(10,new,50,self.clock)
        token,_ = self.window.jobs.take()
        self.window.on_partial(token,["Первый новый"],100,0)
        self.assertEqual(self.window.overlay.translations,["Первый новый","Второй прежний"])
        self.window.on_translated(token,["Первый новый","Второй новый"],200,0)
        self.assertEqual(self.window.overlay.translations,["Первый новый","Второй новый"])

    def test_manual_key_toggles_capture_then_hides_and_cancels_pending(self):
        w=self.window
        w.active=False;w.demo=False;w.region=QRect(10,10,200,100)
        w.ocr_worker=SimpleNamespace(configure=Mock(),stop=Mock(),isRunning=lambda:False)
        with patch('translator.gui.primary_size',return_value=(800,800)), \
                patch('translator.gui.exclude_from_capture',return_value=True):
            w.translate_once()
            self.assertTrue(w.active and w.one_shot)
            self.assertEqual(w.mode.currentData(),'manual')
            session=w.session
            w.translate_once()
            self.assertFalse(w.active)
            self.assertGreater(w.session,session)
            self.assertFalse(w.overlay.isVisible())

    def test_auto_key_selects_auto_and_keeps_manual_available(self):
        w=self.window;w.active=False
        with patch.object(w,'begin_capture') as begin:
            w.toggle_auto()
            self.assertEqual(w.mode.currentData(),'auto')
            begin.assert_called_once_with(one_shot=False)
        w.active=True;w.one_shot=False
        w.toggle_auto()
        self.assertFalse(w.active)
        with patch.object(w,'begin_capture') as begin:
            w.translate_once()
            self.assertEqual(w.mode.currentData(),'manual')
            begin.assert_called_once_with(one_shot=True)

    def test_opacity_changes_immediately_and_is_clamped(self):
        w=self.window
        w.opacity.setValue(35)
        self.assertEqual(w.opacity_label.text(),'35%')
        self.assertAlmostEqual(w.overlay.background_opacity,.35)
        w.opacity.setValue(0)
        self.assertEqual(w.overlay.background_opacity,0)
        w.opacity.setValue(100)
        self.assertEqual(w.overlay.background_opacity,1)

    def test_opacity_affects_background_pixels_but_not_text_alpha(self):
        o=self.window.overlay
        o.region=QRect(0,0,500,200)
        o.set_typing(False,180)
        o.set_content([Block('Hello',20,20,300,80)],['Привет'])
        o.set_opacity(50)
        o.show();self.app.processEvents()
        image=o.grab().toImage()
        self.assertEqual(image.pixelColor(200,80).alpha(),128)
        self.assertEqual(max(image.pixelColor(x,y).alpha() for x in range(20,100) for y in range(20,45)),255)
        o.set_opacity(0);self.app.processEvents()
        self.assertEqual(o.grab().toImage().pixelColor(200,80).alpha(),0)
