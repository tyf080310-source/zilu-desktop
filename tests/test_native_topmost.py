"""Exercise delayed Win32 z-order changes on a private, non-input desktop."""
import multiprocessing as mp
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import unittest
import uuid

import win32api
import win32con as C
import win32event
import win32gui as gui
import win32process as wp
import win32service as svc

SCRIPT = Path(__file__).resolve()
PREFIX = 'ZiluTopmostTest_'


def verify_desktop(name):
    desktop = svc.GetThreadDesktop(win32api.GetCurrentThreadId())
    actual = svc.GetUserObjectInformation(desktop, C.UOI_NAME)
    if not re.fullmatch(PREFIX + '[0-9a-f]{32}', name) or actual != name:
        raise RuntimeError('Expected an isolated test desktop')


def host(name, pipe, owned):
    # Production identify() ignores windows in the controller's own process.
    verify_desktop(name)
    windows = []
    try:
        def create(flags, owner=0):
            h = gui.CreateWindowEx(flags, 'STATIC', name, C.WS_POPUP,
                                   0, 0, 320, 240, owner, 0, 0, None)
            windows.append(h)
            gui.ShowWindow(h, C.SW_SHOWNOACTIVATE)
            return h

        tool = C.WS_EX_NOACTIVATE | C.WS_EX_TOOLWINDOW
        if owned:
            main = create(C.WS_EX_APPWINDOW)
            create(C.WS_EX_APPWINDOW | C.WS_EX_TOPMOST)
            create(tool | C.WS_EX_TOPMOST, main)
            create(tool, main)
        else:
            for flag in (0, C.WS_EX_TOPMOST):
                create(tool | flag)
        pipe.send(windows)
        while True:
            gui.PumpWaitingMessages()
            if pipe.poll(.005):
                action = pipe.recv()
                if action == 'stop':
                    return
                if action in ('pause', 'stall'):
                    pipe.send(action)
                    # Delay queued SWP_ASYNCWINDOWPOS operations until the controller
                    # has re-raised the windows. Bound this wait even on test failure.
                    pipe.poll(4 if action == 'stall' else .5)
                if action == 'resume':
                    # Drain earlier z-order changes before acknowledging the sample.
                    gui.PumpWaitingMessages()
                    pipe.send(action)
    finally:
        for h in reversed(windows):
            gui.DestroyWindow(h)


