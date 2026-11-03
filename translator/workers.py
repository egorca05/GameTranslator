from __future__ import annotations

import logging
import threading
import time

from PySide6.QtCore import QThread, Signal

from .engines import LocalTranslator, OCR
from .capture import FrameMemo, create_capture
from .model import MODEL_ID, data_dir


class OCRWorker(QThread):
    observed = Signal(int, object, float, float)
    status = Signal(str)
    failed = Signal(int, str)
    source_ready = Signal(int, str)

    def __init__(self):
        super().__init__()
        self.condition = threading.Condition()
        self.config = None
        self.stopping = False

    def configure(self, config):
        with self.condition:
            self.config = config
            self.condition.notify_all()

    def stop(self):
        with self.condition:
            self.stopping = True
            self.condition.notify_all()

    def run(self):
        camera = None
        try:
            self.status.emit("Загрузка распознавания…")
            ocr = OCR()
            last_session = None
            memo = FrameMemo()
            self.status.emit("Распознавание готово.")
            while True:
                with self.condition:
                    if self.config is None and camera is not None:
                        camera.release()
                        camera = None
                    self.condition.wait_for(lambda: self.stopping or self.config is not None)
                    if self.stopping:
                        break
                    config = self.config.copy()
                session = config["session"]
                if session != last_session or camera is None:
                    if camera is not None:
                        camera.release()
                        camera = None
                    camera,label = create_capture(config)
                    self.source_ready.emit(session,label)
                    last_session = session
                started = time.monotonic()
                try:
                    frame = camera.grab(region=config["region"], new_frame_only=False)
                    if frame is not None:
                        profile = (config["region"],config["merge"],config["scale"],config.get("pixel",False),
                                   config.get("ocr_fixes",True))
                        blocks,sample = memo.lookup(frame,profile)
                        ms = 0.0
                        if blocks is None:
                            t = time.monotonic()
                            blocks = ocr.read(frame, merge=config["merge"], scale=config["scale"],
                                              pixel=config.get("pixel",False),corrections=config.get("ocr_fixes",True))
                            ms = (time.monotonic() - t) * 1000
                            memo.store(profile,sample,blocks)
                        self.observed.emit(session, blocks, ms, started)
                        if config.get("one_shot", False):
                            # One immutable observation: background animation must
                            # not invalidate a long menu translation in progress.
                            with self.condition:
                                if self.config and self.config["session"] == session:
                                    self.config = None
                except Exception as exc:
                    logging.exception("Capture/OCR failed")
                    self.failed.emit(session, str(exc))
                    with self.condition:
                        if self.config and self.config["session"] == session:
                            self.config = None
                with self.condition:
                    if not self.stopping and self.config == config:
                        self.condition.wait(timeout=max(.02, config["interval"] - (time.monotonic()-started)))
        except Exception as exc:
            logging.exception("OCR worker failed")
            self.failed.emit(-1, str(exc))
        finally:
            if camera is not None:
                camera.release()


class TranslationWorker(QThread):
    translating = Signal(object, int, int)
    partial = Signal(object, object, float, int)
    completed = Signal(object, object, float, int)
    status = Signal(str)
    failed = Signal(object, str)
    ready = Signal()

    def __init__(self, jobs):
        super().__init__()
        self.jobs = jobs

    def run(self):
        engine = None
        try:
            self.status.emit("Загрузка модели перевода…")
            engine = LocalTranslator(data_dir() / "models" / MODEL_ID)
            # Warm up outside the first game request.
            engine.translate("Continue")
            self.ready.emit()
            self.status.emit("Локальный перевод готов.")
            while (job := self.jobs.take()) is not None:
                token, texts = job
                t, translated, hits = time.monotonic(), [], 0
                try:
                    for index, text in enumerate(texts):
                        if not self.jobs.is_current(token):
                            break
                        self.translating.emit(token, index+1, len(texts))
                        value, cached = engine.translate(text)
                        if not self.jobs.is_current(token):
                            break
                        translated.append(value)
                        hits += int(cached)
                        self.partial.emit(token, list(translated), (time.monotonic()-t)*1000, hits)
                    if self.jobs.is_current(token) and len(translated) == len(texts):
                        self.completed.emit(token, translated, (time.monotonic()-t)*1000, hits)
                except Exception as exc:
                    logging.exception("Translation failed")
                    self.failed.emit(token, str(exc))
        except Exception as exc:
            logging.exception("Translation initialization failed")
            self.failed.emit(None, str(exc))
        finally:
            if engine is not None:
                engine.close()
