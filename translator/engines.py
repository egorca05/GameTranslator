from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .core import Block, cache_key, group_lines, has_english, normalize, repair_game_ocr
from .model import MODEL_ID, data_dir, validate_model


def prepare_pixel_frame(frame):
    """Remove CRT color fringes without dropping red/yellow text as luma can."""
    import cv2
    channel = frame.max(axis=2) if frame.ndim == 3 else frame
    _, mask = cv2.threshold(channel, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    return 255-mask


class OCR:
    def __init__(self, *, local_models=None):
        self.engine = self._make_engine(960, local_models)
        self.local_models = local_models
        self.pixel_engine = None

    @staticmethod
    def _make_engine(limit, local_models=None):
        from rapidocr import RapidOCR
        params = {
            "Global.use_cls": False,
            "Global.text_score": 0.60,
            "Global.log_level": "warning",
            "EngineConfig.onnxruntime.intra_op_num_threads": 2,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            "Det.limit_side_len": limit,
            "Det.limit_type": "max",
        }
        if local_models is not None:
            detection, recognition = local_models
            params.update({"Det.model_path": str(detection), "Rec.model_path": str(recognition)})
        return RapidOCR(params=params)

    def read(self, frame, merge=True, scale=1.0, pixel=False):
        import cv2
        if scale != 1:
            frame = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        engine = self.engine
        if pixel:
            frame = prepare_pixel_frame(frame)
            if self.pixel_engine is None:
                self.pixel_engine = self._make_engine(1600, self.local_models)
            engine = self.pixel_engine
        result = engine(frame)
        if result.txts is None or result.boxes is None:
            return []
        blocks = []
        for box, text, score in zip(result.boxes, result.txts, result.scores):
            text = repair_game_ocr(normalize(text))
            if score < .60 or not has_english(text):
                continue
            x0, y0 = box.min(axis=0) / scale
            x1, y1 = box.max(axis=0) / scale
            blocks.append(Block(text, int(x0), int(y0), max(1, int(x1-x0)), max(1, int(y1-y0))))
        return group_lines(blocks, enabled=merge)


class LocalTranslator:
    def __init__(self, model: Path, beam=1):
        import ctranslate2
        import sentencepiece as spm
        meta = validate_model(model)
        self.prefix = meta.get("target_prefix", "")
        self.beam = beam
        self.model = ctranslate2.Translator(str(model / "model"), device="cpu", compute_type="int8",
                                          intra_threads=4, inter_threads=1)
        self.tokenizer = spm.SentencePieceProcessor(model_file=str(model / "sentencepiece.model"))
        self.cache = sqlite3.connect(data_dir() / "translations.sqlite3")
        self.cache.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self.cache.commit()

    def translate(self, text):
        text = normalize(text)
        key = cache_key(text, MODEL_ID, self.beam)
        row = self.cache.execute("SELECT value FROM cache WHERE key=?", (key,)).fetchone()
        if row:
            return row[0], True
        pieces = self.tokenizer.encode(text, out_type=str)
        # Explicit chunks avoid silent input truncation on long paragraphs.
        chunks = [pieces[i:i+192] for i in range(0, len(pieces), 192)]
        results = self.model.translate_batch(
            chunks, beam_size=self.beam, max_batch_size=8,
            max_input_length=192, max_decoding_length=384,
            target_prefix=[[self.prefix]] * len(chunks) if self.prefix else None,
            replace_unknowns=True, return_scores=False, length_penalty=.2,
        )
        output = []
        for result in results:
            tokens = result.hypotheses[0]
            if self.prefix and tokens and tokens[0] == self.prefix:
                tokens = tokens[1:]
            output.append(self.tokenizer.decode(tokens).strip())
        translated = " ".join(output).strip()
        if not translated:
            raise RuntimeError("Модель вернула пустой перевод.")
        self.cache.execute("INSERT OR REPLACE INTO cache VALUES (?, ?)", (key, translated))
        self.cache.commit()
        return translated, False

    def close(self):
        self.cache.close()
