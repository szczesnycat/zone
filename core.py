"""Zone — honest game mode. Everything it changes it writes down first, so it can put it back.
Made by The_Histi"""
import ctypes
import glob
import json
import logging
import os
import re
import subprocess
import sys
import threading
import winreg
from logging.handlers import RotatingFileHandler

import psutil

DATA = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Zone")
CFG = os.path.join(DATA, "config.json")
STATE = os.path.join(DATA, "active.json")   # what we changed; survives a crash so we can undo it
NO_WINDOW = 0x08000000

log = logging.getLogger("zone")
if not log.handlers:
    try:
        os.makedirs(DATA, exist_ok=True)
        _h = RotatingFileHandler(os.path.join(DATA, "zone.log"), maxBytes=512 * 1024, backupCount=1,
                                 encoding="utf-8")
        _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    except OSError:                                       # no writable APPDATA: run without a log
        _h = logging.NullHandler()
    log.addHandler(_h); log.setLevel(logging.INFO)

HIGH_PERF = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
GAMEBAR_KEY = r"Software\Microsoft\GameBar"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

# exe name (lowercase, no .exe) -> (group, default action)
KNOWN = {
    "chrome": ("Браузеры", "keep"), "msedge": ("Браузеры", "keep"), "firefox": ("Браузеры", "keep"),
    "opera": ("Браузеры", "keep"), "browser": ("Браузеры", "keep"), "brave": ("Браузеры", "keep"),
    "vivaldi": ("Браузеры", "keep"),
    "tide": ("Загрузки", "pause"), "qbittorrent": ("Загрузки", "pause"), "utorrent": ("Загрузки", "pause"),
    "bittorrent": ("Загрузки", "pause"), "transmission-qt": ("Загрузки", "pause"), "biglybt": ("Загрузки", "pause"),
    "onedrive": ("Синхронизация", "pause"), "dropbox": ("Синхронизация", "pause"),
    "googledrivefs": ("Синхронизация", "pause"), "yandexdisk2": ("Синхронизация", "pause"),
    "telegram": ("Мессенджеры", "keep"), "discord": ("Мессенджеры", "keep"), "whatsapp": ("Мессенджеры", "keep"),
    "ms-teams": ("Мессенджеры", "keep"), "slack": ("Мессенджеры", "keep"),
    "spotify": ("Музыка", "keep"), "yandexmusic": ("Музыка", "keep"),
    "epicgameslauncher": ("Лаунчеры", "keep"), "eadesktop": ("Лаунчеры", "keep"), "battle.net": ("Лаунчеры", "keep"),
    "ubisoftconnect": ("Лаунчеры", "keep"),
}

# never touched: Windows, drivers, anti-cheats, launchers/overlays the game needs, recorders
NEVER = {
    "system", "registry", "smss", "csrss", "wininit", "winlogon", "services", "lsass", "svchost", "dwm",
    "explorer", "sihost", "fontdrvhost", "ctfmon", "taskhostw", "runtimebroker", "searchhost", "startmenuexperiencehost",
    "shellexperiencehost", "textinputhost", "applicationframehost", "systemsettings", "securityhealthsystray",
    "msmpeng", "nissrv", "audiodg", "conhost", "dllhost", "wudfhost", "spoolsv", "lsaiso", "memory compression",
    "taskmgr", "msedgewebview2", "widgets", "widgetboard", "widgetservice", "phoneexperiencehost", "lockapp", "useroobebroker",
    # launchers and overlays
    "steam", "steamwebhelper", "steamservice", "gameoverlayui", "gameoverlayui64",
    "rockstarservice", "launcher", "socialclubhelper", "playrdr2", "playgtav",
    "nvcontainer", "nvdisplay.container", "nvidia overlay", "nvidia share", "nvsphelper64", "amdrsserv",
    "radeonsoftware", "gamebar", "gamebarftserver", "xboxgamebarwidgets",
    "rtss", "rtsshooksloader64", "msiafterburner", "icue", "lghub", "lghub_agent", "lghub_system_tray",
    "lghub_updater", "razer synapse 3", "razercentralservice", "rzsynapse", "armourycrate.usersessionhelper",
    "steelseriesgg", "steelseriesengine", "wooting", "nzxt cam",
    # anti-cheats
    "easyanticheat", "easyanticheat_eos", "easyanticheat_eos_setup", "beservice", "beclient", "battleye",
    "vgc", "vgtray", "faceitclient", "faceit", "faceitservice", "eaanticheat.gameservice", "eaanticheat.installer",
    "xigncode", "xcoronahost", "gameguard", "gamemon", "gamemon64", "npggnt", "nprotect", "ricochet",
    "mhyprot", "acesvc", "tencentace",
    # recorders, terminals, our own helpers
    "obs64", "obs32", "presentmon-2.6.1-x64", "pulse", "zone",
    "powershell", "pwsh", "cmd", "windowsterminal", "openconsole",
}

