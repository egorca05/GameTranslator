"""Styles for the control windows; the in-game overlay paints itself."""

from pathlib import Path

ASSETS = (Path(__file__).resolve().parent.parent / "assets").as_posix()

CONTROLS = """
QMainWindow, QDialog, QWidget#translationSettings {background: #101521;}
QWidget {color: #edf0fa; font: 14px 'Segoe UI';}
QFrame#controlPanel {background: #191f2e; border: 1px solid #2b3448; border-radius: 16px;}
QLabel#appTitle {font-size: 23px; font-weight: 700;}
QLabel#sectionTitle {font-size: 17px; font-weight: 650;}
QLabel#muted, QLabel#activity {color: #abb5cc;}
QLabel#error {color: #ffb4aa;}
QPushButton, QToolButton {
    background: #232c3f; border: 1px solid #36415a; border-radius: 8px;
    padding: 8px 12px; min-height: 18px;
}
QPushButton:hover, QToolButton:hover {background: #303c55; border-color: #637296;}
QPushButton:focus, QToolButton:focus {border-color: #b6a2ff;}
QPushButton:disabled {background: #202638; color: #8490ad; border-color: #30384a;}
QPushButton#primary {background: #7549dd; border-color: #9269f3; color: #ffffff; font-weight: 650;}
QPushButton#primary:hover {background: #8458ed;}
QToolButton::menu-indicator {image: none;}
QMenu {background: #20283a; border: 1px solid #3e4966; padding: 5px;}
QMenu::item {padding: 8px 18px;}
QMenu::item:selected {background: #423369;}
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QTextEdit {
    background: #151b29; border: 1px solid #354057; border-radius: 7px; padding: 6px 9px;
    selection-background-color: #7247dc; min-height: 19px;
}
QComboBox QAbstractItemView {background: #1e2638; selection-background-color: #503686;}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {border-color: #a280f5;}
QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QCheckBox:disabled {color: #8490ad;}
QTabWidget::pane {border: 1px solid #333c51; border-radius: 8px; top: -1px;}
QTabBar::tab {background: #1a2131; color: #c2cbe0; padding: 9px 13px;}
QTabBar::tab:selected {background: #29223f; border-bottom: 2px solid #ad8cff; color: #ffffff;}
QCheckBox {spacing: 8px;}
QCheckBox::indicator {width: 14px; height: 14px; border-radius: 4px; border: 1px solid #606e8e; background: #192133;}
QCheckBox::indicator:checked {background: #a485f8; border-color: #c3adff;}
QCheckBox::indicator:disabled {background: #334059; border-color: #475474;}
QSlider::groove:horizontal {height: 5px; border-radius: 2px; background: #364362;}
QSlider::sub-page:horizontal {background: #a181f7; border-radius: 2px;}
QSlider::handle:horizontal {width: 14px; margin: -5px 0; border-radius: 7px; background: #d6c6ff;}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
    background: #29334a; border-left: 1px solid #354057; width: 19px;
}
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {background: #485779;}
QSpinBox::up-button, QDoubleSpinBox::up-button {border-top-right-radius: 6px;}
QSpinBox::down-button, QDoubleSpinBox::down-button {border-bottom-right-radius: 6px;}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {image: url("@ASSETS@/spin-up.png"); width: 8px; height: 5px;}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {image: url("@ASSETS@/spin-down.png"); width: 8px; height: 5px;}
QSpinBox::up-button:disabled, QSpinBox::down-button:disabled,
QDoubleSpinBox::up-button:disabled, QDoubleSpinBox::down-button:disabled {background: #20273a;}
""".replace("@ASSETS@", ASSETS)
