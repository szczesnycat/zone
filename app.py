"""Zone — честный игровой режим. Made by The_Histi"""
import os
import sys
import time

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel,
                               QMainWindow, QMenu, QMessageBox, QPushButton, QSystemTrayIcon, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

import core

BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
VERSION = "1.1"
ACTIONS = [("keep", "Не трогать"), ("pause", "Пауза"), ("close", "Закрыть")]

QSS = """
* { font-family: 'Segoe UI'; font-size: 13px; color: #d8dce4; }
QMainWindow, QWidget#root { background: #14161b; }
QLabel#title { font-size: 20px; font-weight: 600; }
QLabel#status { color: #8b93a3; }
QLabel#hint { color: #6b7280; font-size: 12px; }
QPushButton#big { background: #262a33; border: 0; border-radius: 8px; padding: 14px; font-size: 15px; font-weight: 600; }
QPushButton#big:hover { background: #2f3440; }
QPushButton#big[on="true"] { background: #3ecf8e; color: #0d1a13; }
QTableWidget { background: #1a1d23; border: 0; border-radius: 8px; gridline-color: transparent; }
QTableWidget::item { padding: 4px 8px; border-bottom: 1px solid #22262e; }
QHeaderView::section { background: #1a1d23; color: #6b7280; border: 0; padding: 6px 8px; }
QComboBox { background: #262a33; border: 0; border-radius: 5px; padding: 3px 8px; }
QComboBox QAbstractItemView { background: #262a33; selection-background-color: #3a404d; }
QCheckBox::indicator { width: 16px; height: 16px; }
"""


class Watcher(QThread):
    """Looks for a running game off the GUI thread (a full process scan takes ~0.1 s)."""
    found = Signal(object)
    focus = Signal(int)

    def __init__(self, parent, cfg):
        super().__init__(parent)
        self.cfg = cfg
        self.dirs = core.game_folders(); self.dirs_at = time.time()

    def run(self):
        while not self.isInterruptionRequested():
            if time.time() - self.dirs_at > 300:   # pick up games installed while Zone sits in the tray
                self.dirs = core.game_folders(); self.dirs_at = time.time()
            try:
                if self.cfg["auto"]:                   # nothing to look for when auto mode is off
                    self.found.emit(core.running_game(self.dirs))
            except Exception as e:  # noqa: BLE001 - never let the watcher die
                core.log.warning("watcher: %s", e)
            for i in range(40):
                if self.isInterruptionRequested():
                    return
                if i % 10 == 0:                        # once a second: which window is in front
                    self.focus.emit(core.foreground_pid())
                self.msleep(100)


