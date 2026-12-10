"""Zone — honest game mode. Everything it changes it puts back.
Made by The_Histi"""
import glob
import json
import os
import re
import subprocess
import winreg

import psutil

DATA = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Zone")
CFG = os.path.join(DATA, "config.json")
STATE = os.path.join(DATA, "active.json")   # what we changed; survives a crash so we can undo it
NO_WINDOW = 0x08000000

HIGH_PERF = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
TOASTS_KEY = r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings"
TOASTS_VAL = "NOC_GLOBAL_SETTING_TOASTS_ENABLED"
GAMEBAR_KEY = r"Software\Microsoft\GameBar"

# exe name (lowercase, no .exe) -> (group, default action)
KNOWN = {
    "chrome": ("Браузеры", "keep"), "msedge": ("Браузеры", "keep"), "firefox": ("Браузеры", "keep"),
    "opera": ("Браузеры", "keep"), "browser": ("Браузеры", "keep"), "brave": ("Браузеры", "keep"),
    "vivaldi": ("Браузеры", "keep"),
    "tide": ("Загрузки", "pause"), "qbittorrent": ("Загрузки", "pause"), "utorrent": ("Загрузки", "pause"),
    "bittorrent": ("Загрузки", "pause"), "transmission-qt": ("Загрузки", "pause"),
    "onedrive": ("Синхронизация", "pause"), "dropbox": ("Синхронизация", "pause"),
    "googledrivefs": ("Синхронизация", "pause"), "yandexdisk2": ("Синхронизация", "pause"),
    "ccxprocess": ("Синхронизация", "pause"), "creative cloud": ("Синхронизация", "pause"),
    "telegram": ("Мессенджеры", "keep"), "discord": ("Мессенджеры", "keep"), "whatsapp": ("Мессенджеры", "keep"),
    "ms-teams": ("Мессенджеры", "keep"), "slack": ("Мессенджеры", "keep"),
    "spotify": ("Музыка", "keep"), "yandexmusic": ("Музыка", "keep"),
    "epicgameslauncher": ("Лаунчеры", "keep"), "eadesktop": ("Лаунчеры", "keep"), "battle.net": ("Лаунчеры", "keep"),
    "ubisoftconnect": ("Лаунчеры", "keep"),
}

# never touched: Windows, drivers, anti-cheats, launchers the game needs, overlays, and ourselves
NEVER = {
    "system", "registry", "smss", "csrss", "wininit", "winlogon", "services", "lsass", "svchost", "dwm",
    "explorer", "sihost", "fontdrvhost", "ctfmon", "taskhostw", "runtimebroker", "searchhost", "startmenuexperiencehost",
    "shellexperiencehost", "textinputhost", "applicationframehost", "systemsettings", "securityhealthsystray",
    "msmpeng", "nissrv", "audiodg", "conhost", "dllhost", "wudfhost", "spoolsv", "lsaiso", "memory compression",
    "steam", "steamwebhelper", "steamservice", "gameoverlayui", "gameoverlayui64",
    "rockstarservice", "launcher", "socialclubhelper", "playrdr2",
    "easyanticheat", "easyanticheat_eos", "beservice", "vgc", "vgtray", "faceitclient", "faceit", "eaanticheat.gameservice",
    "nvcontainer", "nvdisplay.container", "nvidia overlay", "nvidia share", "nvsphelper64", "amdrsserv", "radeonsoftware",
    "pulse", "zone", "python", "pythonw", "claude", "code", "powershell", "pwsh", "cmd", "windowsterminal", "openconsole",
    "obs64", "obs32", "presentmon-2.6.1-x64", "msedgewebview2", "widgets", "phoneexperiencehost",
}

DEFAULTS = {"actions": {}, "power": True, "toasts": True, "gamemode": True, "auto": True}


