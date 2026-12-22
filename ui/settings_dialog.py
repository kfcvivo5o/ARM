"""设置窗口：主题（浅色/深色）+ 现有各项配置。"""
from datetime import datetime
from collector.pt import event_mode
from copy import deepcopy
from ui.appearance import Images, selected, commit_config
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox, QTabWidget,
                               QVBoxLayout, QWidget)

ROOT = Path(__file__).resolve().parent.parent
CFG_PATH = ROOT / "config.json"


class ThemeCard(QWidget):
    """一个圆角选项框，只显示文字（不带图标）。"""

    clicked = Signal(str)

    def __init__(self, value: str, label: str, parent=None) -> None:
        super().__init__(parent)
        self.value = value
        self.label = label
        self.selected = False
        self.setFixedSize(96, 46)
        self.setCursor(Qt.PointingHandCursor)

    def set_selected(self, on: bool) -> None:
        if self.selected != on:
            self.selected = on
            self.update()

    def paintEvent(self, _ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        path = QPainterPath()
        path.addRoundedRect(1, 1, w - 2, h - 2, 10, 10)
        # 浅色卡片：白底黑字黑框；深色卡片：深底白字灰框
        if self.value == "light":
            fill = QColor(255, 255, 255)
            text_color = QColor(24, 28, 36)
            border = QColor(60, 66, 78)
        else:
            fill = QColor(28, 31, 38)
            text_color = QColor(238, 242, 248)
            border = QColor(90, 96, 108)
        p.setBrush(fill)
        p.setPen(QColor(70, 130, 240) if self.selected else border)
        p.drawPath(path)
        f = QFont()
        f.setPointSizeF(9.5)
        p.setFont(f)
        p.setPen(text_color)
        p.drawText(self.rect(), Qt.AlignCenter, self.label)
        p.end()

    def mousePressEvent(self, _ev) -> None:  # noqa: N802
        self.clicked.emit(self.value)


class ThemePicker(QWidget):
    """外观：两个选项框，横排，等高。"""

    themes = [("light", "浅色"), ("dark", "深色")]

    def __init__(self, current: str, parent=None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.cards = {}
        for value, label in self.themes:
            card = ThemeCard(value, label)
            card.clicked.connect(self.select)
            self.cards[value] = card
            lay.addWidget(card)
        lay.addStretch(1)
        self.select(current)

    def select(self, value: str) -> None:
        self.current = value
        for v, card in self.cards.items():
            card.set_selected(v == value)

    def value(self) -> str:
        return self.current


class SettingsDialog(QDialog):
    saved = Signal()                # 保存成功后发出，供主程序刷新
    update_action = Signal(str)     # 更新页动作：check / apply / rollback / skip

    def __init__(self, cfg: dict, parent=None, appearance=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.resize(640, 560)
        self.setStyleSheet("""
            QDialog { background-color: #f2f3f6; }
            QLabel { color: #232830; }
            QCheckBox { color: #232830; spacing: 8px; }
            QComboBox, QLineEdit, QSpinBox { background: #ffffff; color: #202630; border: 1px solid #c8ccd4; border-radius: 4px; padding: 2px 4px; }
            QPushButton { background: #ffffff; color: #202630; border: 1px solid #c8ccd4; border-radius: 4px; padding: 4px 14px; }
            QPushButton:hover:enabled { background: #f5f8ff; border-color: #7ea6f4; }
            QPushButton:disabled { background: #eef0f4; color: #9aa3b2; border-color: #dadfe7; }
            QPushButton#primaryUpdateBtn:enabled { background: #2b65d9; color: #ffffff; border-color: #2b65d9; font-weight: 600; }
            QPushButton#primaryUpdateBtn:hover:enabled { background: #2154bc; border-color: #2154bc; }
            QFrame#updateCard { background: #ffffff; border: 1px solid #dce1e8; border-radius: 10px; }
            QLabel#updateStatusBox { background: #f7f9fc; color: #2a3340; border: 1px solid #e2e7ef; border-radius: 6px; padding: 8px 10px; }
        """)
        self.cfg = deepcopy(cfg)

        # 外观
        self.theme = ThemePicker(cfg.get("theme", "light"))

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setVerticalSpacing(8)

        self.log_dir = QLineEdit(cfg.get("log_dir", ""))
        form.addRow("ALAS 日志目录", self.log_dir)

        self.poll = QSpinBox()
        self.poll.setRange(300, 10000)
        self.poll.setSingleStep(100)
        self.poll.setValue(int(cfg.get("poll_ms", 1500)))
        form.addRow("轮询间隔 (ms)", self.poll)

        th = cfg.get("thresholds", {})
        self.yellow = QSpinBox()
        self.yellow.setRange(0, 10_000_000)
        self.yellow.setSingleStep(1000)
        self.yellow.setValue(int(th.get("yellow_low", 105000)))
        form.addRow("黄币预警下限", self.yellow)

        self.ap = QSpinBox()
        self.ap.setRange(0, 100000)
        self.ap.setSingleStep(50)
        self.ap.setValue(int(th.get("ap_total_low", 250)))
        form.addRow("行动力预警下限", self.ap)

        self.oil = QSpinBox()
        self.oil.setRange(0, 1000000)
        self.oil.setSingleStep(500)
        self.oil.setValue(int(th.get("oil_low", 2000)))
        form.addRow("石油预警下限", self.oil)

        ev = cfg.get("event", {})
        self.pt_mode=QComboBox()
        for label,code in (("自动识别活动","auto"),("手动显示","manual"),("关闭","off")):
            self.pt_mode.addItem(label,code)
        self.pt_mode.setCurrentIndex(self.pt_mode.findData(event_mode(ev)))
        form.addRow("活动 PT", self.pt_mode)
        self.event_end=QLineEdit(ev.get("end","") if event_mode(ev)=="manual" else "")
        self.event_end.setPlaceholderText("年-月-日 时:分，留空则一直显示")
        self.event_end.setEnabled(self.pt_mode.currentData()=="manual")
        self.pt_mode.currentIndexChanged.connect(
            lambda _: self.event_end.setEnabled(self.pt_mode.currentData()=="manual"))
        form.addRow("手动显示至", self.event_end)

        pt = cfg.get("pt_ocr", {})
        self.adb = QLineEdit(pt.get("adb", ""))
        form.addRow("adb 路径", self.adb)
        self.serial = QLineEdit(pt.get("serial", ""))
        form.addRow("模拟器序列号", self.serial)
        self.alas_py = QLineEdit(pt.get("alas_python", ""))
        form.addRow("ALAS toolkit python", self.alas_py)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)

        title = QLabel("外观")
        tf = QFont()
        tf.setPointSizeF(10.5)
        tf.setBold(True)
        title.setFont(tf)

        tabs=QTabWidget()
        self.tabs = tabs
        general=QWidget()
        controls=QVBoxLayout(general)
        controls.addLayout(form)
        controls.addStretch(1)
        style=QWidget()
        visual=QVBoxLayout(style)
        visual.addWidget(title)
        visual.addWidget(self.theme)
        self.images=Images(appearance or selected(cfg,""))
        visual.addWidget(self.images)
        visual.addStretch(1)
        self.updates_page = self._build_updates_tab(cfg)
        tabs.addTab(general,"常规")
        tabs.addTab(style,"外观与图片")
        from PySide6.QtWidgets import QScrollArea
        scroll=QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(self.updates_page)
        tabs.addTab(scroll,"更新")
        buttons.button(QDialogButtonBox.Save).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        lay=QVBoxLayout(self)
        lay.addWidget(tabs)
        lay.addWidget(buttons)

    def _build_updates_tab(self, cfg: dict) -> QWidget:
        raw_upd = cfg.get("updates")
        upd = raw_upd if isinstance(raw_upd, dict) else {}

        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(10, 10, 10, 8)
        outer.setSpacing(10)

        bold_font = QFont()
        bold_font.setPointSizeF(10.0)
        bold_font.setBold(True)

        # 卡片 1：更新开关（点击底部“保存”后生效）
        pref_card = QFrame()
        pref_card.setObjectName("updateCard")
        pref_lay = QVBoxLayout(pref_card)
        pref_lay.setContentsMargins(14, 12, 14, 12)
        pref_lay.setSpacing(8)

        pref_title = QLabel("更新选项")
        pref_title.setFont(bold_font)
        pref_lay.addWidget(pref_title)

        self.update_enabled = QCheckBox("每 5 分钟检查程序和活动 PT 更新")
        self.update_enabled.setChecked(True if upd.get("enabled") is None else bool(upd.get("enabled")))
        pref_lay.addWidget(self.update_enabled)

        self.update_auto_pt = QCheckBox("自动应用已验签的 PT 规则，无需重启")
        self.update_auto_pt.setChecked(True if upd.get("auto_pt") is None else bool(upd.get("auto_pt")))
        pref_lay.addWidget(self.update_auto_pt)

        save_note = QLabel("更改以上两个开关后，请点击窗口底部「保存」生效。")
        save_note.setWordWrap(True)
        save_note.setStyleSheet("color: #526477; font-size: 12px;")
        pref_lay.addWidget(save_note)
        outer.addWidget(pref_card)

        # 卡片 2：机制说明（程序仅提示手动去 GitHub 下载；PT 免重启热更新）
        rule_card = QFrame()
        rule_card.setObjectName("updateCard")
        rule_lay = QVBoxLayout(rule_card)
        rule_lay.setContentsMargins(14, 10, 14, 10)
        rule_lay.setSpacing(5)

        rule_title = QLabel("更新方式说明")
        rule_title.setFont(bold_font)
        rule_lay.addWidget(rule_title)

        rule_body = QLabel(
            "• 程序有新版时显示蓝色箭头，点击后可前往 GitHub 下载。\n"
            "• PT 规则更新后立即生效。回退后不会自动装回同一版。"
        )
        rule_body.setWordWrap(True)
        rule_body.setStyleSheet("color: #455468; line-height: 1.4;")
        rule_lay.addWidget(rule_body)
        outer.addWidget(rule_card)

        # 卡片 3：纯文本状态与四个动作按钮
        act_card = QFrame()
        act_card.setObjectName("updateCard")
        act_lay = QVBoxLayout(act_card)
        act_lay.setContentsMargins(14, 12, 14, 12)
        act_lay.setSpacing(10)

        act_title = QLabel("状态与操作")
        act_title.setFont(bold_font)
        act_lay.addWidget(act_title)

        self.update_status = QLabel()
        self.update_status.setObjectName("updateStatusBox")
        self.update_status.setTextFormat(Qt.PlainText)
        self.update_status.setWordWrap(True)
        self.update_status.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.update_status.setMinimumHeight(54)
        self.update_status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        act_lay.addWidget(self.update_status)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(8)

        self.btn_check_update = QPushButton("立即检查")
        self.btn_check_update.setObjectName("primaryUpdateBtn")
        self.btn_check_update.setCursor(Qt.PointingHandCursor)
        self.btn_check_update.clicked.connect(lambda: self.update_action.emit("check"))

        self.btn_apply_pt = QPushButton("应用 PT")
        self.btn_apply_pt.setCursor(Qt.PointingHandCursor)
        self.btn_apply_pt.clicked.connect(lambda: self.update_action.emit("apply"))

        self.btn_rollback_pt = QPushButton("回退 PT")
        self.btn_rollback_pt.setCursor(Qt.PointingHandCursor)
        self.btn_rollback_pt.clicked.connect(self._confirm_rollback_pt)

        self.btn_skip_ver = QPushButton("忽略此版")
        self.btn_skip_ver.setCursor(Qt.PointingHandCursor)
        self.btn_skip_ver.clicked.connect(lambda: self.update_action.emit("skip"))

        for b in (self.btn_check_update, self.btn_apply_pt, self.btn_rollback_pt, self.btn_skip_ver):
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        act_lay.addLayout(btn_row)
        self.btn_release=QPushButton("前往 GitHub 下载新版")
        self.btn_release.clicked.connect(lambda: self.update_action.emit("release"))
        self.btn_release.hide()
        act_lay.addWidget(self.btn_release)
        outer.addWidget(act_card)

        outer.addStretch(1)
        self.set_update_status("点击「立即检查」获取最新程序与 PT 资源状态。")
        return page

    def show_updates(self) -> None:
        self.tabs.setCurrentIndex(2)

    def set_update_status(
        self,
        text: str,
        can_apply: bool = False,
        can_rollback: bool = False,
        can_skip: bool = False,
    ) -> None:
        self.update_status.setTextFormat(Qt.PlainText)
        self.update_status.setText("" if text is None else str(text))
        self.btn_apply_pt.setEnabled(bool(can_apply))
        self.btn_rollback_pt.setEnabled(bool(can_rollback))
        self.btn_skip_ver.setEnabled(bool(can_skip))

    def _confirm_rollback_pt(self) -> None:
        reply = QMessageBox.question(
            self,
            "确认回退 PT",
            "确定要回退到上一版 PT 资源吗？\n回退后无需重启即可立即生效。",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.update_action.emit("rollback")

    def save(self) -> None:
        mode=self.pt_mode.currentData()
        end=self.event_end.text().strip()
        if mode=="manual" and end:
            try:
                if datetime.strptime(end,"%Y-%m-%d %H:%M")<=datetime.now():raise ValueError()
            except ValueError:
                QMessageBox.warning(self,"时间无效","请填写未来的时间（YYYY-MM-DD HH:MM），或留空。")
                return
        cfg = self.cfg
        cfg["theme"] = self.theme.value()
        cfg["log_dir"] = self.log_dir.text().strip()
        cfg["poll_ms"] = int(self.poll.value())
        cfg.setdefault("thresholds", {})
        cfg["thresholds"]["yellow_low"] = int(self.yellow.value())
        cfg["thresholds"]["ap_total_low"] = int(self.ap.value())
        cfg["thresholds"]["oil_low"] = int(self.oil.value())
        cfg.setdefault("event", {})
        cfg["event"]["mode"]=mode
        if mode=="manual":cfg["event"]["end"]=end
        cfg.setdefault("pt_ocr", {})
        cfg["pt_ocr"]["adb"] = self.adb.text().strip()
        cfg["pt_ocr"]["serial"] = self.serial.text().strip()
        cfg["pt_ocr"]["alas_python"] = self.alas_py.text().strip()
        if not isinstance(cfg.get("updates"), dict):
            cfg["updates"] = {}
        cfg["updates"]["enabled"] = bool(self.update_enabled.isChecked())
        cfg["updates"]["auto_pt"] = bool(self.update_auto_pt.isChecked())
        try:
            cfg["appearance"]=self.images.save_copies()
            commit_config(CFG_PATH,cfg)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", str(e))
            return
        self.accept()
        self.saved.emit()
