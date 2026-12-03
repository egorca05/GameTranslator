from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from translator.model import data_dir
from translator.windows import prepare_dpi


def main():
    parser = argparse.ArgumentParser(description="Game Translator EN → RU")
    parser.add_argument("--demo", action="store_true", help="UI only; no capture or models")
    args = parser.parse_args()
    if os.name != "nt" and not args.demo:
        print("Эта версия предназначена для Windows 11. Для проверки интерфейса: --demo")
        return 1
    prepare_dpi()
    from logging.handlers import RotatingFileHandler
    handler = RotatingFileHandler(data_dir() / "app.log", maxBytes=2*1024*1024, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(message)s")
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox
    from translator.gui import MainWindow
    app = QApplication(sys.argv[:1])
    app.setApplicationName("GameTranslator")
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "assets" / "icon.ico")))

    def report_error(exc_type, value, traceback):
        logging.error("Unhandled error", exc_info=(exc_type, value, traceback))
        QMessageBox.critical(None, "Game Translator", f"Ошибка: {value}\nПодробности: {data_dir() / 'app.log'}")

    sys.excepthook = report_error
    window = MainWindow(demo=args.demo)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
