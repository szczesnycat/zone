"""Zone boost: things that actually help a game run smoother, each one written down and undone after.
Made by The_Histi"""
import ctypes
import ctypes.wintypes as wt
import subprocess

import psutil

import core

ULTIMATE_TEMPLATE = "e9a42b02-d5df-448d-aa00-03f14749eb61"   # Windows' hidden "Ultimate Performance" plan

# id -> (title, what it does, effect badge, needs admin)
TWEAKS = {
    "game_priority": ("Высокий приоритет игре",
                      "Процессор в первую очередь отдаётся игре, а не фону. Если запущен античит (EAC, BattlEye, "
                      "Vanguard, FACEIT…), игру не трогает — чтобы не было вопросов.", "помогает, если процессор загружен на 100%", False),
    "bg_priority": ("Фон — пониже",
                    "Браузеры, лаунчеры и то, что ты отметил «Не трогать» среди торрентов и облаков, получают "
                    "приоритет ниже обычного. Голосовые чаты, стримы и неизвестные программы — не трогает.",
                    "фон не отбирает процессор", False),
    "trim_ram": ("Освободить память",
                 "Срабатывает, только если занято больше 85% ОЗУ: фоновые программы отдают неиспользуемую память. "
                 "Если потом переключишься на них, первые секунды они могут подтормаживать.",
                 "помогает, если ОЗУ занята почти вся", False),
    "ultimate": ("Максимальная производительность",
                 "Скрытая схема питания Windows: процессор не сбрасывает частоту и не «засыпает» ядрами.",
                 "частота процессора не скачет", False),
    "standby": ("Очистить кэш памяти (эксперимент)",
                "Как ISLC: сбрасывает кэш Windows, но только если свободной памяти меньше 15%. Может и навредить — "
                "игре придётся заново читать файлы с диска. Включай, если без этого фризы.",
                "помогает на 8–16 ГБ ОЗУ", True),
    "search": ("Пауза индексации поиска",
               "Служба поиска Windows не роется в диске, пока ты играешь. После игры запускается снова.",
               "диск не занят поиском", True),
}
DEFAULT_ON = {"game_priority", "bg_priority", "trim_ram", "ultimate"}   # standby: experimental, off

PROCESS_SET_QUOTA = 0x0100
PROCESS_QUERY_INFORMATION = 0x0400


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


# --------------------------------------------------------------------------- priorities
def set_priority(proc, cls, st, key, save):
    """Record [pid, create_time, old class], save, change; if the change fails, drop the record again."""
    try:
        old = proc.nice()
        if old == cls:
            return False
        rec = [proc.pid, proc.create_time(), old]
    except psutil.Error:
        return False
    st["boost"].setdefault(key, []).append(rec); save()
    try:
        proc.nice(cls)
        return True
    except psutil.Error:
        st["boost"][key].remove(rec); save()
        return False


def restore_priorities(records):
    left = []
    for pid, ctime, old in records:
        try:
            p = psutil.Process(pid)
            if abs(p.create_time() - ctime) < 1:
                p.nice(old)
        except psutil.NoSuchProcess:
            pass
        except psutil.Error:
            try:
                if psutil.Process(pid).nice() == old:     # can't set it, but it's already back: nothing to do
                    continue
            except psutil.Error:
                pass
            left.append([pid, ctime, old])
    return left


# --------------------------------------------------------------------------- memory
def trim_working_set(pid):
    """Ask Windows to page out what a process isn't using right now. Returns bytes freed (approx.)."""
    try:
        before = psutil.Process(pid).memory_info().rss
    except psutil.Error:
        return 0
    k32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
    k32.OpenProcess.restype = wt.HANDLE
    h = k32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION, False, pid)
    if not h:
        return 0
    try:
        psapi.EmptyWorkingSet(h)
    finally:
        k32.CloseHandle(h)
    try:
        return max(0, before - psutil.Process(pid).memory_info().rss)
    except psutil.Error:
        return 0


