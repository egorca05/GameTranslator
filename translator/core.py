from __future__ import annotations

import hashlib
import re
import threading
import time
from dataclasses import dataclass
from difflib import SequenceMatcher


def normalize(text: str) -> str:
    return " ".join(text.split())


@dataclass(frozen=True)
class Block:
    text: str
    x: int
    y: int
    w: int
    h: int


def group_lines(lines: list[Block], enabled: bool = True) -> list[Block]:
    """Join nearby wrapped dialogue lines, but never across menu columns."""
    groups: list[list[Block]] = []
    for line in sorted(lines, key=lambda b: (b.y, b.x)):
        if not enabled:
            groups.append([line])
            continue
        best = None
        best_gap = float("inf")
        for group in groups:
            prev = group[-1]
            gap = line.y - (prev.y + prev.h)
            overlap = max(0, min(line.x + line.w, prev.x + prev.w) - max(line.x, prev.x))
            same_size = max(prev.h, line.h) / max(1, min(prev.h, line.h)) < 1.5
            # A menu's row spacing is usually greater than wrapped text spacing.
            if (same_size and -0.15 * prev.h <= gap <= 0.6 * max(prev.h, line.h)
                    and overlap / max(1, min(prev.w, line.w)) >= 0.5
                    and gap < best_gap):
                best, best_gap = group, gap
        if best is None:
            groups.append([line])
        else:
            best.append(line)
    result = []
    for group in groups:
        x, y = min(b.x for b in group), min(b.y for b in group)
        right, bottom = max(b.x + b.w for b in group), max(b.y + b.h for b in group)
        result.append(Block(normalize(" ".join(b.text for b in group)), x, y, right-x, bottom-y))
    return result


def text_signature(blocks: list[Block]) -> tuple[str, ...]:
    return tuple(normalize(b.text) for b in blocks)


def cache_key(text: str, model_id: str, beam: int) -> str:
    return hashlib.sha256(f"{model_id}|beam={beam}|{normalize(text)}".encode()).hexdigest()


def has_english(text: str) -> bool:
    return bool(re.search(r"[A-Za-z]", text))


_G_WORDS = {
    "during", "loading", "saving", "waiting", "warning", "missing", "running",
    "holding", "opening", "something", "nothing", "anything", "everything",
    "getting", "taking", "looking", "going", "fighting", "game", "games",
    "get", "give", "again", "begin", "beginning", "stage", "damage", "danger",
    "gold", "gate", "glass", "light", "image", "regular", "high", "upgrade",
    "upgrades", "upgrading", "upgraded",
}


def repair_game_ocr(text):
    """Repair a 9-shaped G only when the whole token is a known English word.

    Pure numbers, mixed item identifiers and unknown words are left untouched.
    This is a finite optional word rule, not a general replacement of digits.
    """
    def repair(match):
        token = match.group()
        candidate = token.lower().replace("9", "g")
        if "9" not in token or candidate not in _G_WORDS:
            return token
        replacement = "G" if token.isupper() else "g"
        return token.replace("9", replacement)
    return re.sub(r"(?<![A-Za-z0-9_])[A-Za-z0-9]+(?![A-Za-z0-9_])",repair,text)


class LatestJob:
    """One pending job; newer OCR observations invalidate in-flight work."""

    def __init__(self):
        self.condition = threading.Condition()
        self.current = None
        self.pending = None
        self.closed = False

    def invalidate(self, token):
        with self.condition:
            self.current = token
            self.pending = None
            self.condition.notify_all()

    def put(self, token, payload):
        with self.condition:
            if not self.closed and token == self.current:
                self.pending = (token, payload)
                self.condition.notify_all()

    def take(self):
        with self.condition:
            self.condition.wait_for(lambda: self.closed or self.pending is not None)
            if self.closed:
                return None
            job, self.pending = self.pending, None
            return job

    def is_current(self, token):
        with self.condition:
            return not self.closed and token == self.current

    def close(self):
        with self.condition:
            self.closed = True
            self.pending = None
            self.condition.notify_all()


def reading_key(signature):
    return tuple(normalize(t).casefold().replace("’", "'") for t in signature)


