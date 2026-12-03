"""Read stable release metadata from the official GitHub repository."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxyFactory, QNetworkReply, QNetworkRequest

from . import __version__

REPOSITORY = "egorca05/GameTranslator"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases"
RELEASE_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
VERSION_TAG = re.compile(r"v?(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})(?:\.(0|[1-9]\d{0,5}))?", re.ASCII)
MAX_RESPONSE = 512 * 1024


@dataclass(frozen=True)
class Release:
    version: str
    url: str


def version_key(tag: str) -> tuple[int, int, int]:
    match = VERSION_TAG.fullmatch(tag)
    if not match:
        raise ValueError("Ожидался номер стабильной версии, например v0.7.0.")
    return tuple(int(part or 0) for part in match.groups())


def stable_release(payload: bytes) -> Release | None:
    release = json.loads(payload)
    if not isinstance(release, dict):
        raise ValueError("Неверный ответ GitHub.")
    if release.get("draft") or release.get("prerelease"):
        return None
    tag = release.get("tag_name")
    if not isinstance(tag, str):
        raise ValueError("GitHub не вернул номер версии.")
    version_key(tag)
    # Only use version tags to construct a link to the known repository.
    return Release(tag.removeprefix("v"), f"{RELEASES_PAGE}/tag/{tag}")


def newer_release(payload: bytes, installed: str = __version__) -> Release | None:
    release = stable_release(payload)
    if release and version_key(release.version) > version_key(installed):
        return release
    return None


class UpdateChecker(QObject):
    finished = Signal(object, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        QNetworkProxyFactory.setUseSystemConfiguration(True)
        self.network = QNetworkAccessManager(self)
        self.reply = None
        self.latest_stable = None

    def check(self):
        if self.reply is not None:
            return
        request = QNetworkRequest(QUrl(RELEASE_API))
        request.setRawHeader(b"Accept", b"application/vnd.github+json")
        request.setRawHeader(b"User-Agent", f"GameTranslator/{__version__}".encode("ascii"))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.SameOriginRedirectPolicy)
        request.setTransferTimeout(8_000)
        reply = self.network.get(request)
        self.reply = reply
        reply.setReadBufferSize(MAX_RESPONSE + 1)
        reply.readyRead.connect(self._bound_response)
        reply.finished.connect(self._on_finished)

    def _bound_response(self):
        if self.reply.bytesAvailable() > MAX_RESPONSE:
            self.reply.abort()

    def _on_finished(self):
        reply, self.reply = self.reply, None
        release, error = None, ""
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if status == 404:
            error = "GitHub не показывает доступный релиз. Проверьте страницу релизов."
        elif status in (403, 429):
            error = "GitHub ограничил запросы. Повторите проверку позже."
        elif reply.error() != QNetworkReply.NetworkError.NoError:
            error = "Не удалось связаться с GitHub. Проверьте интернет и повторите попытку."
        else:
            try:
                self.latest_stable = stable_release(bytes(reply.readAll()))
                latest = self.latest_stable
                if latest and version_key(latest.version) > version_key(__version__):
                    release = latest
            except (ValueError, UnicodeError):
                error = "Не удалось прочитать версию релиза на GitHub."
        reply.deleteLater()
        self.finished.emit(release, error)
