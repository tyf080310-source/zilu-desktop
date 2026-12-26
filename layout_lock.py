"""Temporary window placement constraints for one focus desktop session.

No global input filters or style changes. Only repair HWNDs explicitly supplied
by the shelf. Caller owns synchronization and the foreground/access policy.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes as wt
from dataclasses import dataclass
import time

import win32con as C
import win32gui as gui
import win32process as wp

user32 = ctypes.windll.user32
_POSITION = (C.SWP_NOACTIVATE | C.SWP_NOZORDER | C.SWP_NOOWNERZORDER |
             C.SWP_ASYNCWINDOWPOS)


class _GuiInfo(ctypes.Structure):
    _fields_ = [('cbSize', wt.DWORD), ('flags', wt.DWORD),
                ('hwndActive', wt.HWND), ('hwndFocus', wt.HWND),
                ('hwndCapture', wt.HWND), ('hwndMenuOwner', wt.HWND),
                ('hwndMoveSize', wt.HWND), ('hwndCaret', wt.HWND),
                ('rcCaret', wt.RECT)]


def _cancel_drag(hwnd, tid):
    # Cancel only a Windows move/size loop on this exact top-level window.
    # Never interfere with selection, scrolling or drag-and-drop in its client.
    state = _GuiInfo()
    state.cbSize = ctypes.sizeof(state)
    if (user32.GetGUIThreadInfo(tid, ctypes.byref(state)) and
            state.flags & 0x02 and state.hwndMoveSize == hwnd):
        gui.PostMessage(hwnd, C.WM_CANCELMODE, 0, 0)


@dataclass
class _Placement:
    thread: int
    window_class: str
    rect: tuple[int, int, int, int]
    maximized: bool
    retries: int = 0
    next_try: float = 0


class WindowLayoutLock:
    def __init__(self):
        self._items = {}

    @property
    def keys(self):
        return tuple(self._items)

    def __contains__(self, key):
        return key in self._items

    def clear(self):
        self._items.clear()

    def discard(self, key):
        self._items.pop(key, None)

    def capture(self, keys):
        records = {}
        for h, pid in keys:
            if not gui.IsWindow(h) or not gui.IsWindowVisible(h) or gui.IsIconic(h):
                continue
            thread, actual_pid = wp.GetWindowThreadProcessId(h)
            if actual_pid != pid:
                continue
            rect = tuple(gui.GetWindowRect(h))
            if rect[2] <= rect[0] or rect[3] <= rect[1]:
                continue
            records[(h, pid)] = _Placement(thread, gui.GetClassName(h), rect,
                                         gui.GetWindowPlacement(h)[1] == C.SW_SHOWMAXIMIZED)
        self._items = records
        return self.keys

    def repair(self, active=None):
        """Restore position or minimized/maximized state without activating the app.

        Drop stale handles or applications that repeatedly reject positioning.
        Nothing remains installed on a window after unlocking or exiting.
        """
        now = time.monotonic()
        dropped = []
        for key, placement in list(self._items.items()):
            h, pid = key
            try:
                if (not gui.IsWindow(h) or
                        tuple(wp.GetWindowThreadProcessId(h)) != (placement.thread, pid) or
                        gui.GetClassName(h) != placement.window_class or
                        not gui.IsWindowVisible(h)):
                    raise ValueError('窗口已关闭')
                if active is not None and key not in active:
                    continue
                _cancel_drag(h, placement.thread)
                iconic = gui.IsIconic(h)
                maximized = gui.GetWindowPlacement(h)[1] == C.SW_SHOWMAXIMIZED
                if not iconic and maximized == placement.maximized and (
                        maximized or tuple(gui.GetWindowRect(h)) == placement.rect):
                    placement.retries = 0
                    placement.next_try = 0
                    continue
                if now < placement.next_try:
                    continue
                if placement.retries >= 24:
                    raise ValueError('窗口无法复位')
                placement.retries += 1
                placement.next_try = now + .08
                if iconic or maximized != placement.maximized:
                    # Use the saved state, then correct any Snap offsets on the next tick.
                    cmd = C.SW_SHOWMAXIMIZED if placement.maximized else C.SW_SHOWNOACTIVATE
                    user32.ShowWindowAsync(wt.HWND(h), cmd)
                else:
                    left, top, right, bottom = placement.rect
                    gui.SetWindowPos(h, 0, left, top, right-left, bottom-top, _POSITION)
            except (OSError, gui.error, ValueError):
                dropped.append(key)
                self.discard(key)
        return dropped


def _intersect(a, b):
    l, t, r, bottom = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    if r > l and bottom > t:
        return l, t, r, bottom


def _subtract(rect, front):
    overlap = _intersect(rect, front)
    if not overlap:
        yield rect
        return
    left, top, right, bottom = rect
    x, y, r, b = overlap
    for piece in ((left, top, right, y), (left, b, right, bottom),
                  (left, y, x, b), (r, y, right, b)):
        if piece[2] > piece[0] and piece[3] > piece[1]:
            yield piece


def exposed_windows(order, screens):
    """Select only shelf windows visible on monitors, in front-to-back order."""
    result, covers = [], []
    for key, rect in order:
        pieces = [p for s in screens if (p := _intersect(rect, s))]
        for cover in covers:
            pieces = [p for part in pieces for p in _subtract(part, cover)]
            if not pieces:
                break
        # Ignore thin borders of a background tab behind snapped windows.
        if any(r - x > 8 and b - y > 8 for x, y, r, b in pieces):
            result.append(key)
        covers.append(rect)
    return result
