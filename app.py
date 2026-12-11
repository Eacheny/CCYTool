# -*- coding: utf-8 -*-
"""货币速算 - 图形界面（PySide6）：极速浮层 + 主窗口 + 托盘 + 全局热键。"""

import os
import sys
import time
import ctypes
from ctypes import wintypes

from PySide6.QtCore import Qt, QTimer, QAbstractNativeEventFilter, QPoint, QThread, Signal
from PySide6.QtGui import QFont, QCursor, QKeySequence, QShortcut, QIcon, QPixmap, QPainter, QColor
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QLineEdit, QPushButton, QGroupBox, QComboBox, QCheckBox, QSpinBox,
    QTableWidget, QTableWidgetItem, QAbstractItemView, QHeaderView, QMenu,
    QMessageBox, QDialog, QDialogButtonBox, QSystemTrayIcon, QKeySequenceEdit,
)

import core
import ocr


class RatesWorker(QThread):
    """后台拉取实时汇率，避免阻塞界面。"""
    done = Signal(object, object, object)  # rates, updated, error

    def __init__(self, timeout=8, parent=None):
        super().__init__(parent)
        self.timeout = timeout

    def run(self):
        rates, updated, err = core.fetch_live_rates(timeout=self.timeout)
        self.done.emit(rates, updated, err)


# ---- Windows 全局热键 ----
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
HOTKEY_ID_CONVERT = 2
HOTKEY_ID_OCR = 3
VK_MAP = {0x01000000: 0x08, 0x01000004: 0x0D, 0x01000005: 0x09,
          0x01000002: 0x1B, 0x01000003: 0x20}
for _i in range(1, 25):
    VK_MAP[0x01000030 + _i - 1] = 0x70 + _i - 1


def parse_hotkey(seq_text):
    try:
        seq = QKeySequence(seq_text)
        if seq.isEmpty():
            return None, None
        item = seq[0]
        km = item.keyboardModifiers()
        kk = item.key()
        qmods = int(km.value) if hasattr(km, "value") else int(km)
        key = kk.value if hasattr(kk, "value") else int(kk)
        mods = MOD_NOREPEAT
        if qmods & 0x04000000: mods |= MOD_CONTROL
        if qmods & 0x02000000: mods |= MOD_SHIFT
        if qmods & 0x08000000: mods |= MOD_ALT
        if qmods & 0x10000000: mods |= MOD_WIN
        if 0x30 <= key <= 0x5A:
            vk = key
        else:
            vk = VK_MAP.get(key)
        return (mods, vk) if vk else (None, None)
    except Exception:
        return None, None


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callbacks):
        super().__init__()
        # {HOTKEY_ID: callback}
        self.callbacks = callbacks

    def nativeEventFilter(self, eventType, message):
        if eventType == "windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                cb = self.callbacks.get(msg.wParam)
                if cb:
                    cb()
                    return True, 0
        return False, 0


def make_icon(color="#2D7FF9", letter="¥"):
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawEllipse(4, 4, 56, 56)
    p.setPen(QColor("white"))
    p.setFont(QFont("Arial", 30, QFont.Bold))
    p.drawText(pix.rect(), Qt.AlignCenter, letter)
    p.end()
    return QIcon(pix)