# heavy non-game things that live in game folders (Steam tools etc.)
NOT_GAMES = re.compile(r"^(unins|setup|crash|redist|vc_redist|dxsetup|ue4prereq|launcher$|play(rdr2|gtav)$|"
                       r"wallpaper(32|64|engine)|ui32|blender|steamvr|vrserver|vrmonitor|vrcompositor)", re.I)

DEFAULTS = {"actions": {}, "power": True, "gamemode": True, "auto": True,
            "boost": ["game_priority", "bg_priority", "trim_ram", "ultimate"]}


# --------------------------------------------------------------------------- files
def write_json(path, data):
    """Atomic: a crash mid-write never leaves a broken file behind."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def load_cfg():
    cfg = json.loads(json.dumps(DEFAULTS))
    cfg.update(read_json(CFG) or {})
    return cfg


def save_cfg(cfg):
    write_json(CFG, cfg)


def base(name):
    n = (name or "").lower()
    return n[:-4] if n.endswith(".exe") else n


# --------------------------------------------------------------------------- power plan
def active_plan():
    try:
        out = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True, creationflags=NO_WINDOW,
                             timeout=10).stdout.decode("cp866", "ignore")
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", out, re.I)
    return m.group(1).lower() if m else None


def plan_exists(guid):
    try:
        out = subprocess.run(["powercfg", "/list"], capture_output=True, creationflags=NO_WINDOW,
                             timeout=10).stdout.decode("cp866", "ignore").lower()
    except (OSError, subprocess.SubprocessError):
        return True                                       # can't tell: keep trying rather than give up
    return guid.lower() in out


def set_plan(guid):
    try:
        return subprocess.run(["powercfg", "/setactive", guid], capture_output=True,
                              creationflags=NO_WINDOW, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# --------------------------------------------------------------------------- registry (HKCU only)
def reg_get(key, name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def reg_set(key, name, value):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        if value is None:
            try:
                winreg.DeleteValue(k, name)
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, int(value))


def _exe_cmd():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --tray'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    main = os.path.abspath(sys.modules["__main__"].__file__)
    return f'"{pyw}" "{main}" --tray'


def autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return bool(winreg.QueryValueEx(k, "Zone")[0])
    except OSError:
        return False


def set_autostart(on):
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            if on:
                winreg.SetValueEx(k, "Zone", 0, winreg.REG_SZ, _exe_cmd())
            else:
                try:
                    winreg.DeleteValue(k, "Zone")
                except FileNotFoundError:
                    pass
        return True
    except OSError as e:
        log.warning("autostart: %s", e)
        return False


# --------------------------------------------------------------------------- one copy only
def instance_lock(name="Local\\ZoneByTheHisti"):
    """A named mutex: works across admin / non-admin copies (a socket alone doesn't).
    Returns a handle to keep, or None if another Zone already runs."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    h = k32.CreateMutexW(None, False, name)
    err = ctypes.get_last_error()
    if not h or err == 183:                               # 183: already exists; NULL + 5: owned by an admin copy
        if h:
            k32.CloseHandle(ctypes.c_void_p(h))
        return None
    return h


# --------------------------------------------------------------------------- games
def game_folders():
    """Install folders of Steam / Epic / Rockstar games. Any failure just means fewer folders."""
    folders = set()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            root = winreg.QueryValueEx(k, "SteamPath")[0]
        libs = {os.path.normpath(root)}
        with open(os.path.join(root, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="ignore") as f:
            txt = f.read()
        libs |= {os.path.normpath(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', txt)}
        for lib in libs:
            common = os.path.join(lib, "steamapps", "common")
            if os.path.isdir(common):
                folders |= {os.path.join(common, d) for d in os.listdir(common)}
    except Exception as e:  # noqa: BLE001 - no Steam is fine
        if not getattr(game_folders, "steam_logged", False):   # once, not every 5 minutes
            log.info("steam: %s", e); game_folders.steam_logged = True
    for m in glob.glob(r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests\*.item"):
        loc = (read_json(m) or {}).get("InstallLocation")
        if loc:
            folders.add(loc)
    # Battle.net games register in Uninstall with Blizzard as publisher
    for hive in (r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
                 r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, hive) as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    try:
                        with winreg.OpenKey(k, winreg.EnumKey(k, i)) as s:
                            pub = winreg.QueryValueEx(s, "Publisher")[0]
                            if "blizzard" in str(pub).lower():
                                loc = winreg.QueryValueEx(s, "InstallLocation")[0]
                                if loc and "battle.net" not in loc.lower():   # the launcher itself is not a game
                                    folders.add(loc)
                    except OSError:
                        pass
        except OSError:
            pass
    # GOG Galaxy and Ubisoft Connect keep install folders in HKLM, one subkey per game
    for hive, value in ((r"SOFTWARE\WOW6432Node\GOG.com\Games", "path"),
                        (r"SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs", "InstallDir")):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, hive) as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    try:
                        with winreg.OpenKey(k, winreg.EnumKey(k, i)) as s:
                            folders.add(winreg.QueryValueEx(s, value)[0])
                    except OSError:
                        pass
        except OSError:
            pass
    for hive in (r"SOFTWARE\WOW6432Node\Rockstar Games", r"SOFTWARE\Rockstar Games"):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, hive) as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    sub = winreg.EnumKey(k, i)
                    if sub in ("Launcher", "Rockstar Games Social Club", "Social Club"):
                        continue
                    try:
                        with winreg.OpenKey(k, sub) as s:
                            folders.add(winreg.QueryValueEx(s, "InstallFolder")[0])
                    except OSError:
                        pass
        except OSError:
            pass
    return {os.path.normcase(os.path.abspath(f)) + os.sep for f in folders if f and os.path.isdir(f)}


def running_game(folders):
    """(name, pid) of the heaviest running process from a game folder, or None."""
    best = None
    for p in psutil.process_iter(["exe", "name", "memory_info"]):
        try:
            exe = p.info.get("exe")
            if not exe:
                continue
            e = os.path.normcase(exe)
            if not any(e.startswith(f) for f in folders):
                continue
            n = base(p.info["name"])
            if n in NEVER or NOT_GAMES.match(n):
                continue
            mem = p.info["memory_info"].rss if p.info.get("memory_info") else 0
            if mem > 300 * 2**20 and (best is None or mem > best[2]):
                best = (os.path.splitext(os.path.basename(exe))[0], p.pid, mem)
        except psutil.Error:
            continue
    return (best[0], best[1]) if best else None


# --------------------------------------------------------------------------- background apps
def foreground_pid():
    u = ctypes.windll.user32
    u.GetForegroundWindow.restype = ctypes.c_void_p
    hwnd = u.GetForegroundWindow()
    # a frozen app's window gets replaced by a Windows "ghost" window ("Not responding");
    # map it back to the real (hung) window, so we know which app the user switched to
    try:
        u.HungWindowFromGhostWindow.restype = ctypes.c_void_p
        u.HungWindowFromGhostWindow.argtypes = [ctypes.c_void_p]
        hwnd = u.HungWindowFromGhostWindow(hwnd) or hwnd
    except AttributeError:
        pass
    pid = ctypes.c_ulong()
    u.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    return pid.value


def protected_pids():
    """Zone itself, its parents (the app that started it) and its children."""
    pids = set()
    try:
        me = psutil.Process()
        pids |= {c.pid for c in me.children(recursive=True)}
        p = me
        while p:
            pids.add(p.pid)
            p = p.parent()
    except psutil.Error:
        pass
    return pids


def background_apps(game_dirs):
    """Group running user apps by exe: {name: {"pids": [...], "ram": bytes, "group": str, "default": str}}"""
    me = protected_pids()
    try:
        user = psutil.Process().username()
    except psutil.Error:
        user = None
    windir = os.path.normcase(os.environ.get("SystemRoot", r"C:\Windows"))
    apps = {}
    for p in psutil.process_iter(["name", "exe", "username", "memory_info"]):
        try:
            if p.pid in me or p.info.get("username") != user:
                continue
            n = base(p.info["name"])
            if not n or n in NEVER:
                continue
            exe = os.path.normcase(p.info.get("exe") or "")
            if not exe or exe.startswith(windir) or any(exe.startswith(f) for f in game_dirs):
                continue
            group, default = KNOWN.get(n, ("Другое", "keep"))
            a = apps.setdefault(n, {"pids": [], "ram": 0, "group": group, "default": default})
            a["pids"].append(p.pid)
            a["ram"] += p.info["memory_info"].rss if p.info.get("memory_info") else 0
        except psutil.Error:
            continue
    return {n: a for n, a in apps.items() if n in KNOWN or a["ram"] > 120 * 2**20}


# --------------------------------------------------------------------------- the switch
def _locked(fn):
    """enable/disable/thaw run on a worker thread and on shutdown: never two at once."""
    def wrap(self, *a, **k):
        with self.lock:
            return fn(self, *a, **k)
    wrap.__name__ = fn.__name__; wrap.__doc__ = fn.__doc__
    return wrap


class GameMode:
    """The state file is written BEFORE every change, so a crash at any moment can be undone."""

    def __init__(self):
        self.lock = threading.RLock()
        self.cfg = load_cfg()
        self.state = None
        self.errors = []
        self.notes = []
        self.after_notes = []
        self.recovered = self.recover()

    @property
    def on(self):
        return self.state is not None

    def _save(self):
        write_json(STATE, self.state)

    @_locked
    def enable(self, game=None, game_pid=None):
        import boost                                      # local import: boost imports core
        if self.on:
            return self.state
        self.notes = []
        self.recover()                                    # retry anything a previous run could not undo
        prev = read_json(STATE) or {}                     # still-unrestored leftovers: keep them on record
        game_dirs = game_folders()
        tweaks = set(self.cfg.get("boost", boost.DEFAULT_ON))
        target = HIGH_PERF
        if self.cfg["power"] and "ultimate" in tweaks:
            target = boost.ultimate_plan(self.cfg) or HIGH_PERF
        pb = prev.get("boost", {})
        st = self.state = {"game": game, "power": prev.get("power"), "power_target": prev.get("power_target", target),
                           "gamemode": prev.get("gamemode", "untouched"), "paused": prev.get("paused", []),
                           "closed": [], "boost": {"game_priority": pb.get("game_priority", []),
                                                   "bg_priority": pb.get("bg_priority", []),
                                                   "search": pb.get("search", False)}}
        self._save()
        log.info("enable: game=%s", game)
        if self.cfg["power"] and not st["power"] and boost.on_battery():
            self.notes.append("ноутбук на батарее — схему питания не трогаю")
        elif self.cfg["power"] and not st["power"]:
            cur = active_plan()
            if cur and cur != target:
                st["power"] = cur; st["power_target"] = target; self._save()   # write down first, then change
                ok = set_plan(target)
                if not ok and target != HIGH_PERF:                             # no Ultimate here: try High
                    st["power_target"] = target = HIGH_PERF
                    if cur == HIGH_PERF:                                       # already on it: nothing to undo
                        st["power"] = None; ok = True
                    else:
                        ok = set_plan(HIGH_PERF)
                    self._save()
                if not ok:
                    st["power"] = None; self._save()
                    self.notes.append("не получилось сменить схему питания, оставил как было")
            elif not cur:
                self.notes.append("не смог узнать схему питания, не трогаю её")
        if self.cfg["gamemode"] and st["gamemode"] == "untouched":
            st["gamemode"] = reg_get(GAMEBAR_KEY, "AutoGameModeEnabled"); self._save()
            try:
                reg_set(GAMEBAR_KEY, "AutoGameModeEnabled", 1)
            except OSError as e:
                st["gamemode"] = "untouched"; self._save(); log.warning("gamemode: %s", e)
        fg = foreground_pid()
        safe = protected_pids()
        for name, a in background_apps(game_dirs).items():
            action = self.cfg["actions"].get(name, a["default"])
            if action == "keep":
                continue
            procs = self._app_tree(a["pids"], game_dirs, safe)
            if fg in {p.pid for p in procs}:
                self.notes.append(f"{name}: окно открыто, не трогаю")
                continue                                  # the user is looking at it: skip the WHOLE app
            if action == "pause":
                todo = []
                for t in procs:
                    try:
                        entry = [t.pid, name, t.create_time()]
                    except psutil.Error:
                        continue
                    if entry not in st["paused"]:
                        st["paused"].append(entry); todo.append(t)
                self._save()                              # record the whole app once, then freeze it
                failed = []
                for t in todo:
                    try:
                        t.suspend()
                    except psutil.Error as e:
                        failed.append(t.pid); log.info("skip %s %s: %s", name, t.pid, e)
                if failed:                                # not frozen -> nothing to undo later
                    st["paused"] = [e for e in st["paused"] if e[0] not in failed]; self._save()
            elif action == "close":
                for pid in a["pids"]:
                    try:
                        psutil.Process(pid).terminate()
                    except psutil.Error:
                        pass
                st["closed"].append(name); self._save()
        self._boost(st, tweaks, game_pid, game_dirs, fg, safe)
        log.info("enabled: paused=%d closed=%s boost=%s", len(st["paused"]), st["closed"], sorted(tweaks))
        return st

    def _boost(self, st, tweaks, game_pid, game_dirs, fg, safe):
        import boost
        b = st["boost"]
        applied = b["applied"] = []
        if "game_priority" in tweaks and game_pid:
            ac = boost.anticheat_running()
            if ac:
                self.notes.append(f"работает античит ({ac}) — приоритет игры не трогаю")
            else:
                try:
                    if boost.set_priority(psutil.Process(game_pid), psutil.HIGH_PRIORITY_CLASS, st,
                                          "game_priority", self._save):
                        applied.append("game_priority")
                except psutil.Error as e:
                    log.info("game priority: %s", e)
        # lowered: only browsers, launchers, and torrents/clouds the user chose to keep running.
        # Voice chat, music, streaming tools and unknown programs are never lowered.
        lowered, trimmed = [], []
        for name, a in background_apps(game_dirs).items():
            if self.cfg["actions"].get(name, a["default"]) != "keep":
                continue
            tree = [p for p in self._app_tree(a["pids"], game_dirs, safe) if p.pid != fg]
            if a["group"] in ("Браузеры", "Лаунчеры", "Загрузки", "Синхронизация"):
                lowered += tree                   # same set for priority and memory trim
                trimmed += tree
        if "bg_priority" in tweaks:
            n = sum(1 for p in lowered if boost.set_priority(p, psutil.BELOW_NORMAL_PRIORITY_CLASS, st,
                                                            "bg_priority", self._save))
            if n:
                applied.append("bg_priority")
        if "trim_ram" in tweaks and boost.low_memory():                  # only when memory is actually short
            freed = sum(boost.trim_working_set(p.pid) for p in trimmed)
            freed += sum(boost.trim_working_set(pid) for pid, _, _ in st["paused"])
            applied.append("trim_ram")
            if freed > 100 * 2**20:
                self.notes.append(f"памяти было мало — освободил для игры {freed / 2**30:.1f} ГБ")
        admin = boost.is_admin()
        if "standby" in tweaks and admin and boost.low_memory() and boost.purge_standby_list():
            applied.append("standby"); log.info("standby list purged")
        if "search" in tweaks and admin and not b["search"] and boost.service_running("WSearch"):
            b["search"] = True; self._save()
            if boost.service("stop", "WSearch"):
                applied.append("search")
            else:
                b["search"] = False; self._save()
        if st.get("power"):
            applied.append("ultimate" if st.get("power_target") != HIGH_PERF else "power")
        self._save()

    @staticmethod
    def _app_tree(pids, game_dirs, safe):
        """All processes of one app plus their children — minus system helpers, games and Zone itself."""
        seen = {}
        for pid in pids:
            try:
                proc = psutil.Process(pid)
                for t in [proc] + proc.children(recursive=True):
                    if t.pid in seen or t.pid in safe or base(t.name()) in NEVER:
                        continue
                    exe = os.path.normcase(t.exe() or "")
                    if any(exe.startswith(f) for f in game_dirs):
                        continue                          # a launcher's child may be the game itself
                    seen[t.pid] = t
            except psutil.Error:
                continue
        return list(seen.values())

    @_locked
    def disable(self):
        """Undo everything. Whatever fails stays in the state file and is retried next time."""
        st = self.state
        if not st:
            return None
        left = []
        for pid, name, ctime in st["paused"]:
            try:
                p = psutil.Process(pid)
                if abs(p.create_time() - ctime) < 1:      # same process, not a reused pid
                    p.resume()
            except psutil.NoSuchProcess:
                pass                                      # gone: nothing to resume
            except psutil.Error as e:
                try:
                    if psutil.Process(pid).status() != psutil.STATUS_STOPPED:
                        continue                          # not frozen anyway: nothing left to undo
                except psutil.Error:
                    pass
                left.append([pid, name, ctime]); log.warning("resume %s %s: %s", name, pid, e)
        st["paused"] = left
        import boost
        b = st.setdefault("boost", {})
        for key in ("game_priority", "bg_priority"):
            b[key] = boost.restore_priorities(b.get(key, []))
        if b.get("search"):
            if boost.service("start", "WSearch") or boost.service_running("WSearch"):
                b["search"] = False
            elif not boost.is_admin():
                # can't start a service without admin; it starts by itself after a reboot anyway
                self.notes.append("поиск Windows остановлен — включится сам после перезагрузки "
                                  "(или запусти Zone как админ)")
                b["search"] = False
        if st.get("power"):
            cur = active_plan()
            if cur and cur != st.get("power_target", HIGH_PERF):
                log.info("power plan changed by the user during the game (%s), keeping it", cur)
                st["power"] = None                        # the user's own choice wins
            elif not plan_exists(st["power"]):
                log.warning("old power plan %s no longer exists, giving up on it", st["power"])
                self.notes.append("прежней схемы питания больше нет — оставил «Высокую производительность»")
                st["power"] = None
            elif set_plan(st["power"]):
                st["power"] = None
            else:
                log.warning("power plan restore failed")
        if st.get("gamemode", "untouched") != "untouched":
            try:
                reg_set(GAMEBAR_KEY, "AutoGameModeEnabled", st["gamemode"]); st["gamemode"] = "untouched"
            except OSError as e:
                log.warning("gamemode restore: %s", e)
        self.after_notes, self.notes = self.notes, []
        self.errors = sorted({n for _, n, _ in left}) + (["схема питания"] if st.get("power") else []) + \
            (["игровой режим Windows"] if st.get("gamemode", "untouched") != "untouched" else []) + \
            (["приоритеты процессов"] if b.get("game_priority") or b.get("bg_priority") else []) + \
            (["служба поиска Windows"] if b.get("search") else [])
        self.state = None
        if self.errors:
            st["closed"] = []
            write_json(STATE, st)                         # keep the record, retry on next start / next game
            log.warning("disable incomplete: %s", self.errors)
        else:
            try:
                os.remove(STATE)
            except OSError:
                pass
            log.info("disabled, all restored")
        return st

    @_locked
    def thaw(self, pid):
        """The user switched to a paused app: resume that whole app for the rest of the game."""
        st = self.state
        if not st:
            return None
        name = next((n for p, n, _ in st["paused"] if p == pid), None)
        if not name:
            return None
        keep = []
        for p, n, ctime in st["paused"]:
            if n != name:
                keep.append([p, n, ctime]); continue
            try:
                proc = psutil.Process(p)
                if abs(proc.create_time() - ctime) < 1:
                    proc.resume()
            except psutil.NoSuchProcess:
                pass
            except psutil.Error as e:
                keep.append([p, n, ctime]); log.warning("thaw %s %s: %s", n, p, e)
        st["paused"] = keep
        st.setdefault("thawed", []).append(name)
        self._save()
        log.info("thawed %s: user switched to it", name)
        return name

    @_locked
    def recover(self):
        """If Zone was killed while game mode was on (or a restore failed), undo it now."""
        st = read_json(STATE)
        if not st:
            return False
        log.info("recovering: %s", st)
        self.state = st
        self.disable()
        return True