def exercise(name, owned):
    # focus_core creates a data folder during import. Keep it in the temp tree.
    root = Path.cwd()
    source = SCRIPT.parents[1]
    (root / 'backend').mkdir()
    for folder in (source, source / 'backend'):
        for module in folder.glob('*.py'):
            shutil.copyfile(module, root / module.relative_to(source))
    sys.path.insert(0, str(root))
    from curtain_win import CurtainController

    ctrl = CurtainController(None)
    ctrl._allowed = lambda *_: True
    ctrl._session, ctrl.is_open = object(), True
    pipe, child_pipe = mp.Pipe()
    child = mp.Process(target=host, args=(name, child_pipe, owned))
    child.start()
    child_pipe.close()
    try:
        # A concurrent release build can slow the fresh Python process startup.
        if not pipe.poll(12):
            raise AssertionError('Window host did not start')
        windows = pipe.recv()
        if any(wp.GetWindowThreadProcessId(h)[1] != child.pid for h in windows):
            raise AssertionError('Unexpected window owner')
        # Only the two top-level windows are selected. The owner's palettes
        # are affected by Win32 as a side effect, never raised directly here.
        tabs = [dict(key=(h, child.pid), host='') for h in windows[:2]]

        def expect(expected):
            deadline = time.monotonic() + 3
            while True:
                actual = [bool(gui.GetWindowLong(h, C.GWL_EXSTYLE) & C.WS_EX_TOPMOST)
                          for h in windows]
                if actual == expected:
                    return
                if time.monotonic() > deadline:
                    raise AssertionError(f'Topmost flags: expected {expected}, got {actual}')
                time.sleep(.01)

        def signal(action):
            pipe.send(action)
            if not pipe.poll(2) or pipe.recv() != action:
                raise AssertionError(f'Host did not {action}')

        def raise_pair():
            for tab in tabs:
                if not ctrl._raise(tab, focus=False):
                    raise AssertionError('Raise failed')

        if owned:
            original = [False, True, True, False]
            expect(original)
            styles = [gui.GetWindowLong(h, C.GWL_EXSTYLE) for h in windows]
            for rapid in (False, True):
                ctrl._session, ctrl.is_open = object(), True
                raise_pair()
                expect([True] * 4)
                if rapid:
                    signal('pause')
                    for _ in range(3):
                        for tab in tabs:
                            ctrl._lower(tab['key'])
                        raise_pair()
                ctrl.close()
                if rapid:
                    signal('resume')
                expect(original)
                for i, h in enumerate(windows):
                    if (gui.GetWindowLong(h, C.GWL_EXSTYLE) != styles[i]
                            or not gui.IsWindowVisible(h) or gui.IsIconic(h)
                            or gui.GetWindow(h, C.GW_OWNER) != (0 if i < 2 else windows[0])):
                        raise AssertionError(f'Changed taskbar or popup state at index {i}')
            return

        expect([False, True])
        # Lower before the asynchronous raise has even taken effect.
        signal('pause')
        raise_pair()
        for tab in tabs:
            ctrl._lower(tab['key'])
        signal('resume')
        expect([False, True])

        # Re-raise while the asynchronous lower is still in the queue.
        raise_pair()
        expect([True, True])
        signal('pause')
        for _ in range(3):
            for tab in tabs:
                ctrl._lower(tab['key'])
            raise_pair()
        ctrl.close()
        signal('resume')
        expect([False, True])

        # Stay unresponsive past the retry budget, then reopen before the
        # host drains its queue. Abandoning retries must not lose ownership.
        ctrl._session, ctrl.is_open = object(), True
        raise_pair()
        expect([True, True])
        signal('stall')
        for tab in tabs:
            ctrl._lower(tab['key'])
        worker = ctrl._restorer
        if worker is not None:
            worker.join(2)
        if ctrl._restorer is not None or tabs[0]['key'] not in ctrl._unconfirmed:
            raise AssertionError('No bounded timeout while the window was stalled')
        raise_pair()
        ctrl.close()
        signal('resume')
        expect([False, True])
    finally:
        if child.is_alive():
            pipe.send('stop')
        child.join(2)
        if child.is_alive():
            child.terminate()
            child.join()
        pipe.close()


class NativeTopmostTest(unittest.TestCase):
    def test_rapid_reopen_restores_original_topmost(self):
        self.run_isolated('pair')

    def test_taskbar_window_preserves_owned_pinned_palette(self):
        self.run_isolated('owned')

    def run_isolated(self, case):
        name = PREFIX + uuid.uuid4().hex
        desktop = svc.CreateDesktop(name, 0, 0x1FF, None)
        try:
            with tempfile.TemporaryDirectory(prefix=PREFIX) as td:
                startup = wp.STARTUPINFO()
                startup.lpDesktop = name
                args = [sys.executable, '-I', '-B', str(SCRIPT), '--isolated', name, case]
                proc, thread, *_ = wp.CreateProcess(
                    sys.executable, subprocess.list2cmdline(args), None, None,
                    False, C.CREATE_NO_WINDOW, None, td, startup)
                thread.Close()
                try:
                    if win32event.WaitForSingleObject(proc, 40000) == C.WAIT_TIMEOUT:
                        wp.TerminateProcess(proc, 1)
                        self.fail('Isolated test timed out')
                    result = Path(td) / 'result.txt'
                    self.assertEqual(wp.GetExitCodeProcess(proc), 0,
                                     result.read_text('utf8') if result.exists() else 'Test failed')
                finally:
                    proc.Close()
        finally:
            desktop.CloseDesktop()


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--isolated':
        verify_desktop(sys.argv[2])
        try:
            exercise(sys.argv[2], sys.argv[3] == 'owned')
        except Exception:
            Path('result.txt').write_text(traceback.format_exc(), encoding='utf8')
            raise
    else:
        unittest.main()
