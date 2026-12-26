"""Test native window placement on a fresh Windows desktop, never the user's."""
import ctypes
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback
import unittest
import uuid

import psutil
import win32api
import win32con as C
import win32event
import win32gui as gui
import win32process as wp
import win32service

SCRIPT = Path(__file__).resolve()
PREFIX = 'ZiluLayoutTest_'


def spawn(role, desktop):
    info = wp.STARTUPINFO()
    info.lpDesktop = desktop
    args = [sys.executable, '-I', '-B', str(SCRIPT), role, desktop]
    handle, thread, pid, _ = wp.CreateProcess(
        sys.executable, subprocess.list2cmdline(args), None, None, False,
        C.CREATE_NO_WINDOW, None, None, info)
    thread.Close()
    return handle, pid


def verify_desktop(name):
    desktop = win32service.GetThreadDesktop(win32api.GetCurrentThreadId())
    actual = win32service.GetUserObjectInformation(desktop, C.UOI_NAME)
    if not name.startswith(PREFIX) or actual != name:
        raise RuntimeError('Refusing to run outside the isolated test desktop')
    ctypes.windll.user32.SetProcessDPIAware()


def host_windows(name):
    # Use a separate PID because production skips its own application windows.
    windows = []
    try:
        for i, rect in enumerate(((28, 33, 360, 290), (412, 35, 410, 340))):
            h = gui.CreateWindowEx(0, 'STATIC', name + str(i),
                                   C.WS_OVERLAPPEDWINDOW | C.WS_VISIBLE,
                                   *rect, 0, 0, win32api.GetModuleHandle(None), None)
            windows.append(h)
        deadline = time.monotonic() + 22
        while time.monotonic() < deadline and any(gui.IsWindow(h) for h in windows):
            gui.PumpWaitingMessages()
            time.sleep(.005)
    finally:
        for h in windows:
            if gui.IsWindow(h):
                gui.DestroyWindow(h)


def until(predicate, description, repair=None):
    limit = time.monotonic() + 3
    while time.monotonic() < limit:
        if repair:
            dropped = repair()
            if dropped:
                raise AssertionError(f'{description}: unexpectedly dropped {dropped}')
        if predicate():
            return
        time.sleep(.025)
    raise AssertionError(description)