class SettingsDialog(QDialog):
    def __init__(self, parent, cfg):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.hotkey_edit = QKeySequenceEdit()
        self.hotkey_edit.setKeySequence(QKeySequence(cfg.get("hotkey", "Ctrl+Shift+M")))
        form.addRow("换算快捷键：", self.hotkey_edit)

        self.ocr_hotkey_edit = QKeySequenceEdit()
        self.ocr_hotkey_edit.setKeySequence(QKeySequence(cfg.get("ocr_hotkey", "Ctrl+Shift+S")))
        form.addRow("截图识别键：", self.ocr_hotkey_edit)

        self.auto_copy_cb = QCheckBox("换算后自动复制人民币到剪贴板")
        self.auto_copy_cb.setChecked(bool(cfg.get("auto_copy", True)))
        form.addRow("", self.auto_copy_cb)

        self.seconds_spin = QSpinBox()
        self.seconds_spin.setRange(1, 30)
        self.seconds_spin.setValue(int(cfg.get("popup_seconds", 4)))
        self.seconds_spin.setSuffix(" 秒")
        form.addRow("浮层停留：", self.seconds_spin)

        self.autostart_cb = QCheckBox("开机自动启动")
        self.autostart_cb.setChecked(bool(cfg.get("autostart", False)))
        form.addRow("", self.autostart_cb)

        # 无单位金额默认货币（极速链路看不到主窗口下拉框，必须能独立指定）
        self.unitless_combo = QComboBox()
        self.unitless_combo.addItem("跟随主窗口当前选择", "follow")
        for code in core.CURRENCY_ORDER:
            self.unitless_combo.addItem("%s %s" % (code, core.CURRENCIES[code][0]), code)
        mode = cfg.get("default_currency_mode", "follow")
        idx = self.unitless_combo.findData(mode)
        self.unitless_combo.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow("无单位数字按哪国算：", self.unitless_combo)

        form.addRow("", QLabel("— 汇率（1 单位外币 = 多少人民币）—"))
        updated = cfg.get("rate_updated_at", "")
        src = "联网更新" if updated else "内置基准"
        self.rate_time_label = QLabel("当前来源：%s%s" % (
            src, ("（%s）" % updated) if updated else ""))
        self.rate_time_label.setStyleSheet("font-size:12px; color:#666;")
        form.addRow("", self.rate_time_label)

        rate_btn_row = QHBoxLayout()
        self.update_rates_btn = QPushButton("联网更新实时汇率")
        self.update_rates_btn.clicked.connect(self.on_update_rates)
        rate_btn_row.addWidget(self.update_rates_btn)
        self.auto_update_cb = QCheckBox("启动时自动更新")
        self.auto_update_cb.setChecked(bool(cfg.get("auto_update_rates", True)))
        rate_btn_row.addWidget(self.auto_update_cb)
        form.addRow("", rate_btn_row)

        self.rate_edits = {}
        for code in core.CURRENCY_ORDER:
            name = core.CURRENCIES[code][0]
            ed = QLineEdit(str(cfg.get("rates", {}).get(code, core.CURRENCIES[code][2])))
            self.rate_edits[code] = ed
            form.addRow("%s (%s)：" % (name, code), ed)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def on_update_rates(self):
        """点击联网更新：后台拉取实时汇率并刷新输入框。"""
        self.update_rates_btn.setEnabled(False)
        self.update_rates_btn.setText("更新中…")
        self._rates_worker = RatesWorker(timeout=8, parent=self)
        self._rates_worker.done.connect(self._on_rates_fetched)
        self._rates_worker.start()

    def _on_rates_fetched(self, rates, updated, err):
        self.update_rates_btn.setEnabled(True)
        self.update_rates_btn.setText("联网更新实时汇率")
        if err:
            QMessageBox.warning(self, core.APP_TITLE, err)
            return
        for code, val in rates.items():
            if code in self.rate_edits:
                self.rate_edits[code].setText(str(val))
        self.rate_time_label.setText("当前来源：联网更新（%s）" % (updated or "实时"))
        self._live_updated = updated
        QMessageBox.information(self, core.APP_TITLE, "汇率已更新为实时值，点「确定」保存。")

    def values(self):
        rates = {}
        for code, ed in self.rate_edits.items():
            try:
                rates[code] = float(ed.text().strip())
            except Exception:
                pass
        result = {
            "hotkey": self.hotkey_edit.keySequence().toString(),
            "ocr_hotkey": self.ocr_hotkey_edit.keySequence().toString(),
            "auto_copy": self.auto_copy_cb.isChecked(),
            "popup_seconds": self.seconds_spin.value(),
            "autostart": self.autostart_cb.isChecked(),
            "default_currency_mode": self.unitless_combo.currentData(),
            "auto_update_rates": self.auto_update_cb.isChecked(),
            "rates": rates,
        }
        if getattr(self, "_live_updated", None):
            result["rate_updated_at"] = self._live_updated
        return result