def purge_standby_list():
    """Same call RAMMap / ISLC use. Needs admin (SeProfileSingleProcessPrivilege)."""
    ntdll, advapi = ctypes.windll.ntdll, ctypes.windll.advapi32

    class LUID(ctypes.Structure):
        _fields_ = [("Low", wt.DWORD), ("High", wt.LONG)]

    class TP(ctypes.Structure):
        _fields_ = [("Count", wt.DWORD), ("Luid", LUID), ("Attr", wt.DWORD)]

    tok = wt.HANDLE()
    if not advapi.OpenProcessToken(ctypes.windll.kernel32.GetCurrentProcess(), 0x20 | 0x8, ctypes.byref(tok)):
        return False
    luid = LUID()
    advapi.LookupPrivilegeValueW(None, "SeProfileSingleProcessPrivilege", ctypes.byref(luid))
    tp = TP(1, luid, 0x2)
    advapi.AdjustTokenPrivileges(tok, False, ctypes.byref(tp), 0, None, None)
    ctypes.windll.kernel32.CloseHandle(tok)
    cmd = ctypes.c_int(4)                                # MemoryPurgeStandbyList
    return ntdll.NtSetSystemInformation(80, ctypes.byref(cmd), ctypes.sizeof(cmd)) == 0   # SystemMemoryListInformation


# --------------------------------------------------------------------------- power plan
def ultimate_plan(cfg):
    """GUID of our copy of the Ultimate Performance plan; created once, then reused."""
    guid = cfg.get("ultimate_guid")
    if guid and core.plan_exists(guid):
        return guid
    found = existing_ultimate()                          # made earlier (by Zone or by hand): reuse, don't pile up copies
    if found:
        cfg["ultimate_guid"] = found; core.save_cfg(cfg)
        return found
    try:
        out = subprocess.run(["powercfg", "-duplicatescheme", ULTIMATE_TEMPLATE], capture_output=True,
                             creationflags=core.NO_WINDOW, timeout=15).stdout.decode("cp866", "ignore")
    except (OSError, subprocess.SubprocessError):
        return None
    import re
    m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", out, re.I)
    if not m:
        return None
    cfg["ultimate_guid"] = m.group(1).lower()
    core.save_cfg(cfg)
    core.log.info("created Ultimate Performance plan %s", cfg["ultimate_guid"])
    return cfg["ultimate_guid"]


def existing_ultimate():
    try:
        out = subprocess.run(["powercfg", "/list"], capture_output=True, creationflags=core.NO_WINDOW,
                             timeout=10).stdout.decode("cp866", "ignore")
    except (OSError, subprocess.SubprocessError):
        return None
    import re
    for line in out.splitlines():
        m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", line, re.I)
        if m and re.search(r"максимальная производительность|ultimate performance", line, re.I):
            return m.group(1).lower()
    return None


# --------------------------------------------------------------------------- services
def service_running(name):
    try:
        return psutil.win_service_get(name).status() == "running"
    except Exception:  # noqa: BLE001 - no such service / no access
        return False


def service(cmd, name):
    try:
        return subprocess.run(["sc", cmd, name], capture_output=True, creationflags=core.NO_WINDOW,
                              timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# --------------------------------------------------------------------------- Xbox background recording
DVR = [(r"System\GameConfigStore", "GameDVR_Enabled"),
       (r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled")]


def dvr_off():
    return all(core.reg_get(k, v) == 0 for k, v in DVR)


def set_dvr(off, cfg):
    """Not tied to a game session: Windows reads this when a game starts, so it has to be set beforehand.
    The original values are kept in the config and put back when the option is unticked. Returns success."""
    try:
        if off:
            cfg.setdefault("dvr_orig", {f"{k}|{v}": core.reg_get(k, v) for k, v in DVR})
            core.save_cfg(cfg)
            for k, v in DVR:
                core.reg_set(k, v, 0)
        else:
            orig = cfg.get("dvr_orig", {})
            for k, v in DVR:
                core.reg_set(k, v, orig.get(f"{k}|{v}"))
            cfg.pop("dvr_orig", None); core.save_cfg(cfg)
        return True
    except OSError as e:
        core.log.warning("xbox recording: %s", e)
        return False


def low_memory():
    return psutil.virtual_memory().percent > 85


def on_battery():
    try:
        b = psutil.sensors_battery()
        return bool(b and not b.power_plugged)
    except Exception:  # noqa: BLE001
        return False


ANTICHEATS = {"easyanticheat", "easyanticheat_eos", "beservice", "beclient", "battleye", "vgc", "vgtray",
              "faceitclient", "faceit", "faceitservice", "eaanticheat.gameservice", "xigncode", "xcoronahost",
              "gameguard", "gamemon", "gamemon64", "npggnt", "ricochet", "mhyprot", "acesvc", "tencentace"}


def anticheat_running():
    for p in psutil.process_iter(["name"]):
        if core.base(p.info["name"]) in ANTICHEATS:
            return core.base(p.info["name"])
    return None
