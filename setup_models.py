from __future__ import annotations

import argparse
import os
from pathlib import Path

from translator.model import MODEL_ID, data_dir, ensure_model, local_ocr_models, validate_model


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, help="Local translate-en_ru-1_9.argosmodel")
    parser.add_argument("--offline", action="store_true", help="Use only installed models")
    args = parser.parse_args()
    print("Модель перевода английский → русский", flush=True)
    if args.offline:
        model = data_dir() / "models" / MODEL_ID
        validate_model(model)
    else:
        model = ensure_model(lambda s: print(s, flush=True), args.archive)
    if os.name == "nt":
        from PySide6 import QtWidgets  # Load Qt and its native dependencies.
        import windows_capture  # Load the window capture extension without starting capture.
    from translator.engines import LocalTranslator, OCR
    print("Проверяю перевод…", flush=True)
    engine = LocalTranslator(model)
    try:
        translated, _ = engine.translate("Open the door and find the key.")
        print("Translation test:", translated, flush=True)
    finally:
        engine.close()
    print("Подготавливаю модель распознавания и проверяю OCR…", flush=True)
    from PIL import Image, ImageDraw, ImageFont
    import numpy as np
    image = Image.new("RGB", (800, 110), "black")
    font_path = Path("C:/Windows/Fonts/arial.ttf")
    if not font_path.exists():
        font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    font = ImageFont.truetype(str(font_path), 30) if font_path.exists() else ImageFont.load_default(size=30)
    ImageDraw.Draw(image).text((20, 30), "Open the door and find the key.", font=font, fill="white")
    ocr = OCR(local_models=local_ocr_models() if args.offline else None)
    blocks = ocr.read(np.array(image)[:, :, ::-1].copy())
    if not blocks or not any("door" in b.text.lower() for b in blocks):
        raise RuntimeError("OCR self-check failed. See README_RU.md.")
    print("OCR test:", " | ".join(b.text for b in blocks), flush=True)
    print("Компоненты готовы.", flush=True)


if __name__ == "__main__":
    main()
