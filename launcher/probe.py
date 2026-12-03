"""Report local setup state without importing any native libraries."""
from __future__ import annotations

import hashlib
import importlib.metadata as metadata
import json
from pathlib import Path

from translator.model import MODEL_ID, data_dir, local_ocr_models, validate_model


def missing_packages(requirements: Path) -> list[str]:
    missing = []
    for line in requirements.read_text(encoding="utf-8").splitlines():
        pin = line.partition("#")[0].partition(";")[0].strip()
        if not pin:
            continue
        name, required = pin.split("==")
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            installed = None
        if installed != required:
            missing.append(name)
    return missing


def argos_ready() -> bool:
    try:
        validate_model(data_dir() / "models" / MODEL_ID)
    except (OSError, ValueError, AttributeError, TypeError):
        return False
    return True


def ocr_ready() -> bool:
    expected = (
        "090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f",
        "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884",
    )
    try:
        for path, checksum in zip(local_ocr_models(), expected):
            with path.open("rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != checksum:
                    return False
    except (metadata.PackageNotFoundError, OSError):
        return False
    return True


def main():
    app = Path(__file__).resolve().parent
    print(json.dumps({
        "packages": missing_packages(app / "requirements.txt"),
        "capture": missing_packages(app / "requirements-capture.txt"),
        "model": argos_ready(),
        "ocr": ocr_ready(),
    }))


if __name__ == "__main__":
    main()