def load_cfg():
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        cfg.update(json.load(open(CFG, encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return cfg


def save_cfg(cfg):
    os.makedirs(DATA, exist_ok=True)
    json.dump(cfg, open(CFG, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def base(name):
    n = (name or "").lower()
    return n[:-4] if n.endswith(".exe") else n


# --------------------------------------------------------------------------- power plan
def active_plan():
    out = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True, text=True,
                         creationflags=NO_WINDOW, encoding="cp866", errors="ignore").stdout
    m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", out, re.I)
    return m.group(1).lower() if m else None


def set_plan(guid):
    return subprocess.run(["powercfg", "/setactive", guid], capture_output=True,
                          creationflags=NO_WINDOW).returncode == 0


# --------------------------------------------------------------------------- registry helpers (HKCU only)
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
            except OSError:
                pass
        else:
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, int(value))


# --------------------------------------------------------------------------- games
def game_folders():
    """Install folders of Steam / Epic / Rockstar games, so we never pause the game itself."""
    folders = set()
    try:
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam")
        root = winreg.QueryValueEx(k, "SteamPath")[0]
        libs = {os.path.normpath(root)}
        txt = open(os.path.join(root, "steamapps", "libraryfolders.vdf"), encoding="utf-8").read()
        libs |= {os.path.normpath(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', txt)}
        for lib in libs:
            common = os.path.join(lib, "steamapps", "common")
            if os.path.isdir(common):
                folders |= {os.path.join(common, d) for d in os.listdir(common)}
    except OSError:
        pass
    for m in glob.glob(r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests\*.item"):
        try:
            loc = json.load(open(m, encoding="utf-8")).get("InstallLocation")
            if loc:
                folders.add(loc)
        except (OSError, ValueError):
            pass
    for hive in (r"SOFTWARE\WOW6432Node\Rockstar Games", r"SOFTWARE\Rockstar Games"):
        try:
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, hive)
            i = 0
            while True:
                sub = winreg.EnumKey(k, i); i += 1
                if sub in ("Launcher", "Rockstar Games Social Club", "Social Club"):
                    continue
                try:
                    folders.add(winreg.QueryValueEx(winreg.OpenKey(k, sub), "InstallFolder")[0])
                except OSError:
                    pass
        except OSError:
            pass
    return {os.path.normcase(os.path.abspath(f)) + os.sep for f in folders if f and os.path.isdir(f)}


def running_game(folders):
    """(name, pid) of the heaviest running process from a game folder, or None."""
    best = None
    for p in psutil.process_iter(["exe", "name", "memory_info"]):
        exe = p.info.get("exe")
        if not exe:
            continue
        e = os.path.normcase(exe)
        if not any(e.startswith(f) for f in folders):
            continue
        n = base(p.info["name"])
        if n.startswith(("unins", "crash", "setup", "launcher", "play")) or n in NEVER:
            continue
        mem = p.info["memory_info"].rss if p.info.get("memory_info") else 0
        if mem > 300 * 2**20 and (best is None or mem > best[2]):
            best = (os.path.splitext(os.path.basename(exe))[0], p.pid, mem)
    return (best[0], best[1]) if best else None


# --------------------------------------------------------------------------- background apps
def protected_pids():
    """Us and everything above us (the terminal / app that started Zone)."""
    pids = set()
    try:
        p = psutil.Process()
        while p:
            pids.add(p.pid)
            p = p.parent()
    except psutil.Error:
        pass
    return pids


def background_apps(game_dirs):
    """Group running user apps by exe: {name: {"pids": [...], "ram": bytes, "group": str, "default": str}}"""
    me = protected_pids()
    user = psutil.Process().username()
    apps = {}
    for p in psutil.process_iter(["name", "exe", "username", "memory_info"]):
        try:
            if p.pid in me or p.info.get("username") != user:
                continue
            n = base(p.info["name"])
            if not n or n in NEVER:
                continue
            exe = os.path.normcase(p.info.get("exe") or "")
            if not exe or exe.startswith(os.path.normcase(os.environ.get("SystemRoot", r"C:\Windows"))):
                continue
            if any(exe.startswith(f) for f in game_dirs):
                continue
            a = apps.setdefault(n, {"pids": [], "ram": 0, "group": KNOWN.get(n, ("Другое", "keep"))[0],
                                    "default": KNOWN.get(n, ("Другое", "keep"))[1], "exe": p.info["exe"]})
            a["pids"].append(p.pid)
            a["ram"] += p.info["memory_info"].rss if p.info.get("memory_info") else 0
        except psutil.Error:
            continue
    # hide small unknown helpers, keep everything we know about
    return {n: a for n, a in apps.items() if n in KNOWN or a["ram"] > 120 * 2**20}


# --------------------------------------------------------------------------- the switch
class GameMode:
    def __init__(self):
        self.cfg = load_cfg()
        self.state = None
        self.recover()

    @property
    def on(self):
        return self.state is not None

    def _save_state(self):
        os.makedirs(DATA, exist_ok=True)
        json.dump(self.state, open(STATE, "w", encoding="utf-8"))

    def enable(self, game=None):
        if self.on:
            return self.state
        game_dirs = game_folders()
        st = {"game": game, "power": None, "toasts": "untouched", "gamemode": "untouched",
              "paused": [], "closed": []}
        self.state = st
        self._save_state()                      # save early: if we crash midway we can still undo
        if self.cfg["power"]:
            cur = active_plan()
            if cur and cur != HIGH_PERF and set_plan(HIGH_PERF):
                st["power"] = cur
        if self.cfg["toasts"]:
            st["toasts"] = reg_get(TOASTS_KEY, TOASTS_VAL)
            reg_set(TOASTS_KEY, TOASTS_VAL, 0)
        if self.cfg["gamemode"]:
            st["gamemode"] = reg_get(GAMEBAR_KEY, "AutoGameModeEnabled")
            reg_set(GAMEBAR_KEY, "AutoGameModeEnabled", 1)
        apps = background_apps(game_dirs)
        for name, a in apps.items():
            action = self.cfg["actions"].get(name, a["default"])
            for pid in a["pids"]:
                try:
                    p = psutil.Process(pid)
                    if action == "pause":
                        p.suspend()
                        st["paused"].append([pid, name, p.create_time()])
                    elif action == "close":
                        p.terminate()
                        if name not in st["closed"]:
                            st["closed"].append(name)
                except psutil.Error:
                    pass
        self._save_state()
        return st

    def disable(self):
        st = self.state
        if not st:
            return None
        for pid, name, ctime in st["paused"]:
            try:
                p = psutil.Process(pid)
                if abs(p.create_time() - ctime) < 1:     # same process, not a reused pid
                    p.resume()
            except psutil.Error:
                pass
        if st.get("power"):
            set_plan(st["power"])
        if st.get("toasts") != "untouched":
            reg_set(TOASTS_KEY, TOASTS_VAL, st["toasts"])
        if st.get("gamemode") != "untouched":
            reg_set(GAMEBAR_KEY, "AutoGameModeEnabled", st["gamemode"])
        self.state = None
        try:
            os.remove(STATE)
        except OSError:
            pass
        return st

    def recover(self):
        """If Zone was killed while game mode was on, undo everything now."""
        try:
            self.state = json.load(open(STATE, encoding="utf-8"))
        except (OSError, ValueError):
            self.state = None
            return False
        self.disable()
        return True