def similar_reading(left, right):
    """Permit tiny OCR substitutions, not missing blocks, numbers or negation changes.

    This only controls display hysteresis. A consistently different reading is
    still committed after several observations, even when it is very similar.
    """
    a, b = reading_key(left), reading_key(right)
    if len(a) != len(b):
        return False
    negation = {"no", "not", "never", "cannot", "can't", "don't", "doesn't", "didn't",
                "isn't", "aren't", "wasn't", "weren't", "won't", "wouldn't", "shouldn't",
                "couldn't", "without"}
    for old, new in zip(a, b):
        if old == new:
            continue
        if min(len(old), len(new)) < 18:
            return False
        if re.findall(r"\d+(?:[.,]\d+)?", old) != re.findall(r"\d+(?:[.,]\d+)?", new):
            return False
        if (set(re.findall(r"[a-z']+", old)) & negation) != (set(re.findall(r"[a-z']+", new)) & negation):
            return False
        matcher = SequenceMatcher(None, old, new, autojunk=False)
        edits = sum(max(i2-i1, j2-j1) for op, i1, i2, j1, j2 in matcher.get_opcodes() if op != "equal")
        if matcher.ratio() < .94 or edits > (1 if min(len(old), len(new)) < 40 else 2):
            return False
    return True


class StableText:
    """Separate the accepted text from noisy observations on animated backgrounds.

    One missed frame cannot clear a translation or cancel its job. Meaningfully
    new text needs two consistent observations; disappearance needs multiple
    observations spanning hold_seconds. Minor edits must repeat exactly three
    times before replacing the accepted reading, so jitter cannot starve a job.
    """

    def __init__(self, confirmations=2, hold_seconds=2.0, settle_seconds=.20):
        self.confirmations = max(1, confirmations)
        self.hold_seconds = max(.1, hold_seconds)
        self.settle_seconds = max(0, settle_seconds)
        self.signature = ()
        self.generation = 0
        self.accepted_at = 0.0
        self.keep_display = False
        self._reset_pending()

    def _reset_pending(self):
        self._anchor = self._last = None
        self._count = self._exact_count = 0
        self._candidate_at = None
        self._unmatched_at = None
        self._unmatched_count = 0

    def _commit(self, signature, started_at):
        self.keep_display = bool(signature and self.signature and similar_reading(self.signature, signature))
        self.signature = signature
        self.accepted_at = started_at
        self.generation += 1
        self._reset_pending()
        return True, bool(signature), self.generation

    def observe(self, signature, now=None):
        now = time.monotonic() if now is None else now
        signature = tuple(normalize(t) for t in signature)
        if reading_key(signature) == reading_key(self.signature):
            self._reset_pending()
            return False, False, self.generation

        close = bool(signature and self.signature and similar_reading(self.signature, signature))
        if self.signature and not close:
            if self._unmatched_at is None:
                self._unmatched_at = now
            self._unmatched_count += 1
        else:
            self._unmatched_at, self._unmatched_count = None, 0

        if signature:
            if self._anchor is not None and similar_reading(self._anchor, signature):
                self._count += 1
                self._exact_count = self._exact_count + 1 if reading_key(self._last) == reading_key(signature) else 1
            else:
                self._anchor, self._candidate_at = signature, now
                self._count = self._exact_count = 1
            self._last = signature
            required = self.confirmations if not self.signature else max(2, self.confirmations)
            count = self._count
            if close:
                required, count = max(3, required), self._exact_count
            settle = 0.0 if not self.signature and required == 1 else self.settle_seconds
            # A line/paragraph can be partially occluded by animated scenery.
            # Treat a strict substring as a dropout until the hold period elapses.
            old_text, new_text = " ".join(reading_key(self.signature)), " ".join(reading_key(signature))
            if self.signature and len(new_text) >= 8 and new_text != old_text and new_text in old_text:
                settle = max(settle, self.hold_seconds)
            if count >= required and now-self._candidate_at >= settle:
                return self._commit(signature, self._candidate_at)
        else:
            self._anchor = self._last = None
            self._count = self._exact_count = 0
            self._candidate_at = None

        # A changed scene can produce random English-like fragments rather than
        # a clean empty result. Do not retain the old dialogue indefinitely.
        if (self.signature and self._unmatched_count >= 2
                and now-self._unmatched_at >= self.hold_seconds):
            return self._commit((), self._unmatched_at)
        return False, False, self.generation
