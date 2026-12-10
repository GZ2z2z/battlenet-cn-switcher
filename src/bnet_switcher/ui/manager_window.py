from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from bnet_switcher.autostart import (
    create_desktop_shortcut,
    is_autostart_enabled,
    set_autostart_enabled,
)
from bnet_switcher.models import AccountProfile, AppSettings
from bnet_switcher.ui.theme import BLIZZARD_QSS, create_app_icon


class ProfileEditDialog(QDialog):
    """Dialog to enter or edit alias, BattleTag, and optional notes."""

    def __init__(
        self,
        title: str,
        alias: str = "",
        battletag: str = "",
        note: str = "",
        hint: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowIcon(create_app_icon())
        self.setStyleSheet(BLIZZARD_QSS)
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)

        self.alias_edit = QLineEdit(alias)
        self.alias_edit.setPlaceholderText("例如：小号 / 炉石大号")
        form.addRow("账号备注名*：", self.alias_edit)

        self.tag_edit = QLineEdit(battletag)
        self.tag_edit.setPlaceholderText("例如：迪亚波罗#53917（选填）")
        form.addRow("战网昵称：", self.tag_edit)

        self.note_edit = QLineEdit(note)
        self.note_edit.setPlaceholderText("备注说明（选填）")
        form.addRow("备注：", self.note_edit)

        if hint:
            hint_lbl = QLabel(hint)
            hint_lbl.setStyleSheet("color: #8fa3c4; font-size: 12px;")
            hint_lbl.setWordWrap(True)
            form.addRow("识别账号：", hint_lbl)

        layout.addLayout(form)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("确定保存")
        ok_btn.setObjectName("primaryBtn")
        ok_btn.clicked.connect(self._on_accept)
        btns.addWidget(cancel_btn)
        btns.addWidget(ok_btn)
        layout.addLayout(btns)

    def _on_accept(self) -> None:
        if not self.alias_edit.text().strip() and not self.tag_edit.text().strip():
            QMessageBox.warning(self, "提示", "请至少填写“显示名称”或“战网昵称”。")
            return
        self.accept()

    def values(self) -> tuple[str, str, str]:
        alias = self.alias_edit.text().strip() or self.tag_edit.text().strip()
        return alias, self.tag_edit.text().strip(), self.note_edit.text().strip()


