"""Display-only typewriter animation; inference results stay complete and immutable."""
from __future__ import annotations

import time


class Typewriter:
    def __init__(self, enabled=True, speed=180):
        self.enabled = enabled
        self.speed = max(1, speed)
        self.targets = []
        self.visible = []
        self.offsets = []
        self.started = []

    @property
    def running(self):
        return any(n < len(t) for n, t in zip(self.visible, self.targets))

    def clear(self):
        self.targets, self.visible, self.offsets, self.started = [], [], [], []

    def configure(self, enabled, speed, now=None):
        now = time.monotonic() if now is None else now
        self.advance(now)
        self.enabled, self.speed = bool(enabled), max(1, speed)
        if not enabled:
            self.visible = [len(t) for t in self.targets]
        self.offsets = list(self.visible)
        self.started = [now] * len(self.targets)

    def set_targets(self, targets, now=None):
        now = time.monotonic() if now is None else now
        self.advance(now)
        targets = list(targets)
        visible, offsets, started = [], [], []
        for i, text in enumerate(targets):
            if i < len(self.targets) and text == self.targets[i]:
                visible.append(self.visible[i])
                offsets.append(self.offsets[i])
                started.append(self.started[i])
                continue
            prefix = 0
            if i < len(self.targets):
                for a, b in zip(self.targets[i], text):
                    if a != b or prefix >= self.visible[i]:
                        break
                    prefix += 1
            initial = min(len(text), max(1, prefix)) if self.enabled else len(text)
            visible.append(initial)
            offsets.append(initial)
            started.append(now)
        self.targets, self.visible = targets, visible
        self.offsets, self.started = offsets, started

    def advance(self, now=None):
        now = time.monotonic() if now is None else now
        for i, text in enumerate(self.targets):
            self.visible[i] = min(len(text), self.offsets[i] + int(max(0, now-self.started[i])*self.speed))


def utf16_length(text):
    """Qt text positions count UTF-16 units; Python indexes Unicode code points."""
    return len(text.encode("utf-16-le")) // 2
