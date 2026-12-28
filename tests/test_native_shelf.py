"""Exercise the WebView2 shelf on a private Win32 desktop. No timer or real app."""
import ctypes
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from types import SimpleNamespace
import unittest
import uuid

import win32api
import win32con as C
import win32event
import win32gui as gui
import win32job as jobs
import win32process as wp
import win32service as svc

SCRIPT = Path(__file__).resolve()
PREFIX = 'ZiluShelfTest_'


def verify_desktop(name, hwnd=None):
    thread = win32api.GetCurrentThreadId()
    if hwnd is not None:
        thread, pid = wp.GetWindowThreadProcessId(hwnd)
        if pid != os.getpid():
            raise RuntimeError('Unexpected window owner')
    actual = svc.GetUserObjectInformation(svc.GetThreadDesktop(thread), C.UOI_NAME)
    if not re.fullmatch(PREFIX + '[0-9a-f]{32}', name) or actual != name:
        raise RuntimeError('Refusing to run outside the isolated test desktop')


def until(predicate, description, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(.04)
    raise AssertionError(description)


def answer_dialog(name, label, password=None, *, reject=False):
    def visible_dialog():
        h = gui.FindWindow(None, '结束专注')
        return h if h and gui.IsWindowVisible(h) else None

    dialog = until(visible_dialog, 'Missing confirmation')
    verify_desktop(name, dialog)
    controls = []

    def collect(hwnd, _):
        verify_desktop(name, hwnd)
        if gui.IsWindowVisible(hwnd):
            controls.append(hwnd)

    gui.EnumChildWindows(dialog, collect, None)
    fields = [h for h in controls if '.EDIT.' in gui.GetClassName(h).upper()]
    buttons = {gui.GetWindowText(h): h for h in controls if h not in fields}
    if len(fields) != int(password is not None):
        raise AssertionError('Unexpected number of password inputs')
    if password is not None:
        field, = fields
        if not gui.GetWindowLong(field, C.GWL_STYLE) & C.ES_PASSWORD:
            raise AssertionError('Input is not masked')
        gui.SendMessage(field, C.WM_SETTEXT, 0, password)
    gui.PostMessage(buttons[label], C.BM_CLICK, 0, 0)
    if reject:
        failure = buttons['请输入密码']
        until(lambda: gui.GetWindowText(failure) == '密码不正确，请重新输入',
              'Wrong password was not rejected')
        if not gui.IsWindowVisible(dialog) or gui.GetWindowTextLength(field):
            raise AssertionError('Incorrect password did not leave a cleared dialog')
        gui.PostMessage(buttons['取消'], C.BM_CLICK, 0, 0)
    until(lambda: not gui.IsWindow(dialog), 'Dialog did not close')


def exercise(name, root):
    verify_desktop(name)
    ctypes.windll.user32.SetProcessDPIAware()
    # focus_core creates a data directory on import. Import only temporary copies.
    for path in ('curtain_win.py', 'layout_lock.py', 'exit_dialog.py'):
        shutil.copyfile(SCRIPT.parents[1] / path, root / path)
    for folder in ('backend', 'ui'):
        shutil.copytree(SCRIPT.parents[1] / folder, root / folder,
                        ignore=shutil.ignore_patterns('__pycache__'))
    sys.path.insert(0, str(root))
    cache = str(root / 'webview')
    os.environ['WEBVIEW2_USER_DATA_FOLDER'] = cache
    os.environ['WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS'] = '--disable-background-networking'
    import webview
    import exit_dialog
    from curtain_win import CurtainController

    api = SimpleNamespace(cfg={}, running=False, armed=False, ai_active=False)
    ctrl = CurtainController(api)
    api._curtain = ctrl
    ctrl.apps_cache = []  # Do not index installed programs.
    answers = []

    def request_close(token):
        verify_desktop(name)
        if token is not ctrl._session:
            return {'ok': False}
        accepted = exit_dialog.confirm_focus_end(ctrl.primary, api, '结束倒计时')
        answers.append(accepted)
        if accepted:
            ctrl.close(session=token)
        return {'ok': accepted, 'cancelled': not accepted}

    api._request_desktop_close = request_close
    host = webview.create_window(name, html='<p>Test host</p>', hidden=True)
    result = []

    def open_required():
        verify_desktop(name)
        opened = ctrl.open(manual=False)
        if not opened['ok'] or not ctrl.required:
            raise AssertionError(opened)
        handles = []
        for win in [ctrl.primary, ctrl.bar, *ctrl.secondaries]:
            if not win.events.loaded.wait(10):
                raise AssertionError('Surface failed to load')
            h = int(win.native.Handle.ToInt64())
            verify_desktop(name, h)
            handles.append(h)
        return handles

    def check_status_area(handles):
        from backend.system_status import StatusArea
        from unittest.mock import patch
        verify_desktop(name, handles[1])
        with ctrl._lock:
            ctrl._status.stop.set()
            ctrl._status = slot = StatusArea()

        # Require actual, unobscured WebView2 controls and a solid native surface.
        def centers():
            return ctrl.bar.evaluate_js("""(() => {
                const group = document.getElementById('system-status').getBoundingClientRect()
                if (group.right < innerWidth-20 || group.right > innerWidth ||
                    group.left < document.querySelector('.dock').getBoundingClientRect().right) return null
                const points = []
                for (const id of ['network','volume']) {
                    const el = document.getElementById(id), rect = el.getBoundingClientRect()
                    const x = rect.x + rect.width / 2, y = rect.y + rect.height / 2
                    if (rect.width < 22 || rect.height < 22 || !el.contains(document.elementFromPoint(x,y))
                        || !el.querySelector('path:last-child').getAttribute('d')) return null
                    points.push([x/innerWidth,y/innerHeight])
                }
                return points
            })()""")

        points = until(centers, 'Status buttons missing before first sample')
        x, y, r, b = gui.GetWindowRect(handles[1])
        for px, py in points:
            hit = gui.WindowFromPoint((x + int((r-x)*px), y + int((b-y)*py)))
            if gui.GetAncestor(hit, 2) != handles[1]:
                raise AssertionError('System buttons are behind a different window')
        slot.snapshot = dict(network='wifi', volume='muted', battery=68)
        until(lambda: ctrl.bar.evaluate_js(
            "document.getElementById('volume').title.includes('静音') && "
            "document.getElementById('network').title.includes('Wi-Fi')"),
            'Live status never reached the shelf')
        until(centers, 'A valid status hid the buttons')

        # Verify both JS -> Python requests without opening real system settings.
        calls = []
        def invoke(kind, current):
            calls.append((kind, current()))
            return True
        with patch('curtain_win.quick_settings', invoke):
            for control in ('network', 'volume'):
                ctrl.bar.evaluate_js(f"document.getElementById('{control}').click(); true")
                until(lambda: (control, True) in calls, 'Quick settings click did not reach Python')
        slot.snapshot = {}
        until(lambda: ctrl.bar.evaluate_js(
            "!document.getElementById('volume').title.includes('静音')"),
            'Stale status after shell disappeared')
        until(centers, 'Missing shell hid the buttons')

    def check_exit(handles, password=None):
        bar = ctrl.bar
        token = ctrl._session
        answers.clear()
        until(lambda: bar.evaluate_js("document.getElementById('exit').innerText") == '结束专注',
              'Required session not reflected on the shelf')
        click_exit = "setTimeout(() => document.getElementById('exit').click(), 0); true"
        bar.evaluate_js(click_exit)
        if password is None:
            answer_dialog(name, '取消')
        else:
            answer_dialog(name, '结束', 'wrong-' + uuid.uuid4().hex, reject=True)
        until(lambda: answers, 'Confirmation did not return')
        if answers != [False] or not ctrl.required or not ctrl.is_open or ctrl._session is not token:
            raise AssertionError('Cancel did not preserve the session')
        for h in handles:
            verify_desktop(name, h)
        until(lambda: bar.evaluate_js("!document.getElementById('exit').disabled"),
              'Exit button still disabled after cancellation')
        bar.evaluate_js(click_exit)
        answer_dialog(name, '结束', password)
        until(lambda: not any(gui.IsWindow(h) for h in handles), 'Surface left behind')
        if answers != [False, True] or ctrl.is_open or ctrl.required or ctrl._session is not None:
            raise AssertionError('Controller did not release the session')

    def run():
        try:
            verify_desktop(name)
            if not host.events.loaded.wait(25):
                raise AssertionError('WebView2 host failed to start')
            verify_desktop(name, int(host.native.Handle.ToInt64()))
            if not host.evaluate_js('Boolean(window.chrome && window.chrome.webview)'):
                raise AssertionError('WebView2 renderer unavailable')
            handles = open_required()
            for win, h, rect in zip((ctrl.primary, ctrl.bar), handles, (ctrl.rects[0], ctrl._bar_rect())):
                def visible():
                    return (gui.IsWindowVisible(h) and not gui.IsIconic(h)
                            and tuple(gui.GetWindowRect(h)) == rect)

                until(visible, 'Incorrect initial bounds: ' + win.title)
                win.events.minimized.clear()
                gui.ShowWindow(h, C.SW_MINIMIZE)
                if not win.events.minimized.wait(2):
                    raise AssertionError('Never minimized: ' + win.title)
                until(visible, 'Not restored: ' + win.title)
                # Same native close path as Alt+F4, without sending any key input.
                win.events.closing.clear()
                gui.SendMessage(h, C.WM_CLOSE, 0, 0)
                if not win.events.closing.is_set() or not visible():
                    raise AssertionError('Native close was not cancelled: ' + win.title)

            check_status_area(handles)
            check_exit(handles)

            # This password only exists in the test process. Never use the real verifier.
            password = uuid.uuid4().hex
            attempts = []
            def verify_password(value):
                attempts.append(value == password)
                return attempts[-1]
            api.cfg['pwd'] = True
            api._verify_pwd = verify_password
            check_exit(open_required(), password)
            if attempts != [False, True]:
                raise AssertionError('Expected one failed and one successful password check')
            del api.cfg['pwd']

            verify_desktop(name)
            if not ctrl.open()['ok'] or ctrl.required:
                raise AssertionError('Manual session should allow closing')
            manual = [ctrl.primary, ctrl.bar, *ctrl.secondaries]
            for win in manual:
                if not win.events.loaded.wait(10):
                    raise AssertionError('Manual surface failed to load')
                verify_desktop(name, int(win.native.Handle.ToInt64()))
            check_status_area([int(win.native.Handle.ToInt64()) for win in manual])
            gui.PostMessage(int(ctrl.bar.native.Handle.ToInt64()), C.WM_CLOSE, 0, 0)
            until(lambda: not ctrl.is_open and all(win.events.closed.is_set() for win in manual),
                  'Manual close did not dismiss all surfaces')
            result.append('ok')
        except Exception:
            result.append(traceback.format_exc())
        finally:
            (root / 'result.txt').write_text(result[0], encoding='utf8')
            ctrl.close()
            host.destroy()

    webview.start(run, gui='edgechromium', storage_path=cache)
    if result != ['ok']:
        raise AssertionError(result)


class NativeShelfTest(unittest.TestCase):
    def test_isolated_webview_shelf(self):
        name = PREFIX + uuid.uuid4().hex
        with tempfile.TemporaryDirectory(prefix=PREFIX) as td:
            desktop = svc.CreateDesktop(name, 0, 0x1FF, None)
            job = jobs.CreateJobObject(None, name + '_Job')
            try:
                # Bound the venv launcher, Python, and WebView2 subprocesses together.
                info = jobs.QueryInformationJobObject(job, jobs.JobObjectExtendedLimitInformation)
                info['BasicLimitInformation']['LimitFlags'] |= jobs.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                jobs.SetInformationJobObject(job, jobs.JobObjectExtendedLimitInformation, info)
                startup = wp.STARTUPINFO()
                startup.lpDesktop = name
                args = [sys.executable, '-I', '-B', str(SCRIPT), '--isolated', name]
                proc, thread, *_ = wp.CreateProcess(
                    sys.executable, subprocess.list2cmdline(args), None, None, False,
                    C.CREATE_NO_WINDOW | C.CREATE_SUSPENDED, None, td, startup)
                try:
                    try:
                        jobs.AssignProcessToJobObject(job, proc)
                        wp.ResumeThread(thread)
                    except Exception:
                        wp.TerminateProcess(proc, 1)
                        raise
                    status = win32event.WaitForSingleObject(proc, 75000)
                    report = Path(td) / 'result.txt'
                    detail = report.read_text('utf8') if report.exists() else 'No result'
                    self.assertNotEqual(status, C.WAIT_TIMEOUT, 'Timeout: ' + detail)
                    self.assertEqual(wp.GetExitCodeProcess(proc), 0, detail)
                    self.assertEqual(detail, 'ok')
                finally:
                    thread.Close()
                    proc.Close()
            finally:
                job.Close()
                # WebView2 can take a moment to release its cache after job close.
                time.sleep(.4)
                desktop.CloseDesktop()


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--isolated':
        verify_desktop(sys.argv[2])
        root = Path.cwd()
        try:
            exercise(sys.argv[2], root)
        except Exception:
            (root / 'result.txt').write_text(traceback.format_exc(), encoding='utf8')
            raise
    else:
        unittest.main()
