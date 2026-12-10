from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

BLIZZARD_QSS = """
QWidget {
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    color: #e6ecf5;
}
QMainWindow, QDialog {
    background-color: #151922;
}
QGroupBox {
    background-color: #1b212d;
    border: 1px solid #2b3446;
    border-radius: 8px;
    margin-top: 12px;
    padding: 12px;
    font-weight: 600;
    color: #b7c5dc;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
QPushButton {
    background-color: #252e3f;
    border: 1px solid #354259;
    border-radius: 6px;
    padding: 6px 14px;
    color: #e6ecf5;
    font-size: 13px;
}
QPushButton:hover {
    background-color: #2f3b52;
    border-color: #4c6082;
}
QPushButton:pressed {
    background-color: #1f2736;
}
QPushButton:disabled {
    background-color: #1b202b;
    color: #677389;
    border-color: #252c3b;
}
QPushButton#primaryBtn {
    background-color: #0074e0;
    border-color: #148eff;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#primaryBtn:hover {
    background-color: #148eff;
}
QPushButton#dangerBtn {
    background-color: #3a2026;
    border-color: #6b303a;
    color: #ff9aa8;
}
QPushButton#dangerBtn:hover {
    background-color: #502730;
}
QLineEdit, QComboBox {
    background-color: #10141c;
    border: 1px solid #2e384b;
    border-radius: 6px;
    padding: 6px 10px;
    color: #e6ecf5;
    selection-background-color: #0074e0;
}
QLineEdit:focus, QComboBox:focus {
    border-color: #148eff;
}
QListWidget {
    background-color: #10141c;
    border: 1px solid #2a3344;
    border-radius: 8px;
    padding: 6px;
    outline: none;
}
QListWidget::item {
    border-radius: 6px;
    padding: 8px 10px;
    margin: 2px 0;
}
QListWidget::item:selected {
    background-color: #1e2d44;
    border: 1px solid #0074e0;
}
QListWidget::item:hover:!selected {
    background-color: #19202e;
}
QCheckBox {
    spacing: 8px;
    color: #d6e0f0;
}
QTabWidget::pane {
    border: 1px solid #2b3446;
    border-radius: 8px;
    background-color: #151922;
    top: -1px;
}
QTabBar::tab {
    background-color: #1b212d;
    border: 1px solid #2b3446;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 8px 16px;
    margin-right: 4px;
    color: #9aa9c1;
}
QTabBar::tab:selected {
    background-color: #151922;
    color: #ffffff;
    border-color: #0074e0;
    font-weight: 600;
}
"""


def create_app_icon(size: int = 64) -> QIcon:
    """Render a crisp Blizzard-blue switcher emblem icon without external assets."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Dark circular badge
    painter.setPen(QPen(QColor("#148eff"), max(2, size // 16)))
    painter.setBrush(QColor("#111927"))
    margin = size // 10
    painter.drawEllipse(margin, margin, size - margin * 2, size - margin * 2)

    # Stylized dual-orbit switch arcs
    pen = QPen(QColor("#38a8ff"), max(2, size // 12))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    pad = size * 0.27
    painter.drawArc(int(pad), int(pad), int(size - pad * 2), int(size - pad * 2), 30 * 16, 140 * 16)
    painter.drawArc(int(pad), int(pad), int(size - pad * 2), int(size - pad * 2), 210 * 16, 140 * 16)

    # Center node
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#4ade80"))
    r = max(3, size // 10)
    painter.drawEllipse(size // 2 - r, size // 2 - r, r * 2, r * 2)

    painter.end()
    return QIcon(pixmap)
