from __future__ import annotations

import ctypes
import json
import logging
import os
import time
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QPointF, QRect, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QKeySequence, QPainter, QPen, QTextCharFormat, QTextLayout, QTextOption
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QFrame,
                               QHBoxLayout, QKeySequenceEdit, QLabel, QMainWindow, QMenu, QMessageBox, QPushButton,
                               QScrollArea, QSlider, QSpinBox, QTabWidget, QTextEdit, QToolButton, QVBoxLayout, QWidget)

from . import __version__
from .updates import RELEASES_PAGE, UpdateChecker
from .core import Block, LatestJob, StableText, similar_reading, text_signature
from .model import data_dir
from .presentation import Typewriter, utf16_length
from .shortcuts import DEFAULT_SHORTCUTS, HOTKEYS, PORTABLE, load_shortcuts, windows_bindings
from .window_style import CONTROLS
from .windows import exclude_from_capture, primary_size, register_hotkeys, unregister_hotkeys
from .workers import OCRWorker, TranslationWorker


def text_layout(text, font, width):
    layout = QTextLayout(text, font)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    layout.beginLayout()
    y, lines = 0.0, []
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(max(1, width))
        line.setPosition(QPointF(0, y))
        y += line.height()
        lines.append(line)
    layout.endLayout()
    return layout, y, lines


class Overlay(QWidget):
    def __init__(self, screen):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setGeometry(screen.geometry())
        self.blocks = []
        self.translations = []
        self.region = QRect()
        self.scale_x = self.scale_y = 1.0
        self.font_size = 19
        self.background_opacity = 1.0
        self.visible_text = True
        self.writer = Typewriter()
        self.status_message = ""
        self.status_since = 0.0
        self.animation_timer = QTimer(self)
        self.animation_timer.timeout.connect(self.animate)

    def sync_timer(self):
        if self.writer.running:
            self.animation_timer.start(33)
        elif self.status_message:
            self.animation_timer.start(120)
        else:
            self.animation_timer.stop()

    def set_status(self, message):
        if message != self.status_message:
            self.status_message = message
            self.status_since = time.monotonic()
        self.sync_timer()
        self.update()

    def set_content(self, blocks, values):
        self.blocks, self.translations = list(blocks), list(values)
        self.writer.set_targets(values)
        self.sync_timer()
        self.update()

    def set_typing(self, enabled, speed):
        self.writer.configure(enabled, speed)
        self.sync_timer()
        self.update()

    def set_opacity(self, value):
        self.background_opacity = min(1.0,max(0.0,value/100))
        self.update()

    def animate(self):
        self.writer.advance()
        if not self.writer.running:
            self.sync_timer()
        self.update()

    def clear(self):
        self.blocks, self.translations = [], []
        self.writer.clear()
        self.status_message = ""
        self.animation_timer.stop()
        self.update()

    def draw_status(self, painter):
        message = self.status_message or ("Печатаю перевод" if self.writer.running else "")
        if not message:
            return
        now = time.monotonic()
        suffix = "." * (int(now*3) % 4)
        if self.status_message:
            message += f"{suffix}  {max(0,now-self.status_since):.1f} с"
        else:
            message += suffix
        painter.setClipping(False)
        font = QFont("Segoe UI")
        font.setPixelSize(14)
        painter.setFont(font)
        width = min(self.width()-8, max(210, painter.fontMetrics().horizontalAdvance(message)+26))
        x = max(4, min(self.region.x(), self.width()-width-4))
        y = self.region.y()-34
        if y < 4:
            y = self.region.y()+self.region.height()+6
        if y+28 > self.height()-4:
            y = max(4, self.region.y()+4)
        painter.fillRect(QRectF(x,y,width,28), QColor(19,23,31,245))
        painter.setPen(QColor("#93c5fd"))
        painter.drawText(QRectF(x+10,y,width-20,28), Qt.AlignmentFlag.AlignVCenter, message)

    def paintEvent(self, event):
        if not self.visible_text:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipRect(self.region)
        for index, (block, translated) in enumerate(zip(self.blocks, self.translations)):
            x = self.region.x() + block.x / self.scale_x
            y = self.region.y() + block.y / self.scale_y
            source_w, source_h = block.w / self.scale_x, block.h / self.scale_y
            width = min(max(source_w + 10, 90), self.region.right() - x + 4)
            height = min(max(source_h + 10, 30), self.region.bottom() - y + 4)
            if width <= 10 or height <= 10:
                continue
            max_height = min(max(height, source_h * 2.2, 56), self.region.bottom() - y + 4)
            # Fit Russian into the original box; use a little extra height if needed.
            for size in range(self.font_size, 10, -1):
                font = QFont("Segoe UI")
                font.setPixelSize(size)
                layout, needed, lines = text_layout(translated, font, width-10)
                if needed <= height-6:
                    break
            height = min(max(height, needed+6), max_height)
            rect = QRectF(x-4, y-3, width, height)
            painter.fillRect(rect, QColor(19,23,31,round(255*self.background_opacity)))
            painter.setPen(QColor("#f1f5f9"))
            # Reflow at requested size if the added height accommodates it.
            preferred = QFont("Segoe UI")
            preferred.setPixelSize(self.font_size)
            preferred_layout, preferred_h, preferred_lines = text_layout(translated, preferred, width-10)
            if preferred_h <= height-6:
                layout, needed, lines = preferred_layout, preferred_h, preferred_lines
            painter.save()
            painter.setClipRect(rect.adjusted(4, 2, -4, -2), Qt.ClipOperation.IntersectClip)
            shown = self.writer.visible[index] if index < len(self.writer.visible) else len(translated)
            hidden = QTextLayout.FormatRange()
            hidden.start = utf16_length(translated[:shown])
            hidden.length = utf16_length(translated[shown:])
            hidden.format = QTextCharFormat()
            hidden.format.setForeground(QColor(0,0,0,0))
            # Layout uses the whole target text. Concealing the suffix avoids
            # changing line breaks, font size or background height as it types.
            layout.draw(painter, QPointF(x+1, y), [hidden] if hidden.length else [])
            if shown < len(translated):
                cursor = hidden.start
                for line in lines:
                    if line.textStart() <= cursor <= line.textStart()+line.textLength():
                        cursor_x, _ = line.cursorToX(cursor)
                        painter.fillRect(QRectF(x+1+cursor_x, y+line.y()+2, 1.5, max(2,line.height()-4)), QColor("#60a5fa"))
                        break
            if needed > height-6 and shown == len(translated):
                # Full text is retained in the main window.
                painter.fillRect(QRectF(rect.right()-21, rect.bottom()-17, 19, 15),
                                 QColor(19,23,31,round(255*self.background_opacity)))
                painter.drawText(QRectF(rect.right()-21, rect.bottom()-19, 19, 18), "…")
            painter.restore()
        self.draw_status(painter)


