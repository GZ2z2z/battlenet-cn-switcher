from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from bnet_switcher.models import AccountProfile
from bnet_switcher.win_tracker import apply_non_activating_tool_style, get_window_physical_pos


class _AccountCardRow(QFrame):
    """Clickable dark Blizzard-styled account row without ugly button clipping."""

    clicked = Signal(str)

    def __init__(
        self,
        profile: AccountProfile,
        is_active: bool,
        enabled: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._profile_id = profile.profile_id
        self._enabled = enabled
        self.setObjectName("activeCardRow" if is_active else "accountCardRow")
        self.setProperty("active", is_active)
        if enabled:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(10)

        dot = QLabel()
        dot.setFixedSize(9, 9)
        dot.setStyleSheet(
            "background-color: #4ade80; border-radius: 4px;"
            if is_active
            else "background-color: transparent; border: 2px solid #596982; border-radius: 4px;"
        )
        row.addWidget(dot, 0, Qt.AlignmentFlag.AlignVCenter)

        title_text, sub_text = profile.card_labels()
        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)

        title_lbl = QLabel(title_text)
        title_lbl.setStyleSheet(
            "color: #ffffff; font-size: 13px; font-weight: 600; background: transparent;"
            if is_active
            else "color: #e4ebf5; font-size: 13px; font-weight: 500; background: transparent;"
        )
        text_col.addWidget(title_lbl)

        if sub_text:
            sub_lbl = QLabel(sub_text)
            sub_lbl.setStyleSheet(
                "color: #889bb8; font-size: 11px; background: transparent;"
            )
            text_col.addWidget(sub_lbl)

        row.addLayout(text_col, 1)

        if is_active:
            badge = QLabel("当前")
            badge.setStyleSheet(
                "background-color: rgba(74, 222, 128, 36); color: #4ade80; "
                "border: 1px solid rgba(74, 222, 128, 90); border-radius: 4px; "
                "padding: 2px 6px; font-size: 11px; font-weight: 600;"
            )
            row.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)

        if profile.note:
            self.setToolTip(profile.note)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if (
            self._enabled
            and event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.clicked.emit(self._profile_id)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class AccountPopupMenu(QWidget):
    """Blizzard-themed floating dropdown shown directly beneath the overlay pill."""

    switch_requested = Signal(str)
    capture_requested = Signal()
    add_new_requested = Signal()
    open_manager_requested = Signal()
    closed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.card = QFrame()
        self.card.setObjectName("popupCard")
        self.card.setStyleSheet(
            """
            QFrame#popupCard {
                background-color: #171d28;
                border: 1px solid #32435d;
                border-radius: 10px;
            }
            QLabel#headerLabel {
                color: #8ea3c4;
                font-size: 11px;
                font-weight: 600;
            }
            QFrame#accountCardRow {
                background-color: #1d2534;
                border: 1px solid #2b374d;
                border-radius: 8px;
            }
            QFrame#accountCardRow:hover {
                background-color: #253147;
                border-color: #3d567d;
            }
            QFrame#activeCardRow {
                background-color: #1a2c47;
                border: 1px solid #0074e0;
                border-radius: 8px;
            }
            QPushButton#actionRow {
                background-color: transparent;
                border: none;
                border-radius: 6px;
                padding: 7px 10px;
                text-align: left;
                color: #7cc0ff;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton#actionRow:hover {
                background-color: #222d40;
                color: #a8d5ff;
            }
            QFrame#divider {
                background-color: #293447;
                max-height: 1px;
                min-height: 1px;
            }
            QScrollBar:vertical {
                background: transparent;
                width: 6px;
                margin: 2px 0;
            }
            QScrollBar::handle:vertical {
                background: #384966;
                border-radius: 3px;
                min-height: 24px;
            }
            QScrollBar::handle:vertical:hover {
                background: #4e668e;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
                height: 0px;
                background: transparent;
            }
            """
        )
        outer.addWidget(self.card)

        self.card_layout = QVBoxLayout(self.card)
        self.card_layout.setContentsMargins(10, 10, 10, 10)
        self.card_layout.setSpacing(6)
        self.setFixedWidth(292)

    def populate(
        self,
        profiles: list[AccountProfile],
        active_profile_id: str | None,
        is_busy: bool = False,
    ) -> None:
        while self.card_layout.count():
            item = self.card_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        header = QLabel("国服战网账号切换")
        header.setObjectName("headerLabel")
        header.setContentsMargins(4, 0, 4, 2)
        self.card_layout.addWidget(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            if len(profiles) <= 5
            else Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        list_container = QWidget()
        list_container.setStyleSheet("background: transparent;")
        list_layout = QVBoxLayout(list_container)
        list_layout.setContentsMargins(0, 0, 0, 0)
        list_layout.setSpacing(6)

        if not profiles:
            empty = QLabel("暂无已保存账号\n请先点击下方“保存当前已登录账号”")
            empty.setStyleSheet("color: #7e8da6; font-size: 12px; padding: 14px 8px;")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            list_layout.addWidget(empty)
            scroll_height = 68
        else:
            row_heights: list[int] = []
            for p in profiles:
                is_active = p.profile_id == active_profile_id
                row = _AccountCardRow(p, is_active=is_active, enabled=not is_busy)
                row.clicked.connect(self._on_pick)
                list_layout.addWidget(row)
                row_heights.append(row.sizeHint().height())
            list_layout.activate()
            if len(profiles) <= 5:
                scroll_height = max(56, list_container.sizeHint().height() + 4)
            else:
                visible = row_heights[:5]
                scroll_height = sum(visible) + 6 * (len(visible) - 1) + 4

        scroll.setWidget(list_container)
        scroll.setFixedHeight(scroll_height)
        self.card_layout.addWidget(scroll)

        div = QFrame()
        div.setObjectName("divider")
        self.card_layout.addWidget(div)

        capture_label = "↻ 更新当前账号快照" if active_profile_id else "＋ 保存当前已登录账号"
        btn_capture = QPushButton(capture_label)
        btn_capture.setObjectName("actionRow")
        btn_capture.setEnabled(not is_busy)
        btn_capture.clicked.connect(self._on_capture)
        self.card_layout.addWidget(btn_capture)

        btn_add = QPushButton("＋ 登录并添加新账号")
        btn_add.setObjectName("actionRow")
        btn_add.setEnabled(not is_busy)
        btn_add.clicked.connect(self._on_add_new)
        self.card_layout.addWidget(btn_add)

        btn_mgr = QPushButton("⚙ 管理账号与绑定设置")
        btn_mgr.setObjectName("actionRow")
        btn_mgr.clicked.connect(self._on_open_manager)
        self.card_layout.addWidget(btn_mgr)

        self.adjustSize()

    def _on_pick(self, profile_id: str) -> None:
        self.hide()
        self.switch_requested.emit(profile_id)

    def _on_capture(self) -> None:
        self.hide()
        self.capture_requested.emit()

    def _on_add_new(self) -> None:
        self.hide()
        self.add_new_requested.emit()

    def _on_open_manager(self) -> None:
        self.hide()
        self.open_manager_requested.emit()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        super().hideEvent(event)
        self.closed.emit()


class OverlayPill(QWidget):
    """Non-activating floating pill docked to the Battle.net title bar."""

    clicked = Signal()
    drag_finished = Signal(int, int)
    open_manager_requested = Signal()
    reset_position_requested = Signal()
    hide_overlay_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self._style_applied = False
        self._dragging = False
        self._drag_start_global = QPoint()
        self._drag_moved = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.container = QFrame()
        self.container.setObjectName("pillFrame")
        self.container.setStyleSheet(
            """
            QFrame#pillFrame {
                background-color: rgba(24, 32, 46, 238);
                border: 1px solid #2b4c7e;
                border-radius: 13px;
            }
            QFrame#pillFrame:hover {
                background-color: rgba(31, 43, 64, 250);
                border-color: #148eff;
            }
            """
        )
        pill_layout = QHBoxLayout(self.container)
        pill_layout.setContentsMargins(9, 4, 10, 4)
        pill_layout.setSpacing(6)

        self.dot = QLabel()
        self.dot.setFixedSize(8, 8)
        self.dot.setStyleSheet("background-color: #4ade80; border-radius: 4px;")
        pill_layout.addWidget(self.dot)

        self.label = QLabel("切换账号")
        self.label.setStyleSheet("color: #e6ecf5; font-size: 12px; font-weight: 600;")
        pill_layout.addWidget(self.label)

        self.arrow = QLabel("▾")
        self.arrow.setStyleSheet("color: #8ab4f8; font-size: 11px;")
        pill_layout.addWidget(self.arrow)

        layout.addWidget(self.container)
        self.setToolTip("左键：切换战网账号\n拖动：微调悬浮按钮位置\n右键：管理与设置")
        self.adjustSize()

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        if not self._style_applied:
            apply_non_activating_tool_style(int(self.winId()))
            self._style_applied = True

    def set_status_text(self, text: str, busy: bool = False) -> None:
        display = text if len(text) <= 14 else f"{text[:13]}…"
        self.label.setText(display)
        if busy:
            self.dot.setStyleSheet("background-color: #fbbf24; border-radius: 4px;")
        else:
            self.dot.setStyleSheet("background-color: #4ade80; border-radius: 4px;")
        self.adjustSize()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(255, 255, 255, 12), 1))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 13, 13)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_moved = False
            self._drag_start_global = event.globalPosition().toPoint()
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._show_context_menu()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            cur = event.globalPosition().toPoint()
            delta = cur - self._drag_start_global
            if self._drag_moved or delta.manhattanLength() >= 6:
                self._drag_moved = True
                self.move(self.pos() + delta)
                self._drag_start_global = cur
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            if self._drag_moved:
                phys = get_window_physical_pos(int(self.winId()))
                if phys is not None:
                    self.drag_finished.emit(phys[0], phys[1])
            else:
                self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _show_context_menu(self) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            """
            QMenu {
                background-color: #191f2b;
                border: 1px solid #354560;
                padding: 4px;
                color: #e6ecf5;
            }
            QMenu::item { padding: 6px 14px; border-radius: 4px; }
            QMenu::item:selected { background-color: #243045; }
            """
        )
        act_mgr = QAction("打开账号管理与设置", menu)
        act_reset = QAction("重置悬浮按钮位置", menu)
        act_hide = QAction("隐藏悬浮按钮（可在托盘恢复）", menu)
        act_mgr.triggered.connect(self.open_manager_requested.emit)
        act_reset.triggered.connect(self.reset_position_requested.emit)
        act_hide.triggered.connect(self.hide_overlay_requested.emit)
        menu.addAction(act_mgr)
        menu.addAction(act_reset)
        menu.addSeparator()
        menu.addAction(act_hide)
        menu.exec(QCursor.pos())
