"""Pure schedule matching, overlap detection, and formatting helpers."""
from __future__ import annotations

import ctypes
import math
from ctypes import wintypes
from datetime import datetime

import win32api
import win32gui as g

from .focus_core import SAFE, identify, proc

MODES = ['左主右辅', '右主左辅', '上主下辅', '下主上辅', '横向平铺', '纵向平铺', '自动网格', '记住的位置']


def matches(rule: dict, dt: datetime) -> bool:
    if not rule.get('enabled'):
        return False
    a, b = rule['start'], rule['end']
    now = dt.strftime('%H:%M')
    day = dt.weekday()
    if a < b:
        return day in rule['days'] and a <= now < b
    if a > b:
        return (day in rule['days'] and now >= a) or ((day - 1) % 7 in rule['days'] and now < b)
    return False


def span(v: dict) -> str:
    return v['start'] + ' – ' + ('次日 ' if v['end'] < v['start'] else '') + v['end']


def days_label(v: dict) -> str:
    d = sorted(v.get('days', []))
    if not d:
        return '待补重复日'
    if len(d) == 7:
        return '每天'
    if d == list(range(5)):
        return '周一至周五'
    if d == [5, 6]:
        return '周末'
    return '周' + ''.join('一二三四五六日'[i] for i in d)


def overlaps(a: dict, b: dict) -> bool:
    def mins(t: str) -> int:
        return int(t[:2]) * 60 + int(t[3:])

    def intervals(v: dict):
        x, y = mins(v['start']), mins(v['end'])
        for d in v.get('days', []):
            yield d * 1440 + x, d * 1440 + y + (1440 if y < x else 0)

    return any(x < q + k and p + k < y for x, y in intervals(a) for p, q in intervals(b) for k in (-10080, 0, 10080))


def enforce(allowed):
    h = g.GetForegroundWindow()
    if not h or g.GetWindow(h, 4) or g.GetClassName(h) in ('#32770', '#32768', 'Shell_TrayWnd', 'WorkerW', 'Progman'):
        return
    name = proc(h)
    extra = {
        'lockapp.exe', 'taskhostw.exe', 'securityhealthhost.exe', 'applicationframehost.exe',
        'searchhost.exe', 'sihost.exe', 'magnify.exe', 'osk.exe', 'narrator.exe',
    }
    if not name or name in SAFE or name in allowed or name in extra:
        return
    if (g.GetWindowLong(h, -20) & 0x80) or not g.GetWindowTextLength(h):
        return
    if g.GetForegroundWindow() == h:
        ctypes.windll.user32.ShowWindowAsync(h, 6)


def tiles(area, n: int, mode: int, percent: int):
    if not n:
        return []
    if n == 1:
        return [area]
    l, t, r, b = area

    def row(x, y, X, Y, count):
        return [(x + (X - x) * i // count, y, x + (X - x) * (i + 1) // count, Y) for i in range(count)]

    def col(x, y, X, Y, count):
        return [(x, y + (Y - y) * i // count, X, y + (Y - y) * (i + 1) // count) for i in range(count)]

    if mode == 4:
        return row(l, t, r, b, n)
    if mode == 5:
        return col(l, t, r, b, n)
    if mode == 6:
        cols = math.ceil(math.sqrt(n))
        rows = math.ceil(n / cols)
        return [v for i, rect in enumerate(col(l, t, r, b, rows)) for v in row(*rect, min(cols, n - i * cols))]
    p = percent if mode in (0, 2) else 100 - percent
    x = l + round((r - l) * p / 100)
    y = t + round((b - t) * p / 100)
    if mode == 0:
        return [(l, t, x, b)] + col(x, t, r, b, n - 1)
    if mode == 1:
        return [(x, t, r, b)] + col(l, t, x, b, n - 1)
    if mode == 2:
        return [(l, t, r, y)] + row(l, y, r, b, n - 1)
    return [(l, y, r, b)] + row(l, t, r, y, n - 1)


def ct_dwm(h: int, rect) -> int:
    return ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 9, ctypes.byref(rect), ctypes.sizeof(rect))


def window_bounds(h: int):
    rect = wintypes.RECT()
    if ct_dwm(h, rect) == 0:
        return rect.left, rect.top, rect.right, rect.bottom
    return g.GetWindowRect(h)


def jump_window(target) -> bool:
    if not target or identify(target[0]) != target:
        return False
    h = target[0]
    if g.IsIconic(h):
        ctypes.windll.user32.ShowWindowAsync(h, 9)
    try:
        g.SetForegroundWindow(h)
    except Exception:
        return False
    return True
