import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from translator.capture import FrameMemo, WindowCapture, crop_window_frame


class FrameMemoTests(unittest.TestCase):
    def test_static_frame_reuses_blocks_but_text_pixels_force_ocr(self):
        memo=FrameMemo()
        image=np.zeros((100,200,3),dtype=np.uint8)
        blocks=["known text"]
        cached,sample=memo.lookup(image,('region',False))
        self.assertIsNone(cached)
        memo.store(('region',False),sample,blocks)
        self.assertEqual(memo.lookup(image,('region',False))[0],blocks)
        changed=image.copy();changed[30:40,40:50]=255
        self.assertIsNone(memo.lookup(changed,('region',False))[0])
        self.assertIsNone(memo.lookup(image,('region',True))[0])

    def test_gradual_change_compares_against_last_ocr_not_last_poll(self):
        memo=FrameMemo();image=np.zeros((50,100,3),dtype=np.uint8)
        _,sample=memo.lookup(image,'key');memo.store('key',sample,[])
        self.assertEqual(memo.lookup(image+5,'key')[0],[])
        self.assertIsNone(memo.lookup(image+10,'key')[0])


class WindowCaptureTests(unittest.TestCase):
    def test_crop_maps_window_pixels_to_desktop_region(self):
        image=np.zeros((100,200,4),dtype=np.uint8)
        image[20:40,30:70,:3]=(10,20,30)
        cropped=crop_window_frame(image,(100,50,300,150),(130,70,170,90))
        self.assertEqual(cropped.shape,(20,40,3))
        self.assertTrue((cropped==np.array([10,20,30])).all())
        with self.assertRaises(RuntimeError):
            crop_window_frame(image,(100,50,300,150),(90,70,170,90))

    def test_capture_targets_source_hwnd_and_copies_callback_buffer(self):
        handlers={}
        control=SimpleNamespace(stop=Mock())
        capture=SimpleNamespace(start_free_threaded=Mock(return_value=control))
        def event(fn):
            handlers[fn.__name__]=fn
            return fn
        capture.event=event
        factory=Mock(return_value=capture)
        with patch.dict(sys.modules,{'windows_capture':SimpleNamespace(WindowsCapture=factory)}), \
                patch('translator.capture.find_source_window',return_value=123), \
                patch('translator.capture.window_bounds',return_value=(0,0,100,100)):
            source=WindowCapture((10,10,60,40),.25)
            self.assertEqual(factory.call_args.kwargs['window_hwnd'],123)
            self.assertFalse(factory.call_args.kwargs['secondary_window'])
            raw=np.full((100,100,4),200,dtype=np.uint8)
            handlers['on_frame_arrived'](SimpleNamespace(frame_buffer=raw),SimpleNamespace(stop=Mock()))
            raw[:]=0
            self.assertTrue((source.grab()==200).all())
            source.release()
        control.stop.assert_called_once()
