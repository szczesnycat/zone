"""Zone — честный игровой режим. Made by The_Histi"""
import ctypes
import os
import sys
import time

from PySide6.QtCore import (Property, QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, QThread, QTimer,
                            QUrl, Signal)
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QPainter, QPen
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel,
                               QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea, QStackedWidget,
                               QSystemTrayIcon, QVBoxLayout, QWidget)

import boost
import core

BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
VERSION = "1.2"
ACCENT = "#3ecf8e"
ACTIONS = [("keep", "Не трогать"), ("pause", "Пауза"), ("close", "Закрыть")]

QSS = f"""
* {{ font-family: 'Segoe UI'; font-size: 13px; color: #e6e8ec; }}
QMainWindow, #content {{ background: #0f1115; }}
#side {{ background: #13161b; border-right: 1px solid #1f232a; }}
#logo {{ font-size: 22px; font-weight: 700; letter-spacing: 1px; }}
#nav {{ background: transparent; border: 0; border-radius: 8px; text-align: left; padding: 10px 14px;
        color: #8a919e; font-size: 14px; }}
#nav:hover {{ background: #1a1e25; color: #e6e8ec; }}
#nav:checked {{ background: #1c2a24; color: {ACCENT}; font-weight: 600; }}
#ver {{ color: #5b626e; font-size: 11px; }}
#h1 {{ font-size: 22px; font-weight: 700; }}
#sub {{ color: #8a919e; }}
#muted {{ color: #8a919e; font-size: 12px; }}
#card {{ background: #171a20; border: 1px solid #22262e; border-radius: 14px; }}
#hero {{ background: #171a20; border: 1px solid #22262e; border-radius: 18px; }}
#hero[on="true"] {{ background: #12211b; border: 1px solid #23523e; }}
#heroTitle {{ font-size: 24px; font-weight: 700; }}
#big {{ background: {ACCENT}; color: #07140e; border: 0; border-radius: 12px; padding: 14px 22px;
        font-size: 15px; font-weight: 700; }}
#big:hover {{ background: #5bdca3; }}
#big[on="true"] {{ background: #262b33; color: #e6e8ec; }}
#big[on="true"]:hover {{ background: #2f3540; }}
#statNum {{ font-size: 22px; font-weight: 700; }}
#statLbl {{ color: #8a919e; font-size: 12px; }}
#badge {{ background: #1c2a24; color: {ACCENT}; border-radius: 9px; padding: 2px 9px; font-size: 11px; }}
#lock {{ background: #2a2414; color: #f5a524; border-radius: 9px; padding: 2px 9px; font-size: 11px; }}
#group {{ color: #8a919e; font-size: 11px; }}
#seg {{ background: #20242b; border: 0; padding: 6px 11px; color: #a3aab6; font-size: 12px; }}
#seg:hover {{ background: #282d35; }}
#seg:checked {{ background: #2d3a34; color: {ACCENT}; font-weight: 600; }}
#seg[pos="l"] {{ border-top-left-radius: 8px; border-bottom-left-radius: 8px; }}
#seg[pos="r"] {{ border-top-right-radius: 8px; border-bottom-right-radius: 8px; }}
#seg[kind="close"]:checked {{ background: #3a2626; color: #ff7a7a; }}
#ghost {{ background: #20242b; border: 0; border-radius: 9px; padding: 9px 14px; }}
#ghost:hover {{ background: #2a2f37; }}
QScrollArea {{ border: 0; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 8px; }}
QScrollBar::handle:vertical {{ background: #2a2f37; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""


# =========================================================================== small widgets
class Toggle(QAbstractButton):
    """iOS-style switch with a short slide animation."""

    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setCheckable(True); self.setChecked(checked); self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(44, 24)
        self._x = 1.0 if checked else 0.0
        self.anim = QPropertyAnimation(self, b"pos_", self, duration=140, easingCurve=QEasingCurve.OutCubic)
        self.toggled.connect(lambda on: (self.anim.stop(), self.anim.setEndValue(1.0 if on else 0.0), self.anim.start()))

    def get_pos(self):
        return self._x

    def set_pos(self, x):
        self._x = x; self.update()

    pos_ = Property(float, get_pos, set_pos)

    def sizeHint(self):
        return QSize(44, 24)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        off, on = QColor("#2a2f37"), QColor(ACCENT)
        if not self.isEnabled():
            off, on = QColor("#1e2228"), QColor("#2a4a3c")
        c = QColor(int(off.red() + (on.red() - off.red()) * self._x), int(off.green() + (on.green() - off.green()) * self._x),
                   int(off.blue() + (on.blue() - off.blue()) * self._x))
        p.setPen(Qt.NoPen); p.setBrush(c); p.drawRoundedRect(QRectF(0, 0, 44, 24), 12, 12)
        p.setBrush(QColor("#ffffff") if self.isEnabled() else QColor("#6b7280"))
        p.drawEllipse(QRectF(3 + self._x * 20, 3, 18, 18))


class Pulse(QWidget):
    """Status light: grey when idle, breathing green while game mode is on."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(64, 64); self.on = False; self._g = 0.0
        self.anim = QPropertyAnimation(self, b"glow", self, duration=1600, loopCount=-1)
        self.anim.setKeyValueAt(0, 0.0); self.anim.setKeyValueAt(0.5, 1.0); self.anim.setKeyValueAt(1, 0.0)

    def get_glow(self):
        return self._g

    def set_glow(self, g):
        self._g = g; self.update()

    glow = Property(float, get_glow, set_glow)

    def set_on(self, on):
        self.on = on
        self.anim.start() if on else (self.anim.stop(), self.set_glow(0.0))

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setPen(Qt.NoPen)
        if self.on:
            halo = QColor(ACCENT); halo.setAlpha(int(40 + 60 * self._g))
            r = 22 + 8 * self._g
            p.setBrush(halo); p.drawEllipse(QRectF(32 - r, 32 - r, 2 * r, 2 * r))
            p.setBrush(QColor(ACCENT))
        else:
            p.setBrush(QColor("#2a2f37"))
        p.drawEllipse(QRectF(18, 18, 28, 28))
        p.setPen(QPen(QColor("#07140e") if self.on else QColor("#8a919e"), 3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(27, 27, 37, 27); p.drawLine(37, 27, 27, 37); p.drawLine(27, 37, 37, 37)   # a little "Z"


def card(name="card"):
    f = QFrame(objectName=name); return f


def label(text, name=None, wrap=False):
    l = QLabel(text); l.setWordWrap(wrap)
    if name:
        l.setObjectName(name)
    return l


def mb(b):
    return f"{b / 2**20:,.0f} МБ".replace(",", " ")


# =========================================================================== worker
class Job(QThread):
    """Runs enable()/disable() off the GUI thread: powercfg and services can take seconds."""
    done = Signal()

    def __init__(self, parent, fn):
        super().__init__(parent); self.fn = fn; self.failed = False

    def run(self):
        try:
            self.fn()
        except Exception as e:  # noqa: BLE001
            self.failed = True
            core.log.exception("job failed: %s", e)
        self.done.emit()


# =========================================================================== background watcher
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


# =========================================================================== main window
class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.mode = core.GameMode()
        self.cfg = self.mode.cfg
        self.cfg.setdefault("boost", sorted(boost.DEFAULT_ON))
        self.dirs = core.game_folders()
        self.auto_game = None
        self.snoozed = None
        self.shown = None
        self.thaw_tried = set()
        self.gone_since = None          # when the game disappeared (debounce: launcher -> game restarts)
        self.started = None
        self.freed = "—"
        self.game = None
        self.job = None
        self.admin = boost.is_admin()
        self.setWindowTitle("Zone")
        self.setWindowIcon(QIcon(os.path.join(BASE, "zone.ico")))
        self.resize(820, 600); self.setMinimumSize(720, 520)

        shell = QWidget(); self.setCentralWidget(shell)
        h = QHBoxLayout(shell); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(0)
        self.pages = QStackedWidget(objectName="content")
        for build in (self._page_home, self._page_boost, self._page_apps, self._page_settings):
            self.pages.addWidget(build())
        h.addWidget(self._sidebar()); h.addWidget(self.pages, 1)

        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        m = QMenu(); a = QAction("Открыть", self); a.triggered.connect(self.showNormal); m.addAction(a)
        q = QAction("Выход", self); q.triggered.connect(self.quit); m.addAction(q)
        self.tray.setContextMenu(m)
        self.tray.activated.connect(lambda r: self.showNormal() if r == QSystemTrayIcon.Trigger else None)
        self.tray.setToolTip("Zone"); self.tray.show()

        self.refresh_apps(force=True); self.render()
        self.watcher = Watcher(self, self.cfg); self.watcher.found.connect(self._on_scan)
        self.watcher.focus.connect(self._on_focus); self.watcher.start()
        self.apps_timer = QTimer(self, interval=15000, timeout=self.refresh_apps); self.apps_timer.start()
        self.clock = QTimer(self, interval=1000, timeout=self._tick_clock); self.clock.start()
        QTimer.singleShot(500, self._startup_report)

    # ------------------------------------------------------------------ layout
    def _sidebar(self):
        side = QFrame(objectName="side"); side.setFixedWidth(196)
        v = QVBoxLayout(side); v.setContentsMargins(14, 20, 14, 16); v.setSpacing(4)
        top = QHBoxLayout(); ic = QLabel(); ic.setPixmap(QIcon(os.path.join(BASE, "zone.ico")).pixmap(28, 28))
        top.addWidget(ic); top.addWidget(label("Zone", "logo")); top.addStretch(); v.addLayout(top)
        v.addSpacing(18)
        self.nav = QButtonGroup(self); self.nav.setExclusive(True)
        for i, text in enumerate(("Главная", "Буст", "Программы", "Настройки")):
            b = QPushButton(text, objectName="nav", checkable=True); b.setCursor(Qt.PointingHandCursor)
            self.nav.addButton(b, i); v.addWidget(b)
        self.nav.idClicked.connect(self.pages.setCurrentIndex); self.nav.button(0).setChecked(True)
        v.addStretch()
        v.addWidget(label(f"v{VERSION}\nMade by The_Histi", "ver"))
        return side

    def _page(self, title, sub):
        outer = QScrollArea(); outer.setWidgetResizable(True)
        w = QWidget(objectName="content"); outer.setWidget(w)
        v = QVBoxLayout(w); v.setContentsMargins(28, 26, 28, 24); v.setSpacing(14)
        v.addWidget(label(title, "h1")); v.addWidget(label(sub, "sub", wrap=True)); v.addSpacing(4)
        return outer, v

    def _page_home(self):
        page, v = self._page("Главная", "Zone сам включается, когда ты запускаешь игру, и всё возвращает, когда закрываешь.")
        self.hero = card("hero"); hv = QHBoxLayout(self.hero); hv.setContentsMargins(22, 20, 22, 20); hv.setSpacing(18)
        self.light = Pulse(); hv.addWidget(self.light)
        tx = QVBoxLayout(); tx.setSpacing(2)
        self.hero_title = label("", "heroTitle"); self.hero_sub = label("", "sub", wrap=True)
        tx.addWidget(self.hero_title); tx.addWidget(self.hero_sub); hv.addLayout(tx, 1)
        self.big = QPushButton(objectName="big"); self.big.setCursor(Qt.PointingHandCursor)
        self.big.clicked.connect(lambda: self.toggle()); hv.addWidget(self.big)
        v.addWidget(self.hero)

        row = QHBoxLayout(); row.setSpacing(12); self.stats = {}
        for key, text in (("paused", "на паузе"), ("boost", "функций буста"), ("time", "в игре")):
            c = card(); cv = QVBoxLayout(c); cv.setContentsMargins(18, 14, 18, 14); cv.setSpacing(0)
            n = label("0", "statNum"); cv.addWidget(n); cv.addWidget(label(text, "statLbl"))
            self.stats[key] = n; row.addWidget(c)
        v.addLayout(row)

        c = card(); cv = QVBoxLayout(c); cv.setContentsMargins(18, 14, 18, 16); cv.setSpacing(6)
        self.plan_title = label("Что Zone сделает при запуске игры"); cv.addWidget(self.plan_title)
        self.plan = label("", "muted", wrap=True); cv.addWidget(self.plan)
        v.addWidget(c)
        v.addWidget(label("Насколько поможет: обычно 0–5% к среднему FPS. Заметнее — меньше фризов и выше 1% low, "
                          "особенно если в фоне качается торрент или не хватает памяти. Проверить можно в Pulse.",
                          "muted", wrap=True))
        v.addStretch()
        return page

    def _page_boost(self):
        page, v = self._page("Буст", "Каждая функция включается только на время игры и отменяется после. "
                                     "Ничего не «чистит» и не отключает защиту Windows.")
        on = set(self.cfg["boost"])
        self.boost_toggles = {}
        for key, (title, what, effect, admin) in boost.TWEAKS.items():
            row = self._option_row(title, what, effect, key in on, admin_needed=admin)
            row.t.toggled.connect(lambda x, k=key: self._set_boost(k, x))
            self.boost_toggles[key] = row.t; v.addWidget(row)
        pw = self._option_row("Менять схему питания", "Без этого пункта «Максимальная производительность» не включится; "
                                                      "тогда Zone вообще не трогает питание.", "основа буста", self.cfg["power"])
        pw.t.toggled.connect(lambda x: self._set("power", x)); v.addWidget(pw)
        gm = self._option_row("Игровой режим Windows", "Встроенная функция Windows: меньше фоновых обновлений во время игры.",
                              "стабильнее", self.cfg["gamemode"])
        gm.t.toggled.connect(lambda x: self._set("gamemode", x)); v.addWidget(gm)
        dv = self._option_row("Выключить фоновую запись Xbox",
                              "Windows может постоянно писать последние секунды игры. Это работает всегда, а не только "
                              "в игре, и действует со следующего запуска игры. Снимешь галочку — вернётся как было.",
                              "+FPS, если запись была включена", boost.dvr_off())
        dv.t.toggled.connect(lambda x, t=dv.t: self._dvr(x, t)); v.addWidget(dv)
        if not self.admin:
            c = card(); ch = QHBoxLayout(c); ch.setContentsMargins(18, 14, 18, 14)
            ch.addWidget(label("Пункты с замком работают, только если запустить Zone с правами администратора. "
                               "Автозапуск с Windows идёт без них — нажимай кнопку, когда нужно.",
                               "muted", wrap=True), 1)
            b = QPushButton("Перезапустить как админ", objectName="ghost"); b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(self._relaunch_admin); ch.addWidget(b); v.addWidget(c)
        v.addStretch()
        return page

    def _option_row(self, title, what, effect, checked, admin_needed=False):
        c = card(); h = QHBoxLayout(c); h.setContentsMargins(18, 14, 16, 14); h.setSpacing(14)
        tv = QVBoxLayout(); tv.setSpacing(4)
        head = QHBoxLayout(); head.setSpacing(8); head.addWidget(label(title))
        head.addWidget(label(effect, "badge"))
        if admin_needed and not self.admin:
            head.addWidget(label("🔒 админ", "lock"))
        head.addStretch(); tv.addLayout(head); tv.addWidget(label(what, "muted", wrap=True))
        h.addLayout(tv, 1)
        c.t = Toggle(checked); h.addWidget(c.t, 0, Qt.AlignVCenter)
        if admin_needed and not self.admin:
            c.t.setEnabled(False)
        return c

    def _page_apps(self):
        page, v = self._page("Программы", "Что делать с каждой программой, пока ты играешь. Пауза — программа "
                                          "замораживается, а не закрывается, и после игры продолжает с того же места.")
        self.apps_box = QVBoxLayout(); self.apps_box.setSpacing(8); v.addLayout(self.apps_box)
        self.empty = card(); ev = QVBoxLayout(self.empty); ev.setContentsMargins(18, 14, 18, 14); ev.setSpacing(4)
        ev.addWidget(label("Здесь появятся программы, которые мешают игре"))
        ev.addWidget(label("Запусти торрент (qBittorrent, uTorrent, Tide) или облако (OneDrive, Яндекс Диск, Dropbox, "
                           "Google Drive) — Zone сам поставит им «Пауза». Браузер, Discord и музыку он по умолчанию "
                           "не трогает. Любую тяжёлую программу (больше 120 МБ) тоже можно отметить вручную.",
                           "muted", wrap=True))
        v.addWidget(self.empty)
        self.apps_lock = label("Пока игровой режим включён, список не меняется.", "muted")
        v.addWidget(self.apps_lock)
        v.addStretch()
        return page

    def _page_settings(self):
        page, v = self._page("Настройки", "")
        a = self._option_row("Включать само", "Когда запускаешь игру из Steam, Epic, GOG, Ubisoft или Rockstar — "
                                             "режим включается сам и выключается через 15 секунд после закрытия.",
                             "удобно", self.cfg["auto"])
        a.t.toggled.connect(lambda x: (self._set("auto", x), self.render())); v.addWidget(a)
        b = self._option_row("Запускаться вместе с Windows", "Тихо, в трее. Без этого автовключение работает, "
                                                             "только пока Zone открыт.", "удобно", core.autostart_enabled())
        b.t.toggled.connect(lambda x, t=b.t: self._autostart(x, t)); v.addWidget(b)
        row = QHBoxLayout()
        lg = QPushButton("Открыть папку с логом", objectName="ghost"); lg.setCursor(Qt.PointingHandCursor)
        lg.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(core.DATA)))
        gh = QPushButton("Страница на GitHub", objectName="ghost"); gh.setCursor(Qt.PointingHandCursor)
        gh.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://github.com/szczesnycat/zone")))
        row.addWidget(lg); row.addWidget(gh); row.addStretch(); v.addLayout(row)
        v.addWidget(label("Паузу, приоритеты, питание и службы Zone возвращает сам — даже после вылета. "
                          "Закрытые программы он обратно не открывает.", "muted", wrap=True))
        v.addStretch()
        return page

    # ------------------------------------------------------------------ apps list
    def refresh_apps(self, force=False):
        if self.mode.on or (not force and not self.isVisible()):   # frozen while on; no work when hidden
            return
        apps = core.background_apps(self.dirs)
        act = lambda n, a: self.cfg["actions"].get(n, a["default"])
        order = sorted(apps.items(), key=lambda kv: (act(*kv) == "keep", kv[1]["group"] == "Другое", -kv[1]["ram"]))
        names = [n for n, _ in order]
        if names == self.shown:              # same programs: only update memory, don't rebuild the rows
            for n, a in order:
                self.ram_labels[n].setText(mb(a["ram"]))
            return
        self.shown = names; self.ram_labels = {}
        while self.apps_box.count():
            it = self.apps_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for name, a in order:
            self.apps_box.addWidget(self._app_row(name, a))
        self.empty.setVisible(not any(a["default"] == "pause" or n in self.cfg["actions"] for n, a in order))
        self.render()

    def _app_row(self, name, a):
        c = card(); h = QHBoxLayout(c); h.setContentsMargins(16, 10, 12, 10); h.setSpacing(12)
        tv = QVBoxLayout(); tv.setSpacing(0); tv.addWidget(label(name))
        tv.addWidget(label(a["group"], "group")); h.addLayout(tv, 1)
        ram = label(mb(a["ram"]), "muted"); self.ram_labels[name] = ram; h.addWidget(ram)
        seg = QHBoxLayout(); seg.setSpacing(1); grp = QButtonGroup(c); grp.setExclusive(True)
        cur = self.cfg["actions"].get(name, a["default"])
        for i, (key, text) in enumerate(ACTIONS):
            b = QPushButton(text, objectName="seg", checkable=True); b.setCursor(Qt.PointingHandCursor)
            b.setProperty("pos", "l" if i == 0 else "r" if i == len(ACTIONS) - 1 else "m")
            b.setProperty("kind", key); b.setChecked(key == cur)
            grp.addButton(b); seg.addWidget(b)
            b.clicked.connect(lambda _=False, n=name, k=key, g=grp: self._set_action(n, k, g))
        h.addLayout(seg)
        return c

    def _set_action(self, name, action, grp=None):
        group = core.KNOWN.get(name, ("Другое",))[0]
        if action != "keep" and group == "Другое":
            QMessageBox.information(self, "Zone", f"{name} — программа, которую Zone не знает.\n\n"
                                    "Если это антивирус, VPN, удалённый доступ, запись экрана или голосовой чат — "
                                    "на паузе они потеряют связь. Ставь паузу только тому, в чём уверен.")
        self.cfg["actions"][name] = action; core.save_cfg(self.cfg)
        self.render()

    # ------------------------------------------------------------------ settings helpers
    def _set(self, key, val):
        self.cfg[key] = val; core.save_cfg(self.cfg); self.render()

    def _set_boost(self, key, on):
        s = set(self.cfg["boost"]); (s.add if on else s.discard)(key)
        self._set("boost", sorted(s))

    def _autostart(self, on, toggle):
        if not core.set_autostart(on):
            toggle.blockSignals(True); toggle.setChecked(not on); toggle.blockSignals(False)
            self.tray.showMessage("Zone", "Не получилось изменить автозапуск", QSystemTrayIcon.Warning, 3000)

    def _dvr(self, on, toggle):
        if not boost.set_dvr(on, self.cfg):
            toggle.blockSignals(True); toggle.setChecked(not on); toggle.blockSignals(False)
            self.tray.showMessage("Zone", "Не получилось изменить запись Xbox", QSystemTrayIcon.Warning, 3000)

    def _relaunch_admin(self):
        exe = sys.executable
        args = "--elevated" if getattr(sys, "frozen", False) else f'"{os.path.abspath(sys.argv[0])}" --elevated'
        if ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, None, 1) > 32:
            self.quit()                              # the elevated copy takes over

    # ------------------------------------------------------------------ status
    def _startup_report(self):
        if self.mode.errors:
            self._report()
        elif self.mode.recovered:
            self.tray.showMessage("Zone", "Прошлый раз Zone закрылся посреди игры. Всё разморозил и вернул.",
                                  QSystemTrayIcon.Information, 5000)

    def _report(self):
        if self.mode.notes and self.mode.on:
            self.tray.showMessage("Zone", "; ".join(self.mode.notes), QSystemTrayIcon.Information, 5000)
        if not self.mode.on and self.mode.after_notes:
            self.tray.showMessage("Zone", "; ".join(self.mode.after_notes), QSystemTrayIcon.Information, 5000)
            self.mode.after_notes = []
        if self.mode.errors:
            self.tray.showMessage("Zone", "Не удалось вернуть: " + ", ".join(self.mode.errors) +
                                  ". Попробую ещё раз при следующем запуске.", QSystemTrayIcon.Warning, 6000)

    def _active_boost(self):
        st = self.mode.state
        if st is not None:                            # while playing: what was really applied
            return list(st.get("boost", {}).get("applied", []))
        on = set(self.cfg["boost"])
        return [k for k in boost.TWEAKS if k in on and (self.admin or not boost.TWEAKS[k][3])]

    def render(self):
        snap = self.mode.state                        # one snapshot: a worker may clear it meanwhile
        on = snap is not None
        self.hero.setProperty("on", on); self.big.setProperty("on", on)
        for w in (self.hero, self.big):
            w.style().unpolish(w); w.style().polish(w)
        self.light.set_on(on)
        self.big.setText("Выключить" if on else "Включить сейчас")
        nb = len(self._active_boost())
        if on:
            st = snap
            game = st.get("game")
            self.hero_title.setText(f"Играешь в {game}" if game else "Игровой режим включён")
            npaused = len({n for _, n, _ in st["paused"]})
            what = ("Фон на паузе, буст работает." if npaused else "Буст работает, замораживать было нечего.")
            self.hero_sub.setText(what + (" Закроешь игру — всё вернётся само." if game
                                          else " Выключи кнопкой, когда закончишь."))
            self.stats["paused"].setText(str(npaused))
        else:
            self.hero_title.setText("Ждёт игру" if self.cfg["auto"] else "Выключен")
            self.hero_sub.setText("Запусти игру — Zone включится сам." if self.cfg["auto"]
                                  else "Автовключение выключено в настройках. Можно включить кнопкой.")
            self.stats["paused"].setText("0"); self.stats["time"].setText("—")
        self.stats["boost"].setText(str(nb))
        if self.job:
            self.big.setText("Возвращаю…" if on else "Включаю…")
        self.big.setEnabled(self.job is None)
        names = [n for n in (self.shown or []) if self.cfg["actions"].get(n, core.KNOWN.get(n, ("", "keep"))[1]) == "pause"]
        if on:
            frozen = sorted({n for _, n, _ in snap["paused"]})
            lines = [("• Заморожено: " + ", ".join(frozen)) if frozen else "• Ничего не заморожено"]
        else:
            lines = [("• Заморозит: " + ", ".join(names)) if names
                     else "• Замораживать пока нечего — торрентов и облаков не видно"]
        nb_on = len(self._active_boost()) + (1 if self.cfg["gamemode"] else 0)
        lines.append(f"• Буст: {nb_on} функций — приоритет игре, память, питание (подробно на странице «Буст»)"
                     if nb_on else "• Буст выключен на странице «Буст»")
        self.plan.setText("\n".join(lines))
        self.plan_title.setText("Что Zone сейчас делает" if on else "Что Zone сделает при запуске игры")
        self.apps_lock.setVisible(on)
        for i in range(self.apps_box.count()):
            w = self.apps_box.itemAt(i).widget()
            if w:
                w.setEnabled(not on)

    def _tick_clock(self):
        if self.mode.on and self.started:
            s = int(time.time() - self.started)
            self.stats["time"].setText(f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}")

    # ------------------------------------------------------------------ the switch
    def toggle(self, game=None, pid=None, closed=False):
        if self.job:                      # already switching
            return
        if self.mode.on:
            g = self.game
            if g:                         # turned off by hand mid-game: don't switch back on for this game
                self.snoozed = g[1]
            self.auto_game = None; self.gone_since = None; self.started = None
            def after():
                self.refresh_apps(force=True)
                if closed and not self.mode.errors:       # only after the rollback really finished
                    self.tray.showMessage("Zone", "Игра закрыта, всё вернул как было",
                                          QSystemTrayIcon.Information, 2500)
            fn = self.mode.disable
        else:
            self.thaw_tried = set()
            if not pid and self.game:
                game, pid = self.game     # turned on by hand while a game runs: boost that game too
            fn = lambda: self.mode.enable(game, pid)
            after = lambda: setattr(self, "started", time.time())
        self.job = Job(self, fn)
        self.job.done.connect(lambda: self._job_done(after))
        self.job.start(); self.render()

    def _job_done(self, after):
        self.job.wait(); failed = self.job.failed; self.job = None
        if failed:
            if self.mode.on:              # half-applied: undo whatever got done
                try:
                    self.mode.disable()
                except Exception as e:  # noqa: BLE001
                    core.log.exception("undo after failure: %s", e)
            self.tray.showMessage("Zone", "Что-то пошло не так — всё вернул обратно. Подробности в zone.log "
                                  "(Настройки → папка с логом).", QSystemTrayIcon.Warning, 6000)
            self.render()
            return
        after(); self._report(); self.render()

    def _on_focus(self, pid):
        st = self.mode.state
        if self.job or st is None or not pid:
            return
        if pid in {p for p, _, _ in st["paused"]} and pid not in self.thaw_tried:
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
        if self.job:
            return
        g = self.game
        if g:
            self.gone_since = None
        if self.snoozed and (not g or g[1] != self.snoozed):
            self.snoozed = None
        if g and not self.mode.on and g[1] != self.snoozed and self.cfg["auto"]:
            self.tray.showMessage("Zone", f"{g[0]}: игровой режим включён", QSystemTrayIcon.Information, 2500)
            self.toggle(g[0], g[1])
            self.auto_game = g[1]
        elif self.mode.on and self.auto_game and not g:
            self.gone_since = self.gone_since or time.time()
            if time.time() - self.gone_since < 15:  # wait: the game may be restarting its exe
                return
            self.auto_game = None
            self.toggle(closed=True)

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
        if self.job:
            self.job.wait()
        try:
            self.mode.disable()
        finally:
            self.tray.hide(); QApplication.quit()