class RegionSelector(QWidget):
    selected = Signal(QRect)
    cancelled = Signal()

    def __init__(self, screen):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setGeometry(screen.geometry())
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.origin = self.end = None

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.cancelled.emit()
            self.close()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.origin = self.end = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if self.origin is not None:
            self.end = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.origin is None:
            return
        rect = QRect(self.origin, event.position().toPoint()).normalized().intersected(self.rect())
        if rect.width() >= 40 and rect.height() >= 20:
            self.selected.emit(rect)
        else:
            self.cancelled.emit()
        self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            self.close()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 90))
        p.setPen(QColor("white"))
        p.setFont(QFont("Segoe UI", 15))
        p.drawText(28, 42, "Выдели область с английским текстом • Esc — отмена")
        if self.origin is not None:
            p.setPen(QPen(QColor("#60a5fa"), 2))
            p.drawRect(QRect(self.origin, self.end).normalized())


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, window):
        super().__init__()
        self.window = window

    def nativeEventFilter(self, event_type, message):
        if os.name == "nt":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0312:
                action = {800: self.window.translate_once, 801: self.window.toggle_auto, 802: self.window.select_region,
                          803: self.window.toggle_overlay}.get(int(msg.wParam))
                if action and not self.window.shortcuts_suspended:
                    QTimer.singleShot(0, lambda: self.window.dispatch_hotkey(action))
                    return True, 0
        return False, 0


