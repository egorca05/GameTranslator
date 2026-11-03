import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from translator.engines import OCR, prepare_pixel_frame
from translator.workers import OCRWorker


class PixelAndCaptureTests(unittest.TestCase):
    def test_word_corrections_can_be_disabled(self):
        output=SimpleNamespace(txts=['Durin9'],scores=[.99],
                               boxes=np.array([[[0,0],[60,0],[60,20],[0,20]]],dtype=float))
        ocr=object.__new__(OCR);ocr.engine=Mock(return_value=output);ocr.pixel_engine=None
        image=np.zeros((50,100,3),dtype=np.uint8)
        self.assertEqual(ocr.read(image,corrections=True)[0].text,'During')
        self.assertEqual(ocr.read(image,corrections=False)[0].text,'Durin9')

    def test_pixel_filter_keeps_both_white_and_red_text(self):
        image = np.full((20, 60, 3), (40, 30, 50), dtype=np.uint8)
        image[5:15, 5:15] = (230, 230, 230)
        image[5:15, 30:40] = (30, 30, 220)
        mask = prepare_pixel_frame(image)
        self.assertEqual(mask.shape, (20, 60))
        self.assertEqual(mask[10, 10], 0)
        self.assertEqual(mask[10, 35], 0)
        self.assertEqual(mask[0, 0], 255)

    def test_pixel_mode_uses_processed_image_and_restores_coordinates(self):
        output = SimpleNamespace(txts=["OPTICAL DEVICE"], scores=[.99],
                                 boxes=np.array([[[15,30],[90,30],[90,60],[15,60]]], dtype=float))
        pixel_engine = Mock(return_value=output)
        ocr = object.__new__(OCR)
        ocr.engine = Mock(side_effect=AssertionError("wrong OCR mode"))
        ocr.pixel_engine = pixel_engine
        blocks = ocr.read(np.zeros((80,160,3),dtype=np.uint8), merge=False, scale=1.5, pixel=True)
        self.assertEqual(pixel_engine.call_args.args[0].ndim, 2)
        self.assertEqual((blocks[0].x,blocks[0].y,blocks[0].w,blocks[0].h), (10,20,50,20))
        self.assertEqual(blocks[0].text, "OPTICAL DEVICE")

    def test_capture_worker_stops_sampling_after_one_snapshot(self):
        frame = np.zeros((80,160,3), dtype=np.uint8)
        camera = SimpleNamespace(grab=Mock(return_value=frame), release=Mock())
        capture = SimpleNamespace(output_info=lambda: "Device[0] Output[0]: Res:(160,80) Primary:True",
                                  create=Mock(return_value=camera))
        ocr = SimpleNamespace(read=Mock(return_value=[]))
        worker = OCRWorker()
        worker.config = dict(session=7,region=(0,0,160,80),interval=.25,merge=True,
                             scale=1,pixel=True,one_shot=True)
        observations, errors = [], []
        worker.observed.connect(lambda *args: observations.append(args))
        worker.failed.connect(lambda *args: errors.append(args))
        calls = []

        def wait_for_config(predicate):
            calls.append(True)
            if len(calls)>1:
                self.assertIsNone(worker.config, "one-shot capture must enter idle state")
                worker.stopping = True
            return True

        with patch("translator.workers.create_capture",return_value=(camera,"test source")), patch("translator.workers.OCR",return_value=ocr), \
                patch.object(worker.condition,"wait_for",side_effect=wait_for_config):
            worker.run()
        self.assertEqual(errors, [])
        self.assertEqual(len(observations), 1)
        self.assertEqual(camera.grab.call_count, 1)
        self.assertTrue(ocr.read.call_args.kwargs["pixel"])
        camera.release.assert_called_once()

    def test_unchanged_source_is_not_ocr_processed_again_even_after_seconds(self):
        frame = np.zeros((80,160,3),dtype=np.uint8)
        camera = SimpleNamespace(grab=Mock(return_value=frame),release=Mock())
        ocr = SimpleNamespace(read=Mock(return_value=[]))
        worker=OCRWorker()
        worker.config=dict(session=1,region=(0,0,160,80),interval=.25,merge=True,scale=1)
        count=[]

        def observed(*args):
            count.append(args)
            if len(count)==5:
                worker.stop()

        worker.observed.connect(observed)
        clock=iter(range(0,10000,10))
        with patch("translator.workers.create_capture",return_value=(camera,"test source")), \
                patch("translator.workers.OCR",return_value=ocr), \
                patch("translator.workers.time.monotonic",side_effect=lambda:float(next(clock))), \
                patch.object(worker.condition,"wait",return_value=True):
            worker.run()
        self.assertEqual(len(count),5)
        self.assertEqual(ocr.read.call_count,1)
        self.assertGreater(count[-1][3]-count[0][3],1)