class AccountManagerWindow(QMainWindow):
    """Main management and settings window."""

    switch_requested = Signal(str)
    capture_requested = Signal()
    add_new_requested = Signal()
    edit_requested = Signal(str, str, str, str)
    move_requested = Signal(str, int)
    delete_requested = Signal(str)
    launch_bnet_requested = Signal()
    settings_changed = Signal(AppSettings)
    reset_overlay_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("国服暴雪战网多用户切换器")
        self.setWindowIcon(create_app_icon())
        self.setStyleSheet(BLIZZARD_QSS)
        self.resize(680, 520)

        self._profiles: list[AccountProfile] = []
        self._active_id: str | None = None
        self._is_busy = False

        self._build_ui()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header status banner
        top_bar = QHBoxLayout()
        self.status_label = QLabel("当前状态：就绪")
        self.status_label.setStyleSheet("color: #9dc6ff; font-size: 13px; font-weight: 600;")
        top_bar.addWidget(self.status_label, 1)

        self.launch_bnet_btn = QPushButton("启动战网")
        self.launch_bnet_btn.clicked.connect(self.launch_bnet_requested.emit)
        top_bar.addWidget(self.launch_bnet_btn)
        root.addLayout(top_bar)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # Tab 1: Accounts
        acc_tab = QWidget()
        acc_layout = QVBoxLayout(acc_tab)
        acc_layout.setContentsMargins(12, 12, 12, 12)
        acc_layout.setSpacing(10)

        action_bar = QHBoxLayout()
        self.btn_capture = QPushButton("保存当前已登录账号")
        self.btn_capture.setObjectName("primaryBtn")
        self.btn_capture.clicked.connect(self.capture_requested.emit)
        action_bar.addWidget(self.btn_capture)

        self.btn_add_new = QPushButton("＋ 登录并添加新账号")
        self.btn_add_new.clicked.connect(self.add_new_requested.emit)
        action_bar.addWidget(self.btn_add_new)
        action_bar.addStretch()
        acc_layout.addLayout(action_bar)

        body = QHBoxLayout()
        self.list_widget = QListWidget()
        self.list_widget.itemDoubleClicked.connect(self._on_double_click)
        self.list_widget.currentRowChanged.connect(self._update_item_buttons)
        body.addWidget(self.list_widget, 1)

        side_btns = QVBoxLayout()
        side_btns.setSpacing(8)
        self.btn_switch = QPushButton("立即切换到该号")
        self.btn_switch.setObjectName("primaryBtn")
        self.btn_switch.clicked.connect(self._on_switch_clicked)
        side_btns.addWidget(self.btn_switch)

        self.btn_edit = QPushButton("编辑名称/备注")
        self.btn_edit.clicked.connect(self._on_edit_clicked)
        side_btns.addWidget(self.btn_edit)

        self.btn_up = QPushButton("上移")
        self.btn_up.clicked.connect(lambda: self._on_move(-1))
        side_btns.addWidget(self.btn_up)

        self.btn_down = QPushButton("下移")
        self.btn_down.clicked.connect(lambda: self._on_move(1))
        side_btns.addWidget(self.btn_down)

        side_btns.addStretch()

        self.btn_delete = QPushButton("删除快照")
        self.btn_delete.setObjectName("dangerBtn")
        self.btn_delete.clicked.connect(self._on_delete_clicked)
        side_btns.addWidget(self.btn_delete)

        body.addLayout(side_btns)
        acc_layout.addLayout(body, 1)

        tip = QLabel(
            "提示：本工具通过隔离战网本地凭证快照实现免密/免扫码无感切换，不修改任何战网安装文件，"
            "因此不会随战网更新而失效。切换时如提示需重新扫码，通常为服务端 Token 过期或异地登录顶号。"
        )
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #7f91ad; font-size: 12px;")
        acc_layout.addWidget(tip)

        self.tabs.addTab(acc_tab, "账号管理")

        # Tab 2: Settings
        set_tab = QWidget()
        set_layout = QVBoxLayout(set_tab)
        set_layout.setContentsMargins(12, 12, 12, 12)
        set_layout.setSpacing(12)

        path_group = QGroupBox("战网路径与绑定")
        path_form = QVBoxLayout(path_group)
        exe_row = QHBoxLayout()
        self.exe_edit = QLineEdit()
        self.exe_edit.setPlaceholderText("留空则自动检测 C:\\Program Files (x86)\\Battle.net\\Battle.net.exe")
        browse_btn = QPushButton("浏览...")
        browse_btn.clicked.connect(self._browse_exe)
        exe_row.addWidget(self.exe_edit, 1)
        exe_row.addWidget(browse_btn)
        path_form.addLayout(exe_row)

        self.chk_autostart = QCheckBox("开机后台监听战网打开（不推荐，默认关闭，推荐直接用桌面联动快捷方式）")
        self.chk_auto_launch = QCheckBox("启动切换器时若战网未运行，自动拉起战网（快捷方式接管必需）")
        self.chk_bind_exit = QCheckBox("战网退出后自动静默退出本工具（切号重启战网期间保持运行）")
        self.chk_auto_sync = QCheckBox("每次切号前自动回写更新当前账号最新登录凭证（延长免扫码有效期）")
        path_form.addWidget(self.chk_autostart)
        path_form.addWidget(self.chk_auto_launch)
        path_form.addWidget(self.chk_bind_exit)
        path_form.addWidget(self.chk_auto_sync)

        shortcut_row = QHBoxLayout()
        desktop_lnk_btn = QPushButton("在桌面创建“暴雪战网(多用户切换)”快捷方式")
        desktop_lnk_btn.clicked.connect(self._create_desktop_shortcut)
        shortcut_row.addWidget(desktop_lnk_btn)
        shortcut_row.addStretch()
        path_form.addLayout(shortcut_row)
        set_layout.addWidget(path_group)

        behavior_group = QGroupBox("悬浮按钮与游戏冲突策略")
        beh_form = QFormLayout(behavior_group)
        beh_form.setSpacing(10)

        self.chk_overlay = QCheckBox("在战网窗口右上角显示“切换账号”悬浮按钮（可左键拖动微调位置）")
        beh_form.addRow(self.chk_overlay)

        self.game_policy_combo = QComboBox()
        self.game_policy_combo.addItem("检测到游戏正在运行时弹出询问", "ask")
        self.game_policy_combo.addItem("仅重启战网客户端，保留正在运行的游戏", "keep_game")
        self.game_policy_combo.addItem("切号时自动关闭正在运行的暴雪游戏", "close_game")
        beh_form.addRow("游戏运行中切号：", self.game_policy_combo)

        overlay_row = QHBoxLayout()
        reset_pos_btn = QPushButton("重置悬浮按钮到战网右上角默认位置")
        reset_pos_btn.clicked.connect(self.reset_overlay_requested.emit)
        overlay_row.addWidget(reset_pos_btn)
        overlay_row.addStretch()
        beh_form.addRow(overlay_row)

        set_layout.addWidget(behavior_group)

        save_row = QHBoxLayout()
        save_row.addStretch()
        save_settings_btn = QPushButton("保存设置")
        save_settings_btn.setObjectName("primaryBtn")
        save_settings_btn.clicked.connect(self._emit_settings)
        save_row.addWidget(save_settings_btn)
        set_layout.addLayout(save_row)
        set_layout.addStretch()

        self.tabs.addTab(set_tab, "绑定与设置")

    def refresh(
        self,
        profiles: list[AccountProfile],
        active_profile_id: str | None,
        settings: AppSettings,
        status_text: str,
        is_busy: bool = False,
    ) -> None:
        self._profiles = list(profiles)
        self._active_id = active_profile_id
        self._is_busy = is_busy

        self.status_label.setText(status_text)

        selected_id = self._selected_profile_id()
        self.list_widget.clear()
        restore_row = 0
        for idx, p in enumerate(self._profiles):
            is_active = p.profile_id == active_profile_id
            badge = " [当前登录]" if is_active else ""
            title_text, sub_text = p.card_labels()
            sub = f" | {sub_text}" if sub_text else ""
            note = f" — {p.note}" if p.note else ""
            item = QListWidgetItem(f"{'●' if is_active else '○'} {title_text}{badge}{sub}{note}")
            item.setData(Qt.ItemDataRole.UserRole, p.profile_id)
            self.list_widget.addItem(item)
            if p.profile_id == selected_id:
                restore_row = idx

        if self._profiles:
            self.list_widget.setCurrentRow(restore_row)

        self.exe_edit.setText(settings.battlenet_exe_path)
        self.chk_autostart.setChecked(is_autostart_enabled())
        self.chk_auto_launch.setChecked(settings.auto_launch_battlenet_on_start)
        self.chk_bind_exit.setChecked(settings.bind_exit_with_battlenet)
        self.chk_auto_sync.setChecked(settings.auto_sync_before_switch)
        self.chk_overlay.setChecked(settings.overlay_anchor.enabled)
        policy_idx = self.game_policy_combo.findData(settings.game_running_policy)
        if policy_idx >= 0:
            self.game_policy_combo.setCurrentIndex(policy_idx)

        self._settings_snapshot = settings
        self._update_item_buttons()

    def _selected_profile_id(self) -> str | None:
        item = self.list_widget.currentItem()
        if item is None:
            return None
        val = item.data(Qt.ItemDataRole.UserRole)
        return str(val) if val else None

    def _update_item_buttons(self) -> None:
        has_sel = self._selected_profile_id() is not None
        enabled = not self._is_busy
        self.btn_capture.setEnabled(enabled)
        self.btn_add_new.setEnabled(enabled)
        self.btn_switch.setEnabled(enabled and has_sel)
        self.btn_edit.setEnabled(enabled and has_sel)
        self.btn_up.setEnabled(enabled and has_sel)
        self.btn_down.setEnabled(enabled and has_sel)
        self.btn_delete.setEnabled(enabled and has_sel)

    def _on_double_click(self, item: QListWidgetItem) -> None:
        if self._is_busy:
            return
        pid = item.data(Qt.ItemDataRole.UserRole)
        if pid:
            self.switch_requested.emit(str(pid))

    def _on_switch_clicked(self) -> None:
        pid = self._selected_profile_id()
        if pid:
            self.switch_requested.emit(pid)

    def _on_edit_clicked(self) -> None:
        pid = self._selected_profile_id()
        if not pid:
            return
        prof = next((p for p in self._profiles if p.profile_id == pid), None)
        if prof is None:
            return
        dlg = ProfileEditDialog(
            "编辑账号信息",
            alias=prof.alias,
            battletag=prof.battletag,
            note=prof.note,
            hint=prof.account_hint,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            alias, tag, note = dlg.values()
            self.edit_requested.emit(pid, alias, tag, note)

    def _on_move(self, delta: int) -> None:
        pid = self._selected_profile_id()
        if pid:
            self.move_requested.emit(pid, delta)

    def _on_delete_clicked(self) -> None:
        pid = self._selected_profile_id()
        if not pid:
            return
        prof = next((p for p in self._profiles if p.profile_id == pid), None)
        if prof is None:
            return
        ret = QMessageBox.question(
            self,
            "确认删除",
            f"确定要移除账号 [{prof.display_title}] 的本地登录快照吗？\n（仅移除切换器快照，不会影响暴雪账号本身）",
        )
        if ret == QMessageBox.StandardButton.Yes:
            self.delete_requested.emit(pid)

    def _browse_exe(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 Battle.net.exe",
            r"C:\Program Files (x86)\Battle.net",
            "Battle.net (Battle.net.exe);;Executable (*.exe)",
        )
        if path:
            self.exe_edit.setText(path)

    def _create_desktop_shortcut(self) -> None:
        try:
            lnk = create_desktop_shortcut(self.exe_edit.text().strip())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "创建失败", f"无法创建桌面快捷方式：{exc}")
            return
        QMessageBox.information(self, "已创建", f"已在桌面创建快捷方式：\n{lnk}")

    def _emit_settings(self) -> None:
        set_autostart_enabled(self.chk_autostart.isChecked())
        anchor = self._settings_snapshot.overlay_anchor
        anchor.enabled = self.chk_overlay.isChecked()
        updated = AppSettings(
            battlenet_exe_path=self.exe_edit.text().strip(),
            bind_exit_with_battlenet=self.chk_bind_exit.isChecked(),
            auto_launch_battlenet_on_start=self.chk_auto_launch.isChecked(),
            game_running_policy=str(self.game_policy_combo.currentData()),
            auto_sync_before_switch=self.chk_auto_sync.isChecked(),
            overlay_anchor=anchor,
        )
        self.settings_changed.emit(updated)
        QMessageBox.information(self, "已保存", "绑定与切换设置已保存生效。")
