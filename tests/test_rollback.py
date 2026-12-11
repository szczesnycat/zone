"""Rollback tests on real processes. Run: python tests/test_rollback.py
Uses a throwaway %APPDATA%, never pauses your real programs."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import ctypes
import unittest
import winreg

TMP = tempfile.mkdtemp(prefix="zone-test-")
os.environ["APPDATA"] = TMP                       # must happen before importing core
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import psutil  # noqa: E402
import core    # noqa: E402

CHILD = "import subprocess,sys,time;subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)']);time.sleep(120)"


def kill_leftovers():
    """Fake apps from earlier interrupted runs."""
    for q in psutil.process_iter(["exe"]):
        if q.info["exe"] and "zone-test-" in q.info["exe"]:
            try:
                q.resume(); q.kill()
            except psutil.Error:
                pass


kill_leftovers()


def fake_app(name):
    """A copy of python.exe named like a torrent client, with one child process.
    Each call gets its own folder: a previous copy may still hold its files open for a moment."""
    os.makedirs(os.path.join(TMP, "apps"), exist_ok=True)
    d = os.path.join(tempfile.mkdtemp(dir=os.path.join(TMP, "apps")), name)
    os.makedirs(d)
    for f in os.listdir(sys.base_prefix):
        if f == "python.exe" or (f.endswith(".dll") and f.startswith(("python", "vcruntime"))):
            shutil.copy(os.path.join(sys.base_prefix, f), d)
    exe = os.path.join(d, name + ".exe")
    os.replace(os.path.join(d, "python.exe"), exe)
    # via "start" so it is NOT our child (Zone never touches its own children)
    subprocess.run(["cmd", "/c", "start", "", "/b", exe, "-c", CHILD],   # /b: no window on the desktop
                   env=dict(os.environ, PYTHONHOME=sys.base_prefix), creationflags=core.NO_WINDOW)
    for _ in range(150):                         # slow CI machines: wait up to 30 s
        mine = [q for q in psutil.process_iter(["exe"]) if q.info["exe"] and q.info["exe"].lower() == exe.lower()]
        top = [q for q in mine if q.ppid() not in {m.pid for m in mine}]
        if top and len(mine) >= 2:               # the app AND its own child are up (conhost doesn't count)
            return top[0]
        time.sleep(0.2)
    raise RuntimeError("fake app did not start")


FAKES = {"qbittorrent", "chrome", "fakegame", "wallpaper64"}
_real_background_apps = core.background_apps
core.background_apps = lambda dirs: {n: a for n, a in _real_background_apps(dirs).items() if n in FAKES}
# ^ tests only ever see their own fake programs: never touch the real Chrome, Discord etc. of whoever runs them


def statuses(proc):
    return {t.status() for t in [proc] + proc.children(recursive=True) if core.base(t.name()) not in core.NEVER}


class Rollback(unittest.TestCase):
    def setUp(self):
        self.app = fake_app("qbittorrent")
        self.mode = core.GameMode()
        real = core.background_apps(set())
        self.mode.cfg.update(power=False, gamemode=False,
                             actions={n: "keep" for n in real if n != "qbittorrent"})
        self.mode.cfg["actions"]["qbittorrent"] = "pause"

    def tearDown(self):
        for t in [self.app] + self.app.children(recursive=True):
            try:
                t.resume(); t.kill()
            except psutil.Error:
                pass
        if os.path.exists(core.STATE):
            os.remove(core.STATE)

    def test_pause_whole_tree_and_resume(self):
        self.mode.enable("Test")
        self.assertEqual(statuses(self.app), {psutil.STATUS_STOPPED})
        self.assertEqual(len(core.read_json(core.STATE)["paused"]), 2)   # parent + child recorded
        self.mode.disable()
        self.assertNotIn(psutil.STATUS_STOPPED, statuses(self.app))
        self.assertFalse(os.path.exists(core.STATE))

    def test_crash_recovery(self):
        self.mode.enable("Test")
        del self.mode                                   # "crash": nobody calls disable()
        again = core.GameMode()                         # next start
        self.assertFalse(again.on)
        self.assertNotIn(psutil.STATUS_STOPPED, statuses(self.app))
        self.assertFalse(os.path.exists(core.STATE))

    def test_failed_restore_is_kept_and_retried(self):
        self.mode.enable("Test")
        self.mode.state["power"] = core.HIGH_PERF                         # pretend the old plan exists...
        orig = core.set_plan, core.active_plan
        core.set_plan = lambda g: False                                    # ...but switching back fails
        core.active_plan = lambda: core.HIGH_PERF                          # same on any machine (CI too)
        try:
            self.mode.disable()
        finally:
            core.set_plan, core.active_plan = orig
        self.assertIn("схема питания", self.mode.errors)
        self.assertNotIn(psutil.STATUS_STOPPED, statuses(self.app))      # apps resumed anyway
        self.assertTrue(os.path.exists(core.STATE))                      # failure kept on record
        st = core.read_json(core.STATE); st["power"] = None; core.write_json(core.STATE, st)
        core.GameMode()                                                  # retry on next start
        self.assertFalse(os.path.exists(core.STATE))

    def test_reused_pid_not_resumed(self):
        core.write_json(core.STATE, {"game": None, "power": None, "gamemode": "untouched", "closed": [],
                                     "paused": [[self.app.pid, "x", self.app.create_time() - 100]]})
        self.app.suspend()
        core.GameMode()                                 # must NOT resume a process that isn't ours
        self.assertEqual(self.app.status(), psutil.STATUS_STOPPED)


class Safety(unittest.TestCase):
    def setUp(self):
        self.app = fake_app("qbittorrent")
        self.mode = core.GameMode()
        real = core.background_apps(set())
        self.mode.cfg.update(power=False, gamemode=False,
                             actions={n: "keep" for n in real if n != "qbittorrent"})
        self.mode.cfg["actions"]["qbittorrent"] = "pause"
        self.orig = (core.GAMEBAR_KEY, core.foreground_pid, psutil.Process.suspend)

    def tearDown(self):
        core.GAMEBAR_KEY, core.foreground_pid, psutil.Process.suspend = self.orig
        Rollback.tearDown(self)
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\ZoneTest")
        except OSError:
            pass

    def test_registry_restored(self):
        core.GAMEBAR_KEY = r"Software\ZoneTest"                     # a throwaway key, not the real one
        core.reg_set(core.GAMEBAR_KEY, "AutoGameModeEnabled", 0)
        self.mode.cfg["gamemode"] = True
        self.mode.enable("Test")
        self.assertEqual(core.reg_get(core.GAMEBAR_KEY, "AutoGameModeEnabled"), 1)
        self.mode.disable()
        self.assertEqual(core.reg_get(core.GAMEBAR_KEY, "AutoGameModeEnabled"), 0)

    def test_foreground_app_skipped_whole(self):
        child = [c for c in self.app.children() if c.name().lower() == "qbittorrent.exe"][0].pid
        core.foreground_pid = lambda: child                          # user is looking at the child's window
        self.mode.enable("Test")
        self.assertNotIn(psutil.STATUS_STOPPED, statuses(self.app))  # neither parent nor child frozen
        self.mode.disable()

    def test_thaw_when_user_switches_to_it(self):
        self.mode.enable("Test")
        self.assertEqual(statuses(self.app), {psutil.STATUS_STOPPED})
        self.assertEqual(self.mode.thaw(self.app.pid), "qbittorrent")
        self.assertNotIn(psutil.STATUS_STOPPED, statuses(self.app))      # whole app, child too
        self.assertEqual(core.read_json(core.STATE)["paused"], [])
        self.mode.disable()

    def test_power_plan_changed_by_user_is_kept(self):
        self.mode.enable("Test")
        self.mode.state["power"] = "11111111-2222-3333-4444-555555555555"   # an old plan that no longer exists
        self.mode.disable()
        self.assertNotIn("схема питания", self.mode.errors)                # dropped instead of retrying forever
        self.assertFalse(os.path.exists(core.STATE))

    def test_crash_in_the_middle_of_enable(self):
        calls = []
        real = psutil.Process.suspend

        def flaky(proc):
            calls.append(proc.pid)
            if len(calls) == 2:
                raise KeyboardInterrupt("simulated crash")         # dies after freezing one process
            real(proc)
        psutil.Process.suspend = flaky
        with self.assertRaises(KeyboardInterrupt):
            self.mode.enable("Test")
        psutil.Process.suspend = real
        self.assertIn(psutil.STATUS_STOPPED, statuses(self.app))     # half-frozen app left behind
        core.GameMode()                                              # next start
        self.assertNotIn(psutil.STATUS_STOPPED, statuses(self.app))
        self.assertFalse(os.path.exists(core.STATE))


class Boost(unittest.TestCase):
    def setUp(self):
        self.game = fake_app("fakegame")
        self.bg = fake_app("chrome")                                    # a "kept" app: lowered, not paused
        self.mode = core.GameMode()
        self.mode.cfg.update(power=False, gamemode=False, actions={"chrome": "keep"},
                             boost=["game_priority", "bg_priority", "trim_ram"])

    def tearDown(self):
        for app in (self.game, self.bg):
            for t in [app] + app.children(recursive=True):
                try:
                    t.kill()
                except psutil.Error:
                    pass
        if os.path.exists(core.STATE):
            os.remove(core.STATE)

    def test_priorities_set_and_restored(self):
        g0, b0 = self.game.nice(), self.bg.nice()          # CI runners start processes below normal
        self.mode.enable("FakeGame", self.game.pid)
        self.assertEqual(self.game.nice(), psutil.HIGH_PRIORITY_CLASS)
        self.assertEqual(self.bg.nice(), psutil.BELOW_NORMAL_PRIORITY_CLASS)
        self.mode.disable()
        self.assertEqual((self.game.nice(), self.bg.nice()), (g0, b0))
        self.assertFalse(os.path.exists(core.STATE))

    def test_priorities_restored_after_crash(self):
        g0, b0 = self.game.nice(), self.bg.nice()
        self.mode.enable("FakeGame", self.game.pid)
        self.assertEqual(self.game.nice(), psutil.HIGH_PRIORITY_CLASS)
        del self.mode
        core.GameMode()
        self.assertEqual((self.game.nice(), self.bg.nice()), (g0, b0))

    def test_trim_frees_memory(self):
        import boost
        big = subprocess.Popen([self.bg.exe(), "-c", "b=bytearray(300*2**20);import time;time.sleep(30)"],
                               env=dict(os.environ, PYTHONHOME=sys.base_prefix), creationflags=core.NO_WINDOW)
        time.sleep(2)
        try:
            self.assertGreater(boost.trim_working_set(big.pid), 100 * 2**20)   # idle pages go out of RAM
            self.assertEqual(big.poll(), None)                                   # and the program keeps running
        finally:
            big.kill()

    def test_xbox_recording_switch_restores_original(self):
        import boost
        orig = boost.DVR
        boost.DVR = [(r"Software\ZoneTest\A", "GameDVR_Enabled"), (r"Software\ZoneTest\B", "AppCaptureEnabled")]
        try:
            core.reg_set(boost.DVR[0][0], boost.DVR[0][1], 1)                  # was on; second value never existed
            cfg = core.load_cfg()
            boost.set_dvr(True, cfg)
            self.assertTrue(boost.dvr_off())
            boost.set_dvr(False, cfg)
            self.assertEqual(core.reg_get(*boost.DVR[0]), 1)
            self.assertIsNone(core.reg_get(*boost.DVR[1]))                      # deleted again, not left as 0
        finally:
            boost.DVR = orig
            for k in ("A", "B", ""):
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"Software\ZoneTest\{k}".rstrip("\\"))
                except OSError:
                    pass


class Denied(unittest.TestCase):
    """Anti-cheats and admin processes refuse access: Zone must not leave records it can never undo."""
    def setUp(self):
        self.app = fake_app("qbittorrent")
        self.game = fake_app("fakegame")
        self.mode = core.GameMode()
        self.mode.cfg.update(power=False, gamemode=False, actions={"qbittorrent": "pause"},
                             boost=["game_priority"])
        self.orig = (psutil.Process.suspend, psutil.Process.nice)

    def tearDown(self):
        psutil.Process.suspend, psutil.Process.nice = self.orig
        Rollback.tearDown(self)
        for t in [self.game] + self.game.children(recursive=True):
            try:
                t.kill()
            except psutil.Error:
                pass

    def test_denied_suspend_leaves_no_record(self):
        def deny(proc):
            raise psutil.AccessDenied(proc.pid)
        psutil.Process.suspend = deny
        self.mode.enable("Test")
        self.assertEqual(core.read_json(core.STATE)["paused"], [])
        self.mode.disable()
        self.assertEqual(self.mode.errors, [])
        self.assertFalse(os.path.exists(core.STATE))

    def test_denied_priority_leaves_no_record(self):
        real = psutil.Process.nice

        def deny(proc, value=None):
            if value is not None:
                raise psutil.AccessDenied(proc.pid)
            return real(proc)
        psutil.Process.nice = deny
        self.mode.enable("FakeGame", self.game.pid)
        self.assertEqual(core.read_json(core.STATE)["boost"]["game_priority"], [])
        self.mode.disable()
        self.assertEqual(self.mode.errors, [])


class SingleInstance(unittest.TestCase):
    def test_second_copy_refused(self):
        name = "Local\\ZoneTestLock"
        h = core.instance_lock(name)
        self.assertIsNotNone(h)
        code = f"import sys;sys.path.insert(0,{os.path.dirname(core.__file__)!r});import core;" \
               f"print(core.instance_lock({name!r}) is None)"
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                             creationflags=core.NO_WINDOW).stdout.strip()
        self.assertEqual(out, "True")
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(h))


class Detection(unittest.TestCase):
    def test_game_found_and_tools_ignored(self):
        game = fake_app("FakeGame")
        tool = fake_app("wallpaper64")
        BIG = "b=bytearray(400*2**20);import time;time.sleep(30)"
        try:
            folders = {os.path.normcase(os.path.join(TMP, "apps")) + os.sep}
            self.assertIsNone(core.running_game(folders))               # under 300 MB: not a game
            wp = subprocess.Popen([tool.exe(), "-c", BIG], env=dict(os.environ, PYTHONHOME=sys.base_prefix),
                                  creationflags=core.NO_WINDOW)
            time.sleep(2)
            self.assertIsNone(core.running_game(folders))               # big, but Wallpaper Engine is not a game
            big = subprocess.Popen([game.exe(), "-c", BIG],
                                   env=dict(os.environ, PYTHONHOME=sys.base_prefix), creationflags=core.NO_WINDOW)
            time.sleep(2)
            self.assertEqual(core.running_game(folders), ("FakeGame", big.pid))
            big.kill(); wp.kill()
        finally:
            for p in (game, tool):
                for t in [p] + p.children(recursive=True):
                    try:
                        t.kill()
                    except psutil.Error:
                        pass


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        kill_leftovers(); time.sleep(0.5)
        shutil.rmtree(TMP, ignore_errors=True)
