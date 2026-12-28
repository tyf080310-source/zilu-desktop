"""Verify popup suppression on an isolated, non-input Win32 desktop."""
import multiprocessing as mp
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

import win32api
import win32con as C
import win32event
import win32gui as gui
import win32process as wp
import win32service as svc

SCRIPT = Path(__file__).resolve()
sys.path.insert(0, str(SCRIPT.parent))
from test_native_bilibili import until
from test_native_topmost import PREFIX, verify_desktop


def client(name, channel):
    # The selected document and its unrelated popups deliberately share a PID.
    verify_desktop(name)
    wc = gui.WNDCLASS()
    wc.hInstance = win32api.GetModuleHandle(None)
    wc.lpszClassName = 'ZiluMockWindow'
    wc.lpfnWndProc = gui.DefWindowProc
    atom = gui.RegisterClass(wc)
    windows = []
    try:
        while True:
            gui.PumpWaitingMessages()
            if not channel.poll(.005):
                continue
            action = channel.recv()
            if action == 'stop':
                return
            flags = {'document': C.WS_EX_APPWINDOW, 'popup': C.WS_EX_TOPMOST,
                     'toast': C.WS_EX_TOPMOST | C.WS_EX_NOACTIVATE | C.WS_EX_TOOLWINDOW}
            h = gui.CreateWindowEx(flags[action], atom, action, C.WS_POPUP,
                                   60, 60, 420, 260, 0, 0, wc.hInstance, None)
            windows.append(h)
            gui.ShowWindow(h, C.SW_SHOWNOACTIVATE)
            channel.send(h)
    finally:
        for h in windows:
            if gui.IsWindow(h):
                gui.DestroyWindow(h)
        gui.UnregisterClass(atom, wc.hInstance)


def exercise(name):
    verify_desktop(name)
    # Import only the temporary copy. No user configuration, timer or app startup.
    root, src = Path.cwd(), SCRIPT.parents[1]
    (root / 'backend').mkdir()
    for folder in (src, src / 'backend'):
        for path in folder.glob('*.py'):
            shutil.copyfile(path, root / path.relative_to(src))
    sys.path.insert(0, str(root))
    import curtain_win as win

    ctrl = win.CurtainController(SimpleNamespace(ai_active=False))
    ctrl._session, ctrl.is_open = object(), True
    ctrl.rects = [(0, 0, 800, 600)]
    ctrl._allowed = lambda *_: True
    ctrl._get_hwnd = lambda w: w
    pipe, remote = mp.Pipe()
    child = mp.Process(target=client, args=(name, remote))
    child.start()
    remote.close()
    surfaces = []

    def surface(y, height):
        h = gui.CreateWindowEx(C.WS_EX_NOACTIVATE | C.WS_EX_TOPMOST, 'STATIC', name,
                               C.WS_POPUP, 0, y, 800, height, 0, 0, 0, None)
        surfaces.append(h)
        gui.ShowWindow(h, C.SW_SHOWNOACTIVATE)
        return h

    def create(action):
        pipe.send(action)
        if not pipe.poll(6):
            raise AssertionError('Test client failed to create ' + action)
        h = pipe.recv()
        if wp.GetWindowThreadProcessId(h)[1] != child.pid:
            raise AssertionError('Unexpected test window owner')
        return h

    def topmost(h):
        return bool(gui.GetWindowLong(h, C.GWL_EXSTYLE) & C.WS_EX_TOPMOST)

    def order():
        gui.PumpWaitingMessages()
        result = []
        gui.EnumWindows(lambda h, _: result.append(h), None)
        return result

    try:
        cover = ctrl.primary = surface(0, 600)
        bar = ctrl.bar = surface(552, 48)
        main = create('document')
        with patch.object(win, 'jump_window', return_value=True):
            result = ctrl.launch(dict(kind='窗口', title='Document', value=[main, child.pid]))
        if not result['ok'] or ctrl.searching:
            raise AssertionError(result)
        popups = []

        def repaired():
            gui.PumpWaitingMessages()
            with ctrl._lock:
                ctrl._stack()
            z = order()
            return (z.index(bar) < z.index(main) < z.index(cover)
                    and all(z.index(cover) < z.index(h) for h in popups))

        def unchanged():
            for h in popups:
                if not gui.IsWindowVisible(h) or gui.IsIconic(h) or not topmost(h):
                    raise AssertionError('Popup was hidden, minimized or lost its topmost style')

        until(repaired, 'Search result not shown between shelf and cover')
        for action in ('popup', 'toast'):
            h = create(action)
            popups.append(h)
            z = order()
            if z.index(h) >= z.index(cover) or not topmost(h):
                raise AssertionError('Test popup did not initially appear above cover')
            until(repaired, action + ' appeared over the selected window')
            unchanged()
            if set(ctrl.raised) != {(main, child.pid)}:
                raise AssertionError('Unselected popup became a shelf window')

        # A new client window must also be covered without a manual _stack call.
        # Keep all geometry local to the two small mock surfaces.
        ctrl._fit = lambda: None
        worker = threading.Thread(target=ctrl._watch, args=(ctrl._session,), daemon=True)
        worker.start()
        extra = create('toast')
        popups.append(extra)
        until(lambda: order().index(cover) < order().index(extra),
              'Background watcher missed the notification')
        unchanged()
        with patch.object(gui, 'SetForegroundWindow'):
            ctrl.show_search()
        further = create('popup')
        popups.append(further)
        until(lambda: order().index(cover) < order().index(further),
              'Unrelated window appeared on the search page')
        # Closing must return the document to normal without modifying the popups.
        ctrl.close()
        worker.join(2)
        if worker.is_alive():
            raise AssertionError('Watcher still active after closing')
        until(lambda: not topmost(main), 'Selected document remained topmost')
        unchanged()
    finally:
        ctrl.close()
        for h in reversed(surfaces):
            gui.DestroyWindow(h)
        if child.is_alive():
            pipe.send('stop')
        child.join(2)
        if child.is_alive():
            child.terminate()
            child.join()
        pipe.close()


class PopupWindowTest(unittest.TestCase):
    def test_topmost_and_noactivate_popups_stay_covered(self):
        name = PREFIX + uuid.uuid4().hex
        desktop = svc.CreateDesktop(name, 0, 0x1FF, None)
        try:
            with tempfile.TemporaryDirectory(prefix=PREFIX) as td:
                startup = wp.STARTUPINFO()
                startup.lpDesktop = name
                args = [sys.executable, '-I', '-B', str(SCRIPT), '--isolated', name]
                proc, thread, *_ = wp.CreateProcess(
                    sys.executable, subprocess.list2cmdline(args), None, None,
                    False, C.CREATE_NO_WINDOW, None, td, startup)
                thread.Close()
                try:
                    if win32event.WaitForSingleObject(proc, 30000) == C.WAIT_TIMEOUT:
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
    if len(sys.argv) == 3 and sys.argv[1] == '--isolated':
        verify_desktop(sys.argv[2])
        try:
            exercise(sys.argv[2])
        except Exception:
            Path('result.txt').write_text(traceback.format_exc(), encoding='utf8')
            raise
    else:
        unittest.main()
