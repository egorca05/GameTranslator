"""Capture the source window independently of the translator overlay."""
from __future__ import annotations

import logging
import re
import threading

from .windows import find_source_window, window_bounds


def crop_window_frame(frame, bounds, region):
    import cv2
    left, top, right, bottom = bounds
    x0, y0, x1, y1 = region
    if not (left <= x0 < x1 <= right and top <= y0 < y1 <= bottom):
        raise RuntimeError("Окно перемещено или область выходит за его границы. Выдели текст заново.")
    height, width = frame.shape[:2]
    sx, sy = width / max(1,right-left), height / max(1,bottom-top)
    a,b = max(0,round((x0-left)*sx)),max(0,round((y0-top)*sy))
    c,d = min(width,round((x1-left)*sx)),min(height,round((y1-top)*sy))
    cropped = frame[b:d,a:c,:3]
    if cropped.size == 0:
        raise RuntimeError("Пустая область окна. Выдели текст заново.")
    # OCR/overlay coordinates remain in physical pixels of the desktop region.
    if cropped.shape[:2] != (y1-y0,x1-x0):
        cropped = cv2.resize(cropped,(x1-x0,y1-y0),interpolation=cv2.INTER_LINEAR)
    return cropped.copy()


class WindowCapture:
    label = "окно приложения (без подложек переводчика)"

    def __init__(self, region, interval):
        from windows_capture import WindowsCapture
        self.hwnd = find_source_window(region)
        if not self.hwnd:
            raise RuntimeError("Выделенная область не находится внутри одного окна.")
        self.lock = threading.Lock()
        self.latest = None
        self.error = None
        self.closing = False
        self.capture = WindowsCapture(window_hwnd=self.hwnd,cursor_capture=False,draw_border=False,
                                      secondary_window=False,
                                      minimum_update_interval=max(50,round(interval*1000)))

        @self.capture.event
        def on_frame_arrived(frame, capture_control):
            if self.closing:
                capture_control.stop()
                return
            try:
                bounds = window_bounds(self.hwnd)
                if not bounds:
                    return
                image = crop_window_frame(frame.frame_buffer,bounds,region)
                with self.lock:
                    self.latest = image
            except Exception as exc:
                with self.lock:
                    self.error = str(exc)
                capture_control.stop()

        @self.capture.event
        def on_closed():
            if not self.closing:
                with self.lock:
                    self.error = self.error or "Окно захвата закрыто. Выдели область заново."

        self.control = self.capture.start_free_threaded()

    def grab(self, region=None, new_frame_only=False):
        if not window_bounds(self.hwnd):
            return None
        with self.lock:
            if self.error:
                raise RuntimeError(self.error)
            return None if self.latest is None else self.latest.copy()

    def release(self):
        self.closing = True
        self.control.stop()
        with self.lock:
            self.latest = None


def create_capture(config):
    if config.get("window_capture", True):
        try:
            source = WindowCapture(config["region"],config["interval"])
            return source, source.label
        except Exception:
            logging.exception("Window capture unavailable; falling back to desktop")
    import dxcam
    match = re.search(r"Device\[(\d+)\] Output\[(\d+)\]:[^\n]*Primary:True",dxcam.output_info())
    if not match:
        raise RuntimeError("Не найден основной монитор Windows.")
    source = dxcam.create(device_idx=int(match[1]),output_idx=int(match[2]),output_color="BGR",
                          backend="dxgi",processor_backend="cv2")
    return source, "экран (DXGI); для захвата окна запусти UPDATE.bat"


class FrameMemo:
    """Only run OCR when source pixels change; compare against the last OCR frame."""
    def __init__(self):
        self.profile = self.sample = self.blocks = None

    @staticmethod
    def sample_frame(frame):
        import cv2
        height,width = frame.shape[:2]
        factor = min(1,512/max(height,width))
        return cv2.resize(frame,(max(1,round(width*factor)),max(1,round(height*factor))),
                          interpolation=cv2.INTER_AREA)

    def lookup(self, frame, profile):
        import cv2
        sample = self.sample_frame(frame)
        if self.profile != profile or self.sample is None or self.sample.shape != sample.shape:
            return None,sample
        difference = cv2.absdiff(sample,self.sample)
        # Small color noise should not trigger heavy OCR. Source changes to one
        # character still affect multiple pixels; do not rely on global mean alone.
        changed = (difference.max(axis=2)>8) if difference.ndim==3 else (difference>8)
        if int(changed.sum()) <= max(3,round(changed.size*.0001)):
            return list(self.blocks),sample
        return None,sample

    def store(self, profile, sample, blocks):
        self.profile,self.sample,self.blocks = profile,sample.copy(),list(blocks)
