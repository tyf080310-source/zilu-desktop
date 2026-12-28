"""Window visibility policy for the focus desktop. Never modify an unrelated window."""
from __future__ import annotations

import ctypes
from ctypes import wintypes as w
import time

import win32con as C
import win32gui as gui

from .focus_core import exe_name, identify


_SYSTEM_UI = frozenset((
    'consent.exe', 'logonui.exe', 'winlogon.exe', 'credentialuibroker.exe',
    'taskmgr.exe', 'securityhealthsystray.exe', 'sechealthui.exe', 'textinputhost.exe',
    'osk.exe', 'tabtip.exe', 'magnify.exe', 'narrator.exe',
))
_MENUS = ('#32768', 'ComboLBox', 'tooltips_class32', 'SysShadow')
_TRAYS = ('Shell_TrayWnd', 'Shell_SecondaryTrayWnd')


def _companion(h, key, allowed, cls, foreground):
    # An owner chain is scoped to one displayed window, not to the whole app.
    # This preserves modal file dialogs and menus without letting a second
    # independent window through merely because it has the same executable.
    owner = gui.GetWindow(h, C.GW_OWNER)
    if owner:
        root = gui.GetAncestor(h, 3)  # GA_ROOTOWNER
        if (root, key[1]) in allowed and identify(root) == (root, key[1]):
            return (cls in _MENUS or cls == '#32770' or not gui.IsWindowEnabled(owner)
                    or not gui.IsWindowEnabled(root) or h == foreground)
    # Some native popup menus have no owner. Restrict them to the active client.
    if cls in _MENUS and (foreground, key[1]) in allowed:
        return identify(foreground) == (foreground, key[1])
    return False


def obstruction(order, surfaces, allowed, rects, quick_open=False):
    """Find the first unrelated window above the cover for its monitor."""
    covers = [(order[h], rect) for h, rect in zip(surfaces[:-1], rects) if h in order]
    if not covers:
        return None
    last = max(index for index, _ in covers)
    foreground = gui.GetForegroundWindow()
    for h, index in order.items():
        if index >= last:
            break
        if h in surfaces:
            continue
        try:
            if gui.IsIconic(h):
                continue
            cls = gui.GetClassName(h)
            if cls in _TRAYS:
                return index
            key = identify(h)
            if key in allowed:
                continue
            if key is None:
                # identify() filters out our own PID. Keep verification dialogs
                # and WebView menus operable, not arbitrary sibling windows.
                if not gui.IsWindow(h) or cls in _MENUS or gui.GetWindow(h, C.GW_OWNER):
                    continue
                return index
            x, y, r, b = gui.GetWindowRect(h)
            if r <= x or b <= y or not any(
                index < depth and x < right and r > left and y < bottom and b > top
                for depth, (left, top, right, bottom) in covers
            ):
                continue
            cloaked = w.DWORD()
            ctypes.windll.dwmapi.DwmGetWindowAttribute(
                w.HWND(h), 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
            if cloaked.value:  # DWM can keep invisible shell windows in the z-order.
                continue
            if _companion(h, key, allowed, cls, foreground):
                continue
            app = exe_name(h)
            if app in _SYSTEM_UI or cls in ('IME', 'MSCTFIME UI', 'CiceroUIWndFrame'):
                continue
            if app in ('shellexperiencehost.exe', 'shellhost.exe') and (quick_open or h == foreground):
                continue
            return index
        except (OSError, gui.error):
            continue  # A transient popup can disappear between two queries.
    return None


# Listen only for the shell's window-show and foreground notifications. This
# callback runs on the existing watcher thread and never handles user input.
_event_proc = ctypes.WINFUNCTYPE(None, w.HANDLE, w.DWORD, w.HWND, w.LONG, w.LONG, w.DWORD, w.DWORD)


class PopupSignals:
    def __init__(self):
        self._hooks = []
        self._dirty = False
        self._callback = _event_proc(self._notice)

    def _notice(self, hook, event, hwnd, obj, child, thread, stamp):
        if hwnd and obj == 0 and child == 0:
            self._dirty = True

    def __enter__(self):
        try:
            install = ctypes.windll.user32.SetWinEventHook
            install.restype = w.HANDLE
            install.argtypes = (w.DWORD, w.DWORD, w.HMODULE, _event_proc, w.DWORD, w.DWORD, w.DWORD)
            for event in (3, 0x8002):  # EVENT_SYSTEM_FOREGROUND, EVENT_OBJECT_SHOW
                hook = install(event, event, None, self._callback, 0, 0, 2)  # out of context, skip own process
                if hook:
                    self._hooks.append(hook)
        except (OSError, AttributeError):
            pass  # Periodic rechecking also works without event notifications.
        return self

    def wait(self, seconds):
        if not self._hooks:
            time.sleep(min(seconds, .08))
            return True
        # Coalesce a burst of events before asking the controller for one repair.
        ctypes.windll.user32.MsgWaitForMultipleObjectsEx(
            0, None, max(1, round(seconds * 1000)), 0x04ff, 4)
        gui.PumpWaitingMessages()
        dirty, self._dirty = self._dirty, False
        return dirty

    def __exit__(self, *_):
        for hook in self._hooks:
            ctypes.windll.user32.UnhookWinEvent(w.HANDLE(hook))
        self._hooks.clear()
        self._callback = None
