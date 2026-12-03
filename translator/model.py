from __future__ import annotations

import hashlib
from importlib import metadata
import json
import os
import shutil
import stat
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

MODEL_ID = "argos-en_ru-1.9"
MODEL_FILENAME = "translate-en_ru-1_9.argosmodel"
# Two official Argos download locations. Hash verified against the official package.
MODEL_URLS = (
    "https://data.argosopentech.com/argospm/v1/" + MODEL_FILENAME,
    "https://argos-net.com/v1/" + MODEL_FILENAME,
)
MODEL_SHA256 = "591d743ae103752b88ffc38785c50421320f4eff93c8967e0d3d2e14d4e27811"


def data_dir() -> Path:
    override = os.environ.get("GAME_TRANSLATOR_DATA")
    if override:
        root = Path(override)
    elif os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "GameTranslator"
    else:
        root = Path.home() / ".local" / "share" / "GameTranslator"
    root.mkdir(parents=True, exist_ok=True)
    return root


def local_ocr_models() -> tuple[Path, Path]:
    root = metadata.distribution("rapidocr").locate_file("rapidocr/models")
    return root / "PP-OCRv6_det_small.onnx", root / "PP-OCRv6_rec_small.onnx"


def validate_model(root: Path):
    for relative in ("metadata.json", "sentencepiece.model", "model/model.bin", "model/config.json"):
        if not (root / relative).is_file():
            raise ValueError(f"В модели отсутствует {relative}")
    meta = json.loads((root / "metadata.json").read_text(encoding="utf-8"))
    if (meta.get("from_code"), meta.get("to_code")) != ("en", "ru"):
        raise ValueError("Нужна модель английский → русский.")
    return meta


def safe_extract(archive: Path, destination: Path):
    with zipfile.ZipFile(archive) as z:
        if sum(i.file_size for i in z.infolist()) > 1024**3:
            raise ValueError("Слишком большой архив модели.")
        for info in z.infolist():
            path = PurePosixPath(info.filename)
            mode = info.external_attr >> 16
            if (path.is_absolute() or ".." in path.parts or "\\" in info.filename
                    or ":" in info.filename or stat.S_ISLNK(mode)):
                raise ValueError("Небезопасный путь в архиве модели.")
        z.extractall(destination)


def install_archive(archive: Path, target: Path):
    with archive.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if digest != MODEL_SHA256:
        raise ValueError("Контрольная сумма модели не совпала. Загрузите файл заново.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix="extract-") as tmp:
        root = Path(tmp)
        safe_extract(archive, root)
        candidates = [p.parent for p in root.rglob("metadata.json")]
        if len(candidates) != 1:
            raise ValueError("Неверная структура модели.")
        candidate = candidates[0]
        validate_model(candidate)
        # An interrupted/corrupt install is retained for inspection.
        if target.exists():
            backup = target.with_name(target.name + ".old")
            if backup.exists():
                shutil.rmtree(backup)
            target.rename(backup)
        shutil.move(str(candidate), str(target))
    return target


def ensure_model(progress=print, archive: Path | None = None) -> Path:
    target = data_dir() / "models" / MODEL_ID
    try:
        validate_model(target)
        progress("Модель перевода уже установлена.")
        return target
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    if archive:
        return install_archive(archive, target)
    download = data_dir() / (MODEL_FILENAME + ".part")
    errors = []
    for url in MODEL_URLS:
        try:
            progress("Загружается модель английский → русский (~187 МиБ)…")
            request = urllib.request.Request(url, headers={"User-Agent": "GameTranslator/0.1"})
            with urllib.request.urlopen(request, timeout=45) as response, download.open("wb") as out:
                total = int(response.headers.get("Content-Length", 0))
                written, last_mb = 0, -10
                while chunk := response.read(1024 * 1024):
                    written += len(chunk)
                    if written > 400 * 1024**2:
                        raise ValueError("Ответ сервера слишком большой.")
                    out.write(chunk)
                    if written // (1024**2) >= last_mb + 10:
                        last_mb = written // (1024**2)
                        progress(f"Модель: {last_mb} МиБ" + (f" / {total // (1024**2)} МиБ" if total else ""))
            result = install_archive(download, target)
            download.unlink(missing_ok=True)
            progress("Модель установлена.")
            return result
        except Exception as exc:
            errors.append(str(exc))
            download.unlink(missing_ok=True)
    raise RuntimeError("Не удалось загрузить модель. См. README_RU.md: ручная установка. " + "; ".join(errors))
