"""Zone — честный игровой режим. Made by The_Histi"""
import os
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel,
                               QMainWindow, QMenu, QPushButton, QSystemTrayIcon, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

import core

BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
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


def mb(b):
    return f"{b / 2**20:,.0f} МБ".replace(",", " ")


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.mode = core.GameMode()
        self.cfg = self.mode.cfg
        self.dirs = core.game_folders()
        self.auto_game = None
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

        v.addWidget(QLabel("Что делать с программами на время игры:"))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Программа", "Память", ""])
        self.table.verticalHeader().hide(); self.table.setShowGrid(False)
        self.table.setSelectionMode(QTableWidget.NoSelection); self.table.setFocusPolicy(Qt.NoFocus)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        v.addWidget(self.table, 1)
        v.addWidget(QLabel("Пауза — программа замирает и не ест процессор и интернет, после игры продолжает "
                           "с того же места. Закрыть — только для того, что не жалко.", objectName="hint",
                           wordWrap=True))

        for key, text in (("power", "Схема питания «Высокая производительность»"),
                          ("toasts", "Не показывать уведомления Windows"),
                          ("gamemode", "Включить игровой режим Windows")):
            c = QCheckBox(text); c.setChecked(self.cfg[key])
            c.toggled.connect(lambda x, k=key: self._set(k, x)); v.addWidget(c)

        foot = QHBoxLayout()
        foot.addWidget(QLabel("Всё, что Zone меняет, он возвращает обратно.", objectName="hint"))
        foot.addStretch(); foot.addWidget(QLabel("Made by The_Histi", objectName="hint"))
        v.addLayout(foot)

        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        m = QMenu(); a = QAction("Открыть", self); a.triggered.connect(self.showNormal); m.addAction(a)
        q = QAction("Выход", self); q.triggered.connect(self.quit); m.addAction(q)
        self.tray.setContextMenu(m); self.tray.activated.connect(lambda r: self.showNormal() if r == QSystemTrayIcon.Trigger else None)
        self.tray.setToolTip("Zone"); self.tray.show()

        self.refresh_apps(); self.render()
        self.timer = QTimer(self, interval=3000, timeout=self.tick); self.timer.start()
        self.apps_timer = QTimer(self, interval=15000, timeout=self.refresh_apps); self.apps_timer.start()

    # ------------------------------------------------------------------ helpers
    def _set(self, key, val):
        self.cfg[key] = val; core.save_cfg(self.cfg)

    def refresh_apps(self):
        if self.mode.on:          # while paused, the list is frozen on purpose
            return
        apps = core.background_apps(self.dirs)
        order = sorted(apps.items(), key=lambda kv: (kv[1]["group"] == "Другое", -kv[1]["ram"]))
        self.table.setRowCount(len(order))
        for r, (name, a) in enumerate(order):
            item = QTableWidgetItem(f"{name}   ·  {a['group']}" if a["group"] != "Другое" else name)
            self.table.setItem(r, 0, item)
            ram = QTableWidgetItem(mb(a["ram"])); ram.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(r, 1, ram)
            box = QComboBox()
            for key, text in ACTIONS:
                box.addItem(text, key)
            box.setCurrentIndex([k for k, _ in ACTIONS].index(self.cfg["actions"].get(name, a["default"])))
            box.currentIndexChanged.connect(lambda _, n=name, b=box: self._set_action(n, b.currentData()))
            self.table.setCellWidget(r, 2, box)

    def _set_action(self, name, action):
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
            self.mode.disable(); self.auto_game = None
            self.refresh_apps()
        else:
            self.mode.enable(game if isinstance(game, str) else None)
        self.render()

    def tick(self):
        if not self.cfg["auto"]:
            return
        g = core.running_game(self.dirs)
        if g and not self.mode.on:
            self.auto_game = g[1]
            self.toggle(g[0])
            self.tray.showMessage("Zone", f"{g[0]}: игровой режим включён", QSystemTrayIcon.Information, 2500)
        elif self.mode.on and self.auto_game and not g:
            self.toggle()
            self.tray.showMessage("Zone", "Игра закрыта, всё вернул как было", QSystemTrayIcon.Information, 2500)

    def closeEvent(self, e):            # cross = hide to tray, keep watching for games
        e.ignore(); self.hide()

    def quit(self):
        self.mode.disable(); self.tray.hide(); QApplication.quit()


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(QSS)
    w = Main()
    app.aboutToQuit.connect(w.mode.disable)
    if "--tray" not in sys.argv:
        w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