def exercise(name):
    sys.path.insert(0, str(SCRIPT.parents[1]))
    from layout_lock import WindowLayoutLock

    child, launcher = spawn('--windows', name)
    windows = []
    lock = WindowLayoutLock()
    try:
        for i in range(2):
            def ready():
                h = gui.FindWindow('STATIC', name + str(i))
                if h and gui.IsWindowVisible(h):
                    pid = wp.GetWindowThreadProcessId(h)[1]
                    # Windows venv python.exe can delegate to the base interpreter.
                    if pid != launcher and psutil.Process(pid).ppid() != launcher:
                        raise RuntimeError('unexpected test window owner')
                    windows.append(h)
                    return True
                return False

            until(ready, 'test window did not start')
        a, b = windows
        keys = [(h, wp.GetWindowThreadProcessId(h)[1]) for h in windows]
        original = [gui.GetWindowRect(h) for h in windows]

        def restored():
            return all(not gui.IsIconic(h)
                       and gui.GetWindowPlacement(h)[1] != C.SW_SHOWMAXIMIZED
                       and gui.GetWindowRect(h) == box for h, box in zip(windows, original))

        # Exercise the production selection path and monitor loop. Only the two
        # known, isolated test handles are passed in. Never create real overlays.
        from curtain_win import CurtainController, BarAPI
        from types import SimpleNamespace
        from threading import Thread
        ctrl = CurtainController(SimpleNamespace(ai_active=False))
        ctrl.is_open, ctrl.searching, ctrl._session = True, False, object()
        ctrl._allowed = lambda *args: True
        ctrl.rects = [(0, 0, 1200, 800)]
        ctrl._fit = lambda: None
        bar = BarAPI(ctrl)
        for key in keys:
            tab = ctrl._new(dict(kind='窗口', title='Test', value=list(key)))
            tab.update(key=key, shown=True)
            ctrl.raised[key] = False
        if bar.shelf()['lockable'] != 2 or not bar.set_layout_lock(True)['ok']:
            raise AssertionError('shelf did not find both windows')
        watcher = Thread(target=ctrl._watch, args=(ctrl._session,), daemon=True)
        watcher.start()
        try:
            for h in windows:
                gui.ShowWindow(h, C.SW_MINIMIZE)
            until(restored, 'monitor did not restore windows')
            ctrl.show_search()
            if not bar.recall_layout()['ok'] or set(ctrl.raised) != set(keys):
                raise AssertionError('recall did not show both windows')
            if not bar.set_layout_lock(False)['ok'] or ctrl.locked_windows():
                raise AssertionError('unlock failed')
        finally:
            ctrl.close()
            watcher.join(1)
        if watcher.is_alive():
            raise AssertionError('monitor did not exit')
        until(restored, 'geometry after monitor exit')

        lock.capture(keys)
        if set(lock.keys) != set(keys):
            raise AssertionError('capture did not record both test windows')
        for h in windows:
            gui.ShowWindow(h, C.SW_MINIMIZE)
        until(lambda: all(gui.IsIconic(h) for h in windows), 'minimize both')
        until(restored, 'restore both minimized windows', lock.repair)

        flags = C.SWP_NOACTIVATE | C.SWP_NOZORDER
        gui.SetWindowPos(a, 0, 88, 112, 0, 0, flags | C.SWP_NOSIZE)
        gui.SetWindowPos(b, 0, 0, 0, 334, 250, flags | C.SWP_NOMOVE)
        until(lambda: all(gui.GetWindowRect(h) != box for h, box in zip(windows, original)),
              'move first window and resize second')
        until(restored, 'restore original coordinates and sizes', lock.repair)

        def maximized():
            return gui.GetWindowPlacement(b)[1] == C.SW_SHOWMAXIMIZED

        gui.ShowWindow(b, C.SW_MAXIMIZE)
        until(maximized, 'maximize')
        until(restored, 'undo maximize', lock.repair)

        # A window pinned while maximized should return to that state, too.
        gui.ShowWindow(b, C.SW_MAXIMIZE)
        until(maximized, 'maximize before capture')
        lock.capture(keys)
        gui.ShowWindow(b, C.SW_RESTORE)
        until(restored, 'leave maximized state')
        until(maximized, 'restore maximized state', lock.repair)

        lock.clear()
        gui.SetWindowPos(a, 0, 98, 96, 330, 251, flags)
        gui.ShowWindow(b, C.SW_MINIMIZE)
        for _ in range(12):
            lock.repair()
            time.sleep(.025)
        if lock.keys or gui.GetWindowRect(a) != (98, 96, 428, 347) or not gui.IsIconic(b):
            raise AssertionError('unlocked geometry or minimized state changed')
    finally:
        lock.clear()
        for i, h in enumerate(windows):
            if gui.IsWindow(h) and gui.GetWindowText(h) == name + str(i):
                gui.PostMessage(h, C.WM_CLOSE, 0, 0)
        if win32event.WaitForSingleObject(child, 1500) == C.WAIT_TIMEOUT:
            wp.TerminateProcess(child, 1)
        child.Close()


class NativeLayoutTest(unittest.TestCase):
    def test_isolated_window_pair(self):
        name = PREFIX + uuid.uuid4().hex
        desktop = win32service.CreateDesktop(name, 0, 0x1FF, None)
        try:
            with tempfile.TemporaryDirectory(prefix='ZiluNative-') as td:
                report = Path(td) / 'result.txt'
                proc, _ = spawn(str(report), name)
                try:
                    if win32event.WaitForSingleObject(proc, 30000) == C.WAIT_TIMEOUT:
                        wp.TerminateProcess(proc, 1)
                        self.fail('isolated test timed out')
                    self.assertEqual(wp.GetExitCodeProcess(proc), 0,
                                     report.read_text('utf8') if report.exists() else 'child failed')
                finally:
                    proc.Close()
        finally:
            desktop.CloseDesktop()


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[2].startswith(PREFIX):
        role, name = sys.argv[1:]
        verify_desktop(name)
        if role == '--windows':
            host_windows(name)
        else:
            try:
                exercise(name)
            except Exception:
                Path(role).write_text(traceback.format_exc(), 'utf8')
                raise
    else:
        unittest.main()