class Popup(QWidget):
    """无边框置顶浮层，显示极速换算结果。"""

    def __init__(self, app):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.app = app
        self.setStyleSheet("""
            QWidget { background: #1F2430; border-radius: 10px; }
            QLabel { color: #FFFFFF; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(6)
        self.title = QLabel("货币速算")
        self.title.setStyleSheet("font-size:12px; color:#9FB0C8;")
        self.result = QLabel("")
        self.result.setStyleSheet("font-size:20px; font-weight:500; color:#7EE0B0;")
        self.detail = QLabel("")
        self.detail.setStyleSheet("font-size:12px; color:#C8D2E0;")
        layout.addWidget(self.title)
        layout.addWidget(self.result)
        layout.addWidget(self.detail)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.hide)

    def show_results(self, amounts, cfg, text_hint=""):
        if not amounts:
            self.result.setText("未识别到金额")
            self.detail.setText(text_hint or "试试复制带币种的数字，或截图后重试")
        else:
            lines = []
            cny_values = []
            for a in amounts:
                cny = core.to_cny(a["value"], a["currency"], cfg)
                cny_values.append(cny)
                tag = " (按%s)" % a["currency"] if a.get("assumed") and a["currency"] != "CNY" else ""
                lines.append("%s%s → %s" % (a["raw"], tag, core.format_cny(cny)))
            self.result.setText(core.format_cny(cny_values[0]) if cny_values else "")
            self.detail.setText("  |  ".join(lines[:4]))
            if cfg.get("auto_copy", True) and cny_values:
                try:
                    QApplication.clipboard().setText("%.2f" % cny_values[0])
                except Exception:
                    pass
        self.adjustSize()
        # 显示在鼠标附近
        pos = QCursor.pos()
        self.move(pos.x() + 12, pos.y() + 12)
        self.show()
        self.raise_()
        self.activateWindow()
        self.timer.start(int(cfg.get("popup_seconds", 4)) * 1000)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.hide()


class MainWindow(QMainWindow):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.cfg = core.load_config()
        self.setWindowTitle("%s v%s" % (core.APP_TITLE, core.APP_VERSION))
        self.resize(820, 620)
        self.setMinimumSize(640, 480)
        self.history = core.load_history()
        self.hotkey_registered = False
        self.ocr_hotkey_registered = False
        self.tray = None

        self.build_ui()
        self.apply_config()
        self.setup_tray()
        self.hotkey_filter = HotkeyFilter({
            HOTKEY_ID_CONVERT: self.quick_convert,
            HOTKEY_ID_OCR: self.quick_ocr,
        })
        QApplication.instance().installNativeEventFilter(self.hotkey_filter)
        self.register_hotkey(self.cfg.get("hotkey", "Ctrl+Shift+M"))
        self.register_ocr_hotkey(self.cfg.get("ocr_hotkey", "Ctrl+Shift+S"))
        # 启动时异步更新汇率（延迟触发，不阻塞界面出现）
        if self.cfg.get("auto_update_rates", True):
            QTimer.singleShot(400, self._auto_update_rates)

    def _auto_update_rates(self):
        """后台静默更新汇率，失败不影响使用。"""
        self._rates_worker = RatesWorker(timeout=6, parent=self)
        self._rates_worker.done.connect(self._on_rates_updated)
        self._rates_worker.start()

    def _on_rates_updated(self, rates, updated, err):
        if err or not rates:
            return
        self.cfg["rates"] = rates
        self.cfg["rate_updated_at"] = updated
        self.cfg["rates_version"] = core.RATES_VERSION
        core.save_config(self.cfg)
        self.on_text_changed()  # 用新汇率刷新当前结果

    # ---------- 界面 ----------
    def build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        # 输入区
        top = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("输入或粘贴：Rp325,4rb / Rp1,4jt / ฿1,500 …")
        self.input.textChanged.connect(self.on_text_changed)
        self.input.returnPressed.connect(self.on_text_changed)
        top.addWidget(self.input, 4)
        self.ocr_btn = QPushButton("截图识别")
        self.ocr_btn.clicked.connect(self.ocr_clipboard)
        top.addWidget(self.ocr_btn)
        root.addLayout(top)

        hint = QHBoxLayout()
        hint.addWidget(QLabel("支持带单位(rb/jt/K/M)或不带；多个金额逐个列出"))
        self.currency_combo = QComboBox()
        for code in core.CURRENCY_ORDER:
            self.currency_combo.addItem("%s %s" % (code, core.CURRENCIES[code][0]), code)
        hint.addWidget(QLabel("来源货币："))
        hint.addWidget(self.currency_combo)
        self.currency_combo.currentIndexChanged.connect(self.on_currency_changed)
        root.addLayout(hint)

        # 结果表
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["原写法", "标准金额", "币种", "人民币", "备注"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 150)
        self.table.setColumnWidth(2, 70)
        self.table.setColumnWidth(3, 120)
        self.table.setColumnWidth(4, 160)
        self.table.doubleClicked.connect(self.copy_cny_row)
        root.addWidget(self.table, 1)

        # 底部按钮
        bottom = QHBoxLayout()
        self.settings_btn = QPushButton("设置 / 汇率")
        self.settings_btn.clicked.connect(self.open_settings)
        self.quick_btn = QPushButton("极速换算 (剪贴板)")
        self.quick_btn.clicked.connect(self.quick_convert)
        self.clear_btn = QPushButton("清空")
        self.clear_btn.clicked.connect(self.clear_results)
        bottom.addWidget(self.quick_btn)
        bottom.addWidget(self.settings_btn)
        bottom.addWidget(self.clear_btn)
        bottom.addStretch()
        root.addLayout(bottom)

        self.status = QLabel("就绪")
        root.addWidget(self.status)

    def apply_config(self):
        code = self.cfg.get("currency", "IDR")
        idx = self.currency_combo.findData(code)
        if idx >= 0:
            self.currency_combo.setCurrentIndex(idx)

    def on_currency_changed(self):
        self.cfg["currency"] = self.currency_combo.currentData()
        core.save_config(self.cfg)
        self.on_text_changed()

    # ---------- 解析与展示 ----------
    def current_code(self):
        return self.currency_combo.currentData() or "IDR"

    def on_text_changed(self):
        text = self.input.text().strip()
        self.table.setRowCount(0)
        if not text:
            self.status.setText("就绪")
            return
        default_code = core.effective_currency(self.cfg, self.current_code())
        amounts = core.parse_amounts(text, default_code, "auto", ocr=False)
        self.show_amounts(amounts)

    def show_amounts(self, amounts):
        cfg = self.cfg
        for a in amounts:
            cny = core.to_cny(a["value"], a["currency"], cfg)
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(a["raw"]))
            self.table.setItem(row, 1, QTableWidgetItem("{:,.0f}".format(a["value"])))
            self.table.setItem(row, 2, QTableWidgetItem(a["currency"]))
            self.table.setItem(row, 3, QTableWidgetItem(core.format_cny(cny)))
            note = "×%s" % a["unit"] if a["unit"] != 1 else ""
            self.table.setItem(row, 4, QTableWidgetItem(note))
        self.status.setText("识别到 %d 个金额" % len(amounts))
        if amounts:
            self.record_history(amounts)

    def record_history(self, amounts):
        for a in amounts[:10]:
            cny = core.to_cny(a["value"], a["currency"], self.cfg)
            self.history.insert(0, {
                "ts": time.time(), "raw": a["raw"], "value": a["value"],
                "currency": a["currency"], "cny": cny,
            })
        self.history = self.history[:50]
        core.save_history(self.history)

    def copy_cny_row(self, index):
        item = self.table.item(index.row(), 3)
        if item:
            QApplication.clipboard().setText(item.text())
            self.status.setText("已复制：" + item.text())

    def clear_results(self):
        self.input.clear()
        self.table.setRowCount(0)
        self.status.setText("已清空")

    def ocr_clipboard(self):
        text, err = ocr.recognize_clipboard_image()
        if err:
            QMessageBox.information(self, core.APP_TITLE, err)
            return
        self.input.setText(text)
        # 截图来源：启用 OCR 纠错与严格过滤
        default_code = core.effective_currency(self.cfg, self.current_code())
        amounts = core.parse_amounts(text, default_code, "id" if default_code == "IDR" else "auto",
                                     ocr=True, strict=True)
        self.table.setRowCount(0)
        self.show_amounts(amounts)

    # ---------- 极速链路 ----------
    def quick_convert(self):
        """全局热键触发：读剪贴板 -> 解析 -> 浮层 -> 自动复制。"""
        clipboard = QApplication.clipboard()
        text = clipboard.text().strip()
        used_ocr = False
        if not text:
            text, err = ocr.recognize_clipboard_image()
            if err:
                text = ""
            else:
                used_ocr = True
        if not text:
            self.app.popup.show_results([], self.cfg, "剪贴板中没有文字或图片")
            return
        default_code = core.effective_currency(self.cfg, self.current_code())
        amounts = core.parse_amounts(text, default_code,
                                     "id" if default_code == "IDR" else "auto",
                                     ocr=used_ocr, strict=used_ocr)
        self.app.popup.show_results(amounts, self.cfg, text[:60])
        if amounts:
            self.record_history(amounts)

    def quick_ocr(self):
        """截图识别热键：强制从剪贴板取图片做 OCR -> 解析 -> 浮层 -> 自动复制。"""
        text, err = ocr.recognize_clipboard_image()
        if err or not text:
            self.app.popup.show_results([], self.cfg,
                                        err or "剪贴板中没有图片，请先截图")
            return
        default_code = core.effective_currency(self.cfg, self.current_code())
        lang = "id" if default_code == "IDR" else "auto"
        amounts = core.parse_amounts(text, default_code, lang, ocr=True, strict=True)
        self.app.popup.show_results(amounts, self.cfg, text[:60])
        if amounts:
            self.record_history(amounts)

    # ---------- 托盘与热键 ----------
    def setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(make_icon(), self)
        self.tray.setToolTip(core.APP_TITLE)
        menu = QMenu()
        menu.addAction("极速换算 (剪贴板)", self.quick_convert)
        menu.addAction("截图识别", self.quick_ocr)
        menu.addAction("打开主窗口", self.show_window)
        menu.addSeparator()
        menu.addAction("设置", self.open_settings)
        menu.addSeparator()
        menu.addAction("退出", self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: self.show_window() if r == QSystemTrayIcon.Trigger else None)
        self.tray.show()

    def show_window(self):
        self.show()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _register_hotkey(self, seq_text, hotkey_id, attr):
        """通用注册：attr 为实例上记录注册状态的属性名。"""
        if getattr(self, attr):
            user32.UnregisterHotKey(int(self.winId()), hotkey_id)
            setattr(self, attr, False)
        mods, vk = parse_hotkey(seq_text)
        if mods is None:
            return False, "热键格式不支持"
        kernel32.SetLastError(0)
        ok = user32.RegisterHotKey(int(self.winId()), hotkey_id, mods, vk)
        err = kernel32.GetLastError()
        if ok:
            setattr(self, attr, True)
            return True, "已注册"
        return False, ("热键被占用，请换一个" if err == 1409 else "注册失败(错误%d)" % err)

    def register_hotkey(self, seq_text):
        return self._register_hotkey(seq_text, HOTKEY_ID_CONVERT, "hotkey_registered")

    def register_ocr_hotkey(self, seq_text):
        return self._register_hotkey(seq_text, HOTKEY_ID_OCR, "ocr_hotkey_registered")

    def unregister_hotkey(self):
        if self.hotkey_registered:
            user32.UnregisterHotKey(int(self.winId()), HOTKEY_ID_CONVERT)
            self.hotkey_registered = False
        if self.ocr_hotkey_registered:
            user32.UnregisterHotKey(int(self.winId()), HOTKEY_ID_OCR)
            self.ocr_hotkey_registered = False

    @staticmethod
    def set_autostart(enabled):
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Windows\CurrentVersion\Run",
                                 0, winreg.KEY_SET_VALUE)
            path = os.path.abspath(sys.argv[0])
            cmd = '"%s"' % path if getattr(sys, "frozen", False) else '"%s" "%s"' % (sys.executable, path)
            if enabled:
                winreg.SetValueEx(key, "CCYTool", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, "CCYTool")
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
            return True
        except Exception:
            return False

    def open_settings(self):
        dlg = SettingsDialog(self, self.cfg)
        if dlg.exec() == QDialog.Accepted:
            vals = dlg.values()
            old_hotkey = self.cfg.get("hotkey")
            old_ocr_hotkey = self.cfg.get("ocr_hotkey")
            # 校验汇率
            if not vals["rates"]:
                QMessageBox.warning(self, core.APP_TITLE, "汇率必须填数字。")
                return
            # 两个热键不能相同
            if vals["hotkey"] == vals["ocr_hotkey"]:
                QMessageBox.warning(self, core.APP_TITLE, "换算键与截图识别键不能相同。")
                return
            prev_autostart = self.cfg.get("autostart")
            self.cfg.update(vals)
            core.save_config(self.cfg)
            if vals["hotkey"] != old_hotkey:
                ok, msg = self.register_hotkey(vals["hotkey"])
                if not ok:
                    QMessageBox.warning(self, core.APP_TITLE, "换算键：" + msg)
            if vals["ocr_hotkey"] != old_ocr_hotkey:
                ok, msg = self.register_ocr_hotkey(vals["ocr_hotkey"])
                if not ok:
                    QMessageBox.warning(self, core.APP_TITLE, "截图识别键：" + msg)
            if vals["autostart"] != prev_autostart:
                self.set_autostart(vals["autostart"])
            self.status.setText("设置已保存")
            self.on_text_changed()

    def quit_app(self):
        core.save_config(self.cfg)
        self.unregister_hotkey()
        if self.tray:
            self.tray.hide()
        QApplication.instance().quit()

    def closeEvent(self, event):
        core.save_config(self.cfg)
        if self.tray and self.tray.isVisible():
            self.hide()
            event.ignore()
        else:
            self.unregister_hotkey()
            event.accept()


class App(QApplication):
    def __init__(self, argv):
        super().__init__(argv)
        self.setFont(QFont("Microsoft YaHei UI", 9))
        self.popup = Popup(self)
        self.window = MainWindow(self)


def selftest():
    """打包后自检：验证解析与 OCR 在冻结环境可用。"""
    out = []
    try:
        out.append("APP_DIR=" + core.app_dir())
        amounts = core.parse_amounts("Rp325,4rb Rp1,4jt", "IDR", "id")
        out.append("PARSE=" + ",".join("%s:%d" % (a["raw"], a["value"]) for a in amounts))
        out.append("OCR_AVAILABLE=%s" % ocr.is_available())
        if ocr.is_available():
            img = os.path.join(core.app_dir(), "_selftest_img.png")
            if os.path.exists(img):
                text, err = ocr.recognize_file(img)
                out.append("OCR_TEXT=" + repr(text))
                out.append("OCR_ERR=" + repr(err))
        out.append("SELFTEST_OK")
    except Exception as e:
        out.append("SELFTEST_ERROR=" + repr(e))
    try:
        with open(os.path.join(core.app_dir(), "selftest_result.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(out))
    except Exception:
        pass


def main():
    if "--selftest" in sys.argv:
        selftest()
        return
    app = App(sys.argv)
    app.window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
