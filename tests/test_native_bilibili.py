"""Check Bilibili's separate player in a private, non-input Win32 desktop."""
import multiprocessing as mp
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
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
from test_native_topmost import PREFIX, verify_desktop

APP = '哔哩哔哩.exe'


def client(name, channel):
    verify_desktop(name)
    wc = gui.WNDCLASS()
    wc.hInstance = win32api.GetModuleHandle(None)
    wc.lpszClassName = 'Chrome_WidgetWin_1'
    wc.lpfnWndProc = gui.DefWindowProc
    atom = gui.RegisterClass(wc)
    windows = []

    def create(title):
        h = gui.CreateWindowEx(C.WS_EX_APPWINDOW, atom, title, C.WS_OVERLAPPEDWINDOW,
                               0, 0, 1080, 720, 0, 0, wc.hInstance, None)
        windows.append(h)
        gui.ShowWindow(h, C.SW_SHOWNOACTIVATE)
        channel.send(h)

    try:
        create('哔哩哔哩 - bilibili')
        while True:
            gui.PumpWaitingMessages()
            if channel.poll(.005):
                action = channel.recv()
                if action == 'stop':
                    break
                if action == 'play':
                    create('')
                if action == 'title':
                    gui.SetWindowText(windows[-1], '测试视频')
                    channel.send(True)
                if action == 'close':
                    gui.DestroyWindow(windows.pop())
                    channel.send(True)
    finally:
        for h in windows:
            gui.DestroyWindow(h)


def until(condition, message):
    deadline = time.monotonic() + 3
    while not condition():
        if time.monotonic() >= deadline:
            raise AssertionError(message)
        time.sleep(.025)


def above(a, b):
    order = []
    gui.EnumWindows(lambda h, _: order.append(h), None)
    return order.index(a) < order.index(b)


def exercise(name):
    verify_desktop(name)
    root, src = Path.cwd(), SCRIPT.parents[1]
    (root / 'backend').mkdir()
    for folder in (src, src / 'backend'):
        for path in folder.glob('*.py'):
            shutil.copyfile(path, root / path.relative_to(src))
    sys.path.insert(0, str(root))
    from backend import focus_core
    import curtain_win as win

    ctrl = win.CurtainController(SimpleNamespace(ai_active=False))
    ctrl._session, ctrl.is_open, ctrl.searching = object(), True, False
    ctrl.rects = [(0, 0, 1200, 800)]
    ctrl._allowed = lambda app, host='': app == APP
    pipe, remote = mp.Pipe()
    child = mp.Process(target=client, args=(name, remote))
    child.start()
    remote.close()
    cover = gui.CreateWindowEx(C.WS_EX_NOACTIVATE | C.WS_EX_TOPMOST, 'STATIC', name,
                               C.WS_POPUP, 0, 0, 1200, 800, 0, 0, 0, None)
    gui.ShowWindow(cover, C.SW_SHOWNOACTIVATE)
    bar = gui.CreateWindowEx(C.WS_EX_NOACTIVATE | C.WS_EX_TOPMOST, 'STATIC', name,
                             C.WS_POPUP, 0, 752, 1200, 48, 0, 0, 0, None)
    gui.ShowWindow(bar, C.SW_SHOWNOACTIVATE)
    ctrl.primary, ctrl.bar = cover, bar
    ctrl._get_hwnd = lambda w: w

    def receive(action=None):
        if action:
            pipe.send(action)
        if not pipe.poll(5):
            raise AssertionError('Mock client failed to respond')
        return pipe.recv()

    def app_name(h):
        return APP if wp.GetWindowThreadProcessId(h)[1] == child.pid else ''

    def tick():
        gui.PumpWaitingMessages()
        with ctrl._lock:
            ctrl._tick()
            ctrl._stack()
        return True

    try:
        main = receive()
        path = str(root / APP).casefold()
        with patch.object(win, 'exe_name', app_name), patch.object(focus_core, 'exe_name', app_name), \
                patch.object(win, 'executable', lambda k: path if k[1] == child.pid else ''), \
                patch.object(gui, 'GetForegroundWindow', return_value=main) as foreground, \
                patch.object(win, 'jump_window', return_value=True):
            key = (main, child.pid)
            tab = ctrl._new(dict(kind='窗口', title='哔哩哔哩', value=list(key), app=APP))
            tab.update(key=key, app=APP, path=path)
            if not ctrl._raise(tab, focus=False):
                raise AssertionError('Unable to raise main')
            until(lambda: tick() and above(bar, main) and above(main, cover),
                  'Main window stayed behind the cover')

            def play():
                player = receive('play')
                if not app_name(player) or gui.GetWindow(player, C.GW_OWNER) or above(player, cover):
                    raise AssertionError('Expected a separate, initially covered player')
                foreground.return_value = player
                tick()  # Chromium may show the window before setting its caption.
                receive('title')
                until(lambda: tick() and above(bar, player) and above(player, main) and above(player, cover),
                      'Player stayed behind the cover or main window')
                if len(ctrl.shelf()['tabs']) != 2 or set(ctrl.raised) != {key, (player, child.pid)}:
                    raise AssertionError('Expected distinct main and player shelf tabs')
                return player

            play()
            receive('close')
            foreground.return_value = main
            tick()
            if len(ctrl.shelf()['tabs']) != 1 or set(ctrl.raised) != {key}:
                raise AssertionError('Closing the player must leave only the main tab')
            player = play()
            ctrl.close()
            until(lambda: above(cover, main) and above(cover, player),
                  'Temporary topmost state survived exit')
    finally:
        ctrl.close()
        gui.DestroyWindow(bar)
        gui.DestroyWindow(cover)
        if child.is_alive():
            pipe.send('stop')
        child.join(2)
        if child.is_alive():
            child.terminate()
            child.join()
        pipe.close()


class BilibiliWindowTest(unittest.TestCase):
    def test_new_player_appears_above_cover(self):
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
                    if win32event.WaitForSingleObject(proc, 25000) == C.WAIT_TIMEOUT:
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
        try:
            exercise(sys.argv[2])
        except Exception:
            Path('result.txt').write_text(traceback.format_exc(), encoding='utf8')
            raise
    else:
        unittest.main()