def main():
    app = QApplication(sys.argv)
    # one copy only: a second Zone would fight the first over the same programs (and "recover" its game mode)
    lock = None
    for _ in range(40 if "--elevated" in sys.argv else 1):   # after "run as admin" the old copy needs a moment to exit
        lock = core.instance_lock()
        if lock:
            break
        time.sleep(0.2)
    if not lock and "--elevated" in sys.argv:
        ctypes.windll.user32.MessageBoxW(None, "Не получилось перезапустить Zone как админа: старая копия ещё "
                                         "работает. Закрой её через трей и запусти Zone снова.", "Zone", 0x30)
        return
    if not lock:
        sock = QLocalSocket(); sock.connectToServer("ZoneByTheHisti")
        if sock.waitForConnected(300):
            sock.write(b"show"); sock.flush(); sock.waitForBytesWritten(300)
        if boost.is_admin():                                  # started "as admin" by hand while a copy runs
            ctypes.windll.user32.MessageBoxW(None, "Zone уже запущен — открыл его окно. Если на странице «Буст» "
                                             "пункты с замком всё ещё закрыты, нажми там «Перезапустить как "
                                             "админ».", "Zone", 0x40)
        return
    QLocalServer.removeServer("ZoneByTheHisti")
    server = QLocalServer(); server.setSocketOptions(QLocalServer.WorldAccessOption)
    if not server.listen("ZoneByTheHisti"):
        core.log.warning("show-window socket: %s", server.errorString())   # not fatal: the mutex guards us
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(QSS)
    w = Main()
    def shutdown(*_):
        if w.job:
            w.job.wait()                       # let a running enable finish, then undo it
        w.mode.disable()
    app.aboutToQuit.connect(shutdown)
    app.commitDataRequest.connect(shutdown)   # Windows logoff / shutdown
    server.newConnection.connect(lambda: (server.nextPendingConnection(), w.showNormal(), w.raise_(), w.activateWindow()))
    if "--tray" not in sys.argv:
        w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