def mb(b):
    return f"{b / 2**20:,.0f} МБ".replace(",", " ")


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.mode = core.GameMode()
        self.cfg = self.mode.cfg
        self.dirs = core.game_folders()
        self.auto_game = None
        self.snoozed = None
        self.shown = None
        self.thaw_tried = set()
        self.gone_since = None          # when the game disappeared (debounce: launcher -> game restarts)
        self.dirs_at = time.time()
        self.setWindowTitle("Zone")
        self.setWindowIcon(QIcon(os.path.join(BASE, "zone.ico")))
        self.resize(520, 620)

        root = QWidget(objectName="root"); self.setCentralWidget(root)
        v = QVBoxLayout(root); v.setContentsMargins(20, 18, 20, 14); v.setSpacing(12)
        v.addWidget(QLabel("Zone", objectName="title"))
        self.status = QLabel(objectName="status"); v.addWidget(self.status)

        self.big = QPushButton(objectName="big"); self.big.clicked.connect(self.toggle); v.addWidget(self.big)

        self.auto = QCheckBox("Включать само, когда запускаю игру, и выключать после")
        self.auto.setChecked(self.cfg["auto"]); self.auto.toggled.connect(lambda x: self._set("auto", x))
        v.addWidget(self.auto)
        self.boot = QCheckBox("Запускаться вместе с Windows (тихо, в трее)")
        self.boot.setChecked(core.autostart_enabled()); self.boot.toggled.connect(self._autostart)
        v.addWidget(self.boot)

        v.addWidget(QLabel("Что делать с программами на время игры:"))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Программа", "Память", ""])
        self.table.verticalHeader().hide(); self.table.setShowGrid(False)
        self.table.setSelectionMode(QTableWidget.NoSelection); self.table.setFocusPolicy(Qt.NoFocus)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.Fixed); self.table.setColumnWidth(2, 136)
        v.addWidget(self.table, 1)
        self.empty = QLabel("Торренты, облака (OneDrive, Яндекс Диск, Dropbox) и тяжёлые программы появятся "
                            "в списке сами, как только запустишь их. Сейчас ставить на паузу нечего.",
                            objectName="hint", wordWrap=True)
        v.addWidget(self.empty)
        v.addWidget(QLabel("Пауза — программа замораживается, а не закрывается: не ест процессор, диск и интернет, "
                           "а после игры продолжает с того же места. Закрыть — только для того, что не жалко.",
                           objectName="hint", wordWrap=True))

        for key, text in (("power", "Схема питания «Высокая производительность»"),
                          ("gamemode", "Включить игровой режим Windows")):
            c = QCheckBox(text); c.setChecked(self.cfg[key])
            c.toggled.connect(lambda x, k=key: self._set(k, x)); v.addWidget(c)

        foot = QHBoxLayout()
        foot.addWidget(QLabel("Паузу и настройки Zone возвращает сам. Закрытое — нет.", objectName="hint"))
        foot.addStretch(); foot.addWidget(QLabel(f"v{VERSION} · Made by The_Histi", objectName="hint"))
        v.addLayout(foot)

        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        m = QMenu(); a = QAction("Открыть", self); a.triggered.connect(self.showNormal); m.addAction(a)
        q = QAction("Выход", self); q.triggered.connect(self.quit); m.addAction(q)
        self.tray.setContextMenu(m); self.tray.activated.connect(lambda r: self.showNormal() if r == QSystemTrayIcon.Trigger else None)
        self.tray.setToolTip("Zone"); self.tray.show()

        self.refresh_apps(force=True); self.render()
        self.game = None
        self.watcher = Watcher(self, self.cfg); self.watcher.found.connect(self._on_scan)
        self.watcher.focus.connect(self._on_focus); self.watcher.start()
        self.apps_timer = QTimer(self, interval=15000, timeout=self.refresh_apps); self.apps_timer.start()
        QTimer.singleShot(500, self._startup_report)

    def _startup_report(self):
        if self.mode.errors:
            self._report()
        elif self.mode.recovered:
            self.tray.showMessage("Zone", "Прошлый раз Zone закрылся посреди игры. Всё разморозил и вернул.",
                                  QSystemTrayIcon.Information, 5000)

    # ------------------------------------------------------------------ helpers
    def _set(self, key, val):
        self.cfg[key] = val; core.save_cfg(self.cfg)

    def refresh_apps(self, force=False):
        if self.mode.on or (not force and not self.isVisible()):   # frozen while on; no work when hidden
            return
        apps = core.background_apps(self.dirs)
        act = lambda n, a: self.cfg["actions"].get(n, a["default"])
        order = sorted(apps.items(), key=lambda kv: (act(*kv) == "keep", kv[1]["group"] == "Другое", -kv[1]["ram"]))
        names = [n for n, _ in order]
        if names == self.shown:              # same programs: only update memory, don't rebuild the combos
            for r, (_, a) in enumerate(order):
                self.table.item(r, 1).setText(mb(a["ram"]))
            return
        self.shown = names
        self.empty.setVisible(not any(a["default"] == "pause" or n in self.cfg["actions"] for n, a in order))
        self.table.setRowCount(len(order))
        for r, (name, a) in enumerate(order):
            item = QTableWidgetItem(f"{name}   ·  {a['group']}" if a["group"] != "Другое" else name)
            self.table.setItem(r, 0, item)
            ram = QTableWidgetItem(mb(a["ram"])); ram.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(r, 1, ram)
            box = QComboBox(); box.setMinimumWidth(118)
            for key, text in ACTIONS:
                box.addItem(text, key)
            box.setCurrentIndex([k for k, _ in ACTIONS].index(self.cfg["actions"].get(name, a["default"])))
            box.currentIndexChanged.connect(lambda _, n=name, b=box: self._set_action(n, b.currentData()))
            self.table.setCellWidget(r, 2, box)

    def _autostart(self, on):
        if not core.set_autostart(on):
            self.boot.blockSignals(True); self.boot.setChecked(not on); self.boot.blockSignals(False)
            self.tray.showMessage("Zone", "Не получилось изменить автозапуск", QSystemTrayIcon.Warning, 3000)

    def _report(self):
        if self.mode.notes and self.mode.on:
            self.tray.showMessage("Zone", "; ".join(self.mode.notes), QSystemTrayIcon.Information, 5000)
        if not self.mode.on and self.mode.after_notes:
            self.tray.showMessage("Zone", "; ".join(self.mode.after_notes), QSystemTrayIcon.Information, 5000)
            self.mode.after_notes = []
        if self.mode.errors:
            self.tray.showMessage("Zone", "Не удалось вернуть: " + ", ".join(self.mode.errors) +
                                  ". Попробую ещё раз при следующем запуске.", QSystemTrayIcon.Warning, 6000)

    def _set_action(self, name, action):
        group = core.KNOWN.get(name, ("Другое",))[0]
        if action != "keep" and group == "Другое":
            QMessageBox.information(self, "Zone", f"{name} — программа, которую Zone не знает.\n\n"
                                    "Если это антивирус, VPN, удалённый доступ, запись экрана или голосовой чат — "
                                    "на паузе они потеряют связь. Ставь паузу только тому, в чём уверен.")
        self.cfg["actions"][name] = action; core.save_cfg(self.cfg)

    def render(self):
        on = self.mode.on
        self.big.setText("Игровой режим включён — выключить" if on else "Включить игровой режим")
        self.big.setProperty("on", on); self.big.style().unpolish(self.big); self.big.style().polish(self.big)
        self.table.setEnabled(not on)
        if on:
            st = self.mode.state
            game = st.get("game") or "вручную"
            paused = len({n for _, n, _ in st["paused"]})
            self.status.setText(f"Игра: {game} · на паузе программ: {paused} · закрыто: {len(st['closed'])}")
        else:
            self.status.setText("Выключен. Ждёт запуска игры." if self.cfg["auto"] else "Выключен.")

    def toggle(self, game=None):
        if self.mode.on:
            g = self.game
            if g:                         # turned off by hand mid-game: don't switch back on for this game
                self.snoozed = g[1]
            self.mode.disable(); self.auto_game = None; self.gone_since = None
            self._report()
            self.refresh_apps()
        else:
            self.thaw_tried = set()
            self.mode.enable(game if isinstance(game, str) else None)
            self._report()
        self.render()

    def _on_focus(self, pid):
        if not self.mode.on or not pid:
            return
        if pid in {p for p, _, _ in self.mode.state["paused"]} and pid not in self.thaw_tried:
            self.thaw_tried.add(pid)                  # if resume fails, don't retry and nag every second
            name = self.mode.thaw(pid)
            if name:
                self.tray.showMessage("Zone", f"Ты переключился на {name} — разморозил его до конца игры.",
                                      QSystemTrayIcon.Information, 3000)
                self.render()

    def _on_scan(self, g):
        self.game = g; self.dirs = self.watcher.dirs
        self.tick()

    def tick(self):
        g = self.game
        if g:
            self.gone_since = None
        if self.snoozed and (not g or g[1] != self.snoozed):
            self.snoozed = None
        if g and not self.mode.on and g[1] != self.snoozed and self.cfg["auto"]:
            # notify first: right after enabling, Windows notifications are muted
            self.tray.showMessage("Zone", f"{g[0]}: игровой режим включён", QSystemTrayIcon.Information, 2500)
            self.toggle(g[0])
            self.auto_game = g[1]
        elif self.mode.on and self.auto_game and not g:
            self.gone_since = self.gone_since or time.time()
            if time.time() - self.gone_since < 15:  # wait: the game may be restarting its exe
                return
            self.auto_game = None
            self.toggle()
            self.tray.showMessage("Zone", "Игра закрыта, всё вернул как было", QSystemTrayIcon.Information, 2500)

    def closeEvent(self, e):            # cross = hide to tray, keep watching for games
        e.ignore(); self.hide()
        if not self.cfg.get("tray_hint_shown"):
            self.tray.showMessage("Zone", "Я в трее и жду игру. Выйти — правый клик по значку → Выход.",
                                  QSystemTrayIcon.Information, 4000)
            self._set("tray_hint_shown", True)

    def showEvent(self, e):
        super().showEvent(e); self.refresh_apps(force=True)

    def quit(self):
        self.watcher.requestInterruption(); self.watcher.wait(1000)
        try:
            self.mode.disable()
        finally:
            self.tray.hide(); QApplication.quit()


def main():
    app = QApplication(sys.argv)
    # one copy only: a second Zone would fight the first over the same programs
    sock = QLocalSocket(); sock.connectToServer("ZoneByTheHisti")
    if sock.waitForConnected(300):
        sock.write(b"show"); sock.flush(); sock.waitForBytesWritten(300)
        return
    QLocalServer.removeServer("ZoneByTheHisti")
    server = QLocalServer(); server.listen("ZoneByTheHisti")
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(QSS)
    w = Main()
    app.aboutToQuit.connect(w.mode.disable)
    app.commitDataRequest.connect(lambda _m: w.mode.disable())   # Windows logoff / shutdown
    server.newConnection.connect(lambda: (server.nextPendingConnection(), w.showNormal(), w.raise_(), w.activateWindow()))
    if "--tray" not in sys.argv:
        w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
