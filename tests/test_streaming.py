import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from translator.core import LatestJob
from translator.workers import TranslationWorker
from translator import windows


class ProgressiveTranslationTests(unittest.TestCase):
    def test_first_block_is_delivered_before_next_block_is_computed(self):
        jobs = LatestJob()
        token = (1,1)
        jobs.invalidate(token)
        jobs.put(token, ["first", "second"])
        events = []
        worker = TranslationWorker(jobs)
        worker.translating.connect(lambda *args: events.append(("stage",args)))
        worker.partial.connect(lambda *args: events.append(("partial",args)))
        worker.failed.connect(lambda *args: events.append(("error",args)))

        def completed(*args):
            events.append(("completed",args))
            jobs.close()

        worker.completed.connect(completed)

        def translate(text):
            if text == "second":
                self.assertTrue(any(name=="partial" and args[1]==["Первый"] for name,args in events))
                self.assertFalse(any(name=="completed" for name,args in events))
            return {"Continue":"Продолжить", "first":"Первый", "second":"Второй"}[text],False

        engine = SimpleNamespace(translate=translate,close=Mock())
        with patch("translator.workers.LocalTranslator",return_value=engine):
            worker.run()
        partial = [args[1] for name,args in events if name=="partial"]
        self.assertEqual(partial, [["Первый"],["Первый","Второй"]])
        self.assertEqual([args[1] for name,args in events if name=="completed"], [["Первый","Второй"]])
        self.assertFalse(any(name=="error" for name,args in events))
        engine.close.assert_called_once()

    def test_cancellation_stops_progress_after_the_first_block(self):
        jobs = LatestJob()
        token = (1,1)
        jobs.invalidate(token)
        jobs.put(token, ["first", "second"])
        worker = TranslationWorker(jobs)
        results, complete = [],[]

        def partial(*args):
            results.append(args[1])
            jobs.close()

        worker.partial.connect(partial)
        worker.completed.connect(lambda *args: complete.append(args))
        translate = Mock(side_effect=lambda text:(text.upper(),False))
        engine = SimpleNamespace(translate=translate,close=Mock())
        with patch("translator.workers.LocalTranslator",return_value=engine):
            worker.run()
        self.assertEqual(results,[["FIRST"]])
        self.assertEqual(complete,[])
        self.assertNotIn("second",[c.args[0] for c in translate.call_args_list])


class ShortcutTests(unittest.TestCase):
    def test_shortcuts_register_ctrl_and_never_alt(self):
        user32 = SimpleNamespace(RegisterHotKey=Mock(return_value=True),UnregisterHotKey=Mock())
        with patch.object(windows.os,"name","nt"), \
                patch.object(windows.ctypes,"windll",SimpleNamespace(user32=user32),create=True):
            self.assertEqual(windows.register_hotkeys(),[])
            windows.unregister_hotkeys()
        self.assertEqual(len(user32.RegisterHotKey.call_args_list),4)
        self.assertEqual([c.args[3] for c in user32.RegisterHotKey.call_args_list],[0x76,0x77,0x78,0x79])
        for call in user32.RegisterHotKey.call_args_list:
            self.assertTrue(call.args[2] & 0x0002)
            self.assertFalse(call.args[2] & 0x0001)