class MainWindow(QMainWindow):
    def __init__(self, demo=False):
        super().__init__()
        self.demo = demo
        self.setWindowTitle(f"Game Translator · EN → RU · {__version__}")
        self.screen = QApplication.primaryScreen()
        self.resize(510, 315)
        self.setStyleSheet(CONTROLS)
        self.overlay = Overlay(self.screen)
        self.region = None
        self.active = False
        self.one_shot = False
        self.shot_received = False
        self.session = 0
        self.ready = demo
        self.ocr_error = False
        self.blocks = []
        self.values = []
        self.retained_values = []
        self.ocr_ms = 0.0
        self.candidate_at = 0.0
        self.jobs = LatestJob()
        self.stable = StableText()
        self.ocr_worker = self.translation_worker = None
        self.selector = None
        self.shortcuts = DEFAULT_SHORTCUTS.copy()
        self.registered_ids = ()
        self.shortcuts_suspended = False
        self.closing = False

        self.build_home()
        self.build_settings()
        self.build_history()
        self.update_checker = UpdateChecker(self)
        self.update_checker.finished.connect(self.on_update_result)
        self.available_release = None
        self.load_settings()
        self.hotkeys = HotkeyFilter(self)
        QApplication.instance().installNativeEventFilter(self.hotkeys)
        if not demo:
            self.startup_update_timer = QTimer(self)
            self.startup_update_timer.setSingleShot(True)
            self.startup_update_timer.timeout.connect(self.update_checker.check)
            self.startup_update_timer.start(1_500)
            self.restore_hotkeys()
            self.ocr_worker = OCRWorker()
            self.ocr_worker.observed.connect(self.on_observed)
            self.ocr_worker.source_ready.connect(self.on_source_ready)
            self.ocr_worker.status.connect(self.status_label.setText)
            self.ocr_worker.failed.connect(self.on_ocr_failed)
            self.translation_worker = TranslationWorker(self.jobs)
            self.translation_worker.translating.connect(self.on_translation_stage)
            self.translation_worker.partial.connect(self.on_partial)
            self.translation_worker.completed.connect(self.on_translated)
            self.translation_worker.status.connect(self.status_label.setText)
            self.translation_worker.failed.connect(self.on_translate_failed)
            self.translation_worker.ready.connect(self.on_ready)
            self.ocr_worker.start()
            self.translation_worker.start()
        self.watchdog = QTimer(self)
        self.watchdog.timeout.connect(self.check_capture_health)
        self.watchdog.start(500)
        self.last_observation = time.monotonic()

    def build_home(self):
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(22, 21, 22, 17)
        layout.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(12)
        icon = QLabel()
        icon.setPixmap(QApplication.windowIcon().pixmap(42, 42))
        header.addWidget(icon)
        title = QVBoxLayout()
        title.setSpacing(1)
        name = QLabel("Game Translator")
        name.setObjectName("appTitle")
        title.addWidget(name)
        language = QLabel("Английский → русский")
        language.setObjectName("muted")
        title.addWidget(language)
        header.addLayout(title, 1)
        menu_button = QToolButton()
        menu_button.setText("Меню ▾")
        menu_button.setAccessibleName("Меню приложения")
        menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(menu_button)
        self.settings_action = menu.addAction("Настройки", self.open_settings)
        menu.addAction("Последний перевод", self.open_history)
        menu_button.setMenu(menu)
        header.addWidget(menu_button)
        layout.addLayout(header)

        card = QFrame()
        card.setObjectName("controlPanel")
        controls = QVBoxLayout(card)
        controls.setContentsMargins(16, 14, 16, 16)
        controls.setSpacing(10)
        mode_row = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.setAccessibleName("Режим перевода")
        self.mode.addItem("Ручной", "manual")
        self.mode.addItem("Автоматический", "auto")
        self.mode.currentIndexChanged.connect(self.on_mode_changed)
        mode_row.addWidget(QLabel("Режим"))
        mode_row.addWidget(self.mode, 1)
        controls.addLayout(mode_row)
        area_row = QHBoxLayout()
        self.region_label = QLabel("Область не выбрана")
        self.region_label.setObjectName("muted")
        self.region_label.setWordWrap(True)
        choose = QPushButton("Выбрать область")
        choose.clicked.connect(self.select_region)
        area_row.addWidget(self.region_label, 1)
        area_row.addWidget(choose)
        controls.addLayout(area_row)
        self.start_button = QPushButton("Показать перевод")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self.toggle)
        controls.addWidget(self.start_button)
        layout.addWidget(card)
        self.status_label = QLabel("Загрузка моделей…" if not self.demo else "Готово к запуску")
        self.status_label.setObjectName("activity")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        layout.addStretch()

    def build_settings(self):
        self.settings_dialog = QDialog(self)
        self.settings_dialog.setWindowTitle("Настройки · Game Translator")
        self.settings_dialog.resize(590, min(525, self.screen.availableGeometry().height() - 40))
        self.settings_dialog.finished.connect(self.settings_closed)
        layout = QVBoxLayout(self.settings_dialog)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        self.settings_tabs = QTabWidget()
        layout.addWidget(self.settings_tabs, 1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        translation_page = QWidget()
        translation_page.setObjectName("translationSettings")
        scroll.setWidget(translation_page)
        self.settings_tabs.addTab(scroll, "Перевод")
        form = QFormLayout(translation_page)
        form.setContentsMargins(16, 14, 16, 16)
        form.setVerticalSpacing(9)
        self.interval = QSpinBox()
        self.interval.setRange(150, 2000)
        self.interval.setValue(250)
        self.interval.setSuffix(" мс")
        form.addRow("Проверять экран каждые", self.interval)
        self.font_size = QSpinBox()
        self.font_size.setRange(12, 36)
        self.font_size.setValue(19)
        self.font_size.valueChanged.connect(self.update_font)
        form.addRow("Размер перевода", self.font_size)
        opacity_row = QHBoxLayout()
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(0,100)
        self.opacity.setValue(100)
        self.opacity_label = QLabel("100%")
        opacity_row.addWidget(self.opacity,1)
        opacity_row.addWidget(self.opacity_label)
        self.opacity.valueChanged.connect(self.update_opacity)
        form.addRow("Непрозрачность подложки",opacity_row)
        self.typing = QCheckBox("Эффект печати перевода")
        self.typing.setChecked(True)
        form.addRow(self.typing)
        self.typing_speed = QSpinBox()
        self.typing_speed.setRange(30, 600)
        self.typing_speed.setValue(180)
        self.typing_speed.setSuffix(" симв/с")
        form.addRow("Скорость печати", self.typing_speed)
        self.typing.toggled.connect(self.update_typing)
        self.typing_speed.valueChanged.connect(self.update_typing)
        self.upscale = QComboBox()
        self.upscale.addItems(["1× — обычный текст", "1,5× — мелкий текст", "2× — очень мелкий текст"])
        form.addRow("Увеличение для распознавания", self.upscale)
        self.pixel = QCheckBox("Пиксельный шрифт / CRT-эффекты")
        self.pixel.setToolTip("Контрастная обработка цветного текста и увеличенный предел разрешения OCR. Может работать медленнее.")
        form.addRow(self.pixel)
        self.hold = QDoubleSpinBox()
        self.hold.setRange(.6, 5.0)
        self.hold.setSingleStep(.2)
        self.hold.setValue(2.0)
        self.hold.setSuffix(" с")
        self.hold.setToolTip("Сколько сохранять перевод при пропусках или ошибках OCR. Подтверждённая новая реплика заменяет его раньше.")
        form.addRow("Удерживать при сбоях OCR", self.hold)
        self.merge = QCheckBox("Объединять близкие строки диалога")
        self.merge.setChecked(True)
        form.addRow(self.merge)
        self.wait_stable = QCheckBox("Ждать стабилизации текста (для печатающихся реплик)")
        self.wait_stable.setChecked(True)
        form.addRow(self.wait_stable)
        self.build_shortcuts_page()
        self.build_about_page()
        footer = QHBoxLayout()
        footer.addStretch()
        done = QPushButton("Готово")
        done.setObjectName("primary")
        done.clicked.connect(self.save_and_close_settings)
        footer.addWidget(done)
        layout.addLayout(footer)

    def build_shortcuts_page(self):
        page = QWidget()
        self.settings_tabs.addTab(page, "Клавиши")
        form = QFormLayout(page)
        form.setContentsMargins(16, 16, 16, 16)
        form.setVerticalSpacing(10)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        instructions = QLabel("Нажмите поле и введите сочетание. Очистка поля отключает клавишу. "
                              "Нажмите «Готово», чтобы сохранить изменения.")
        instructions.setObjectName("muted")
        instructions.setWordWrap(True)
        form.addRow(instructions)
        self.shortcut_edits = {}
        for ident, (label, _) in HOTKEYS.items():
            edit = QKeySequenceEdit()
            edit.setMaximumSequenceLength(1)
            edit.setClearButtonEnabled(True)
            edit.setAccessibleName(label)
            self.shortcut_edits[str(ident)] = edit
            form.addRow(label, edit)
        reset = QPushButton("Восстановить сочетания по умолчанию")
        reset.clicked.connect(lambda: self.fill_shortcut_edits(DEFAULT_SHORTCUTS))
        form.addRow(reset)
        self.shortcut_error = QLabel()
        self.shortcut_error.setObjectName("error")
        self.shortcut_error.setWordWrap(True)
        self.shortcut_error.hide()
        form.addRow(self.shortcut_error)
        hint = QLabel("В игре выделяйте область с текстом. Esc отменяет выделение. "
                      "Для одного снимка используйте ручной режим, для сменяющихся реплик — автоматический.")
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        form.addRow(hint)

    def build_about_page(self):
        page = QWidget()
        self.settings_tabs.addTab(page, "О программе")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        title = QLabel("Game Translator")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        layout.addWidget(QLabel(f"Установленная версия: {__version__}"))
        author = QPushButton("Автор на GitHub · @egorca05")
        author.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://github.com/egorca05")))
        layout.addWidget(author, 0, Qt.AlignmentFlag.AlignLeft)
        actions = QHBoxLayout()
        self.check_updates_action = QPushButton("Проверить обновления")
        self.check_updates_action.clicked.connect(self.check_updates)
        actions.addWidget(self.check_updates_action)
        self.update_button = QPushButton("Открыть релизы на GitHub")
        self.update_button.clicked.connect(self.open_releases)
        actions.addWidget(self.update_button)
        actions.addStretch()
        layout.addLayout(actions)
        self.update_status = QLabel("Версия на GitHub: пока не проверена")
        self.update_status.setObjectName("muted")
        self.update_status.setWordWrap(True)
        layout.addWidget(self.update_status)
        layout.addStretch()

    def build_history(self):
        self.history_dialog = QDialog(self)
        self.history_dialog.setWindowTitle("Последний перевод · Game Translator")
        self.history_dialog.resize(565, 410)
        layout = QVBoxLayout(self.history_dialog)
        self.history = QTextEdit()
        self.history.setReadOnly(True)
        self.history.setPlaceholderText("Здесь появятся исходный текст и последний перевод.")
        layout.addWidget(self.history, 1)
        self.source_label = QLabel("Источник захвата пока не выбран")
        self.source_label.setWordWrap(True)
        self.source_label.setObjectName("muted")
        layout.addWidget(self.source_label)
        self.timings = QLabel()
        self.timings.setWordWrap(True)
        self.timings.setObjectName("muted")
        layout.addWidget(self.timings)

    def open_history(self):
        self.history_dialog.show()
        if self.active:
            exclude_from_capture(int(self.history_dialog.winId()))
        self.history_dialog.raise_()
        self.history_dialog.activateWindow()

    def fill_shortcut_edits(self, shortcuts):
        for ident, edit in self.shortcut_edits.items():
            edit.setKeySequence(QKeySequence.fromString(shortcuts[ident], PORTABLE))
        self.shortcut_error.clear()
        self.shortcut_error.hide()

    def open_settings(self):
        self.shortcuts_suspended = True
        self.release_hotkeys()
        self.fill_shortcut_edits(self.shortcuts)
        self.settings_tabs.setCurrentIndex(0)
        self.settings_dialog.open()
        if self.active:
            exclude_from_capture(int(self.settings_dialog.winId()))

    def release_hotkeys(self):
        unregister_hotkeys(self.registered_ids)
        self.registered_ids = ()

    def activate_hotkeys(self, bindings):
        if self.demo:
            return []
        failed = register_hotkeys(bindings)
        self.registered_ids = tuple(ident for ident in bindings if ident not in failed)
        return failed

    def restore_hotkeys(self):
        failed = self.activate_hotkeys(windows_bindings(self.shortcuts))
        if failed:
            self.status_label.setText("Некоторые горячие клавиши заняты. Их можно поменять в настройках.")

    def save_and_close_settings(self):
        shortcuts = {ident: edit.keySequence().toString(PORTABLE)
                     for ident, edit in self.shortcut_edits.items()}
        try:
            bindings = windows_bindings(shortcuts)
        except ValueError as error:
            self.show_shortcut_error(str(error))
            return
        failed = self.activate_hotkeys(bindings)
        if failed:
            self.release_hotkeys()
            taken = ", ".join(shortcuts[str(ident)] for ident in failed)
            self.show_shortcut_error(f"Windows не смогла назначить: {taken}. Выберите другие сочетания.")
            return
        self.shortcuts = shortcuts
        self.shortcuts_suspended = False
        self.settings_dialog.accept()

    def show_shortcut_error(self, message):
        self.settings_tabs.setCurrentIndex(1)
        self.shortcut_error.setText(message)
        self.shortcut_error.show()

    def settings_closed(self):
        if self.shortcuts_suspended and not self.closing:
            self.restore_hotkeys()
        self.shortcuts_suspended = False
        self.save_settings()

    def dispatch_hotkey(self, action):
        if not self.shortcuts_suspended and not self.closing:
            action()

    def check_updates(self):
        self.check_updates_action.setEnabled(False)
        self.update_status.setText("Проверка обновлений…")
        self.update_checker.check()

    def open_releases(self):
        url = self.available_release.url if self.available_release else RELEASES_PAGE
        QDesktopServices.openUrl(QUrl(url))

    def on_update_result(self, release, error):
        self.check_updates_action.setEnabled(True)
        if error:
            self.update_status.setText(error)
            return
        self.available_release = release
        latest = self.update_checker.latest_stable
        if release:
            self.update_status.setText(f"Доступна версия {release.version}.")
            self.update_button.setText("Открыть новую версию")
        else:
            self.update_status.setText(f"Версия на GitHub: {latest.version}. Новых версий нет."
                                       if latest else "Стабильный релиз пока недоступен.")
            self.update_button.setText("Открыть релизы на GitHub")
        self.settings_action.setText("Настройки · доступно обновление" if release else "Настройки")

    def on_ready(self):
        self.ready = True

    def update_font(self, value):
        self.overlay.font_size = value
        self.overlay.update()

    def update_typing(self, *_):
        self.overlay.set_typing(self.typing.isChecked(), self.typing_speed.value())

    def update_opacity(self, value):
        self.opacity_label.setText(f"{value}%")
        self.overlay.set_opacity(value)

    def on_source_ready(self, session, label):
        if self.active and session==self.session:
            self.source_label.setText("Захват: "+label)

    def on_mode_changed(self, *_):
        if self.active:
            self.pause()
        if hasattr(self,"start_button"):
            self.start_button.setText("Показать перевод" if self.mode.currentData() == "manual" else "Начать автоперевод")

    def select_region(self):
        if self.selector is not None and self.selector.isVisible():
            return
        self.pause()
        self.history_dialog.hide()
        self.showMinimized()
        self.selector = RegionSelector(self.screen)
        self.selector.selected.connect(self.set_region)
        self.selector.cancelled.connect(self.showNormal)
        self.selector.show()
        self.selector.activateWindow()

    def set_region(self, rect):
        self.region = rect
        self.region_label.setText(f"Область: {rect.width()} × {rect.height()}")
        self.showNormal()
        self.save_settings()

    def toggle(self):
        if self.active:
            self.pause()
            return
        self.begin_capture(one_shot=self.mode.currentData()=="manual")

    def translate_once(self):
        if self.active and self.one_shot:
            if not self.overlay.visible_text:
                self.overlay.visible_text = True
                self.overlay.update()
                return
            self.pause()
            return
        if self.active:
            self.pause()
        self.mode.setCurrentIndex(0)
        self.begin_capture(one_shot=True)

    def toggle_auto(self):
        if self.active and not self.one_shot:
            self.pause()
            return
        if self.active:
            self.pause()
        self.mode.setCurrentIndex(1)
        self.begin_capture(one_shot=False)

    def begin_capture(self, one_shot=False):
        if self.demo:
            return
        if self.region is None:
            self.select_region()
            return
        if not self.ready or self.ocr_error:
            QMessageBox.information(self, "Подготовка", "Дождись загрузки моделей. Если произошла ошибка, перезапусти программу после её исправления.")
            return
        logical = self.screen.geometry()
        physical_w, physical_h = primary_size()
        sx, sy = physical_w / logical.width(), physical_h / logical.height()
        r = self.region
        region = (max(0, round(r.x()*sx)), max(0, round(r.y()*sy)),
                  min(physical_w, round((r.x()+r.width())*sx)),
                  min(physical_h, round((r.y()+r.height())*sy)))
        self.session += 1
        self.one_shot, self.shot_received = one_shot, False
        confirmations = 1 if one_shot else (2 if self.wait_stable.isChecked() else 1)
        self.stable = StableText(confirmations, hold_seconds=self.hold.value())
        self.jobs.invalidate((self.session, 0))
        self.blocks, self.values, self.retained_values = [], [], []
        self.overlay.clear()
        self.overlay.region, self.overlay.scale_x, self.overlay.scale_y = r, sx, sy
        self.overlay.visible_text = True
        self.overlay.show()
        if not exclude_from_capture(int(self.overlay.winId())):
            self.overlay.hide()
            QMessageBox.warning(self, "Захват экрана", "Windows не разрешила исключить перевод из захвата. Автоперевод остановлен, чтобы не распознавать собственные надписи. См. README_RU.md.")
            return
        # Also exclude settings when the user restores the control window.
        exclude_from_capture(int(self.winId()))
        self.active = True
        self.history_dialog.hide()
        self.overlay.set_status("Распознаю текст")
        self.last_observation = time.monotonic()
        self.start_button.setText("Скрыть перевод" if one_shot else "Пауза")
        for w in (self.interval,self.upscale,self.merge,self.wait_stable,self.hold,self.pixel):
            w.setEnabled(False)
        config = dict(session=self.session, region=region, interval=self.interval.value()/1000,
                      merge=self.merge.isChecked(), scale=[1.0, 1.5, 2.0][self.upscale.currentIndex()],
                      pixel=self.pixel.isChecked(),one_shot=one_shot)
        self.status_label.setText("Разовый перевод: ожидание снимка…" if one_shot else "Автоперевод включён")
        self.showMinimized()
        # Identify the game window only after our settings window is minimized.
        def capture_if_current():
            if self.active and self.session == config["session"]:
                self.ocr_worker.configure(config)
        QTimer.singleShot(200,capture_if_current)

    def pause(self):
        self.active = False
        self.one_shot = self.shot_received = False
        self.session += 1
        self.jobs.invalidate((self.session, 0))
        if self.ocr_worker:
            self.ocr_worker.configure(None)
        self.overlay.clear()
        self.overlay.hide()
        self.retained_values = []
        self.start_button.setText("Показать перевод" if self.mode.currentData() == "manual" else "Начать автоперевод")
        for w in (self.interval,self.upscale,self.merge,self.wait_stable,self.hold,self.pixel):
            w.setEnabled(True)
        self.status_label.setText("Пауза")

    def toggle_overlay(self):
        self.overlay.visible_text = not self.overlay.visible_text
        self.overlay.update()

    def on_observed(self, session, blocks, ms, captured_at):
        if not self.active or session != self.session:
            return
        if self.one_shot and self.shot_received:
            return
        self.last_observation = time.monotonic()
        if self.one_shot:
            self.shot_received = True
            if not blocks:
                self.pause()
                self.status_label.setText("Текст не найден. Сузь область до текста и попробуй режим «Пиксельный шрифт».")
                return
            self.status_label.setText("Снимок распознан. Переводится весь текст…")
        self.ocr_ms = ms or self.ocr_ms
        signature = text_signature(blocks)
        changed, ready, generation = self.stable.observe(signature, now=captured_at)
        token = (session, generation)
        if changed:
            self.jobs.invalidate(token)
            self.retained_values = list(self.overlay.translations) if self.stable.keep_display else []
            self.values = []
            self.candidate_at = self.stable.accepted_at
            if not self.stable.keep_display:
                self.overlay.clear()
            self.blocks = list(blocks) if ready else []
        elif self.stable.signature and similar_reading(self.stable.signature, signature):
            # Relocate an accepted reading without replacing its text by a typo.
            # A dropped line or unrelated OCR fragment never changes the layout.
            self.blocks = [Block(text, b.x, b.y, b.w, b.h)
                           for text, b in zip(self.stable.signature, blocks)]
            if self.values:
                self.overlay.blocks = self.blocks
                self.overlay.update()
        if ready:
            self.overlay.set_status(f"Перевожу: 0/{len(self.blocks)} блоков")
            self.jobs.put(token, list(self.stable.signature))
        elif not self.stable.signature:
            self.overlay.set_status("Проверяю текст" if signature else "")

    def current_translation(self, token):
        return self.active and token == (self.session, self.stable.generation)

    def on_translation_stage(self, token, index, total):
        if not self.current_translation(token):
            return
        message = f"Перевожу блок {index}/{total}"
        self.overlay.set_status(message)
        self.status_label.setText(message + "…")

    def on_partial(self, token, values, ms, hits):
        if (not self.current_translation(token) or not values
                or len(values) > len(self.blocks) or len(values) < len(self.values)):
            return
        self.values = list(values)
        display = list(values)
        if len(self.retained_values) == len(self.blocks):
            display += self.retained_values[len(display):]
        self.overlay.set_content(self.blocks, display)
        self.overlay.set_status(f"Готово {len(values)}/{len(self.blocks)} блоков")
        self.status_label.setText(f"Переведено {len(values)} из {len(self.blocks)} блоков…")
        self.history.setPlainText("\n\n".join(f"{b.text}\n→ {t}" for b,t in zip(self.blocks,values)))

    def on_translated(self, token, values, ms, hits):
        if (not self.active or token != (self.session, self.stable.generation)
                or len(values) != len(self.blocks)):
            return
        self.values = values
        self.retained_values = []
        self.overlay.set_content(self.blocks, values)
        self.overlay.set_status("")
        elapsed = (time.monotonic()-self.candidate_at)*1000
        self.timings.setText(f"OCR: {self.ocr_ms:.0f} мс · перевод: {ms:.0f} мс · после первого обнаружения: {elapsed:.0f} мс · кэш: {hits}/{len(values)}")
        self.history.setPlainText("\n\n".join(f"{b.text}\n→ {t}" for b, t in zip(self.blocks, values)))
        if self.one_shot:
            self.status_label.setText("Ручной перевод показан")
        else:
            self.status_label.setText("Перевод готов. Автоматический режим включён.")

    def on_ocr_failed(self, session, message):
        if session != -1 and session != self.session:
            return
        if session == -1:
            self.ocr_error = True
        self.pause()
        self.status_label.setText("Ошибка захвата / OCR: " + message)

    def on_translate_failed(self, token, message):
        if token is not None and token != (self.session, self.stable.generation):
            return
        if token is None:
            self.ready = False
        self.pause()
        self.status_label.setText("Ошибка перевода: " + message)

    def check_capture_health(self):
        # No new observations after display/capture failure: never leave old text indefinitely.
        timeout = 30 if self.one_shot or self.pixel.isChecked() else 8
        if (self.active and not (self.one_shot and self.shot_received)
                and time.monotonic()-self.last_observation > timeout):
            self.pause()
            self.status_label.setText(f"Пауза: нет результата захвата/OCR больше {timeout} секунд. Сузь область, переключи игру в окно без рамки и повтори.")

    def save_settings(self):
        r = self.region
        settings = dict(region=[r.x(), r.y(), r.width(), r.height()] if r else None,
                        screen=[self.screen.geometry().width(), self.screen.geometry().height()],
                        interval=self.interval.value(), font=self.font_size.value(),
                        scale=self.upscale.currentIndex(), merge=self.merge.isChecked(),
                        stable=self.wait_stable.isChecked(), hold=self.hold.value(), pixel=self.pixel.isChecked(),
                        typing=self.typing.isChecked(),typing_speed=self.typing_speed.value(),
                        opacity=self.opacity.value(),mode=self.mode.currentData(),
                        shortcuts=self.shortcuts)
        try:
            path = data_dir() / "settings.json"
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(settings, ensure_ascii=False), encoding="utf-8")
            temp.replace(path)
        except OSError:
            logging.exception("Cannot save settings")

    def load_settings(self):
        try:
            s = json.loads((data_dir() / "settings.json").read_text(encoding="utf-8"))
            self.shortcuts = load_shortcuts(s.get("shortcuts"))
            self.interval.setValue(int(s["interval"]))
            self.font_size.setValue(int(s["font"]))
            self.upscale.setCurrentIndex(min(2, max(0, int(s["scale"]))))
            self.merge.setChecked(bool(s["merge"]))
            self.wait_stable.setChecked(bool(s["stable"]))
            self.hold.setValue(float(s.get("hold", 2.0)))
            self.pixel.setChecked(bool(s.get("pixel", False)))
            self.typing.setChecked(bool(s.get("typing", True)))
            self.typing_speed.setValue(int(s.get("typing_speed", 180)))
            self.update_typing()
            self.opacity.setValue(int(s.get("opacity",100)))
            self.update_opacity(self.opacity.value())
            self.mode.setCurrentIndex(1 if s.get("mode","manual")=="auto" else 0)
            if s.get("region") and s.get("screen") == [self.screen.geometry().width(), self.screen.geometry().height()]:
                rect = QRect(*map(int, s["region"])).intersected(QRect(0, 0, self.screen.geometry().width(), self.screen.geometry().height()))
                if rect.width() >= 40 and rect.height() >= 20:
                    self.region = rect
                    self.region_label.setText(f"Область: {rect.width()} × {rect.height()}")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def closeEvent(self, event):
        self.closing = True
        if hasattr(self, "startup_update_timer"):
            self.startup_update_timer.stop()
        self.settings_dialog.close()
        self.history_dialog.close()
        QApplication.instance().removeNativeEventFilter(self.hotkeys)
        self.pause()
        self.save_settings()
        self.release_hotkeys()
        self.jobs.close()
        if self.ocr_worker:
            self.ocr_worker.stop()
        workers = [w for w in (self.ocr_worker, self.translation_worker) if w]
        if any(w.isRunning() for w in workers):
            # Keep Qt and its signal receivers alive until native inference returns.
            self.status_label.setText("Завершение текущей обработки…")
            self.start_button.setEnabled(False)
            event.ignore()
            QTimer.singleShot(150, self.close)
            return
        if self.selector:
            self.selector.close()
        self.overlay.close()
        event.accept()
