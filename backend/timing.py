"""Rule evaluation engine (ported cleanly from timing.py)."""
from __future__ import annotations

from datetime import datetime

from .focus_core import BROWSERS, active, match
from .plans_core import matches


def target(items, app: str, host: str):
    return (
        app in items,
        bool(host and any(match(host, x) for x in items if not x.endswith('.exe'))),
    )


def decision(kind: str, items, app: str, host: str) -> str:
    program, site = target(items, app, host)
    if kind == '白名单':
        if app in BROWSERS:
            if any(not x.endswith('.exe') for x in items):
                return 'web' if host and not site else ''
            return '' if program else 'app'
        return '' if program else 'app'
    return 'app' if program else 'web' if site else ''


def reasons(cfg: dict, now: datetime, day: dict, streak: float, rest: float) -> list[str]:
    out = [v['name'] for v in cfg['schedules'] if matches(v, now)]
    if cfg.get('daily') and day['active'] >= cfg['daily'] * 60:
        out.append('全天累计已达上限')
    if cfg.get('stretch') and rest:
        out.append('连续使用后休息')
    return out


def usage(cfg: dict, dt: datetime) -> dict:
    key = str(dt.date())
    history = cfg.setdefault('history', {})
    while len(history) > 29 and key not in history:
        history.pop(min(history))
    return history.setdefault(key, dict(active=0, focus=0, rounds=0, used={}, groups={}, top={}))


def measure(day: dict, delta: float, app: str, host: str, tracked: bool, focus: float) -> None:
    if focus:
        day['focus'] += delta
    if tracked:
        day['active'] += delta
        if app:
            name = host or app
            day['top'][name] = day['top'].get(name, 0) + delta


def fatigue(seconds: float, idle: float, rest: float, now: float, threshold: int, pause: int, dt: float):
    if not threshold:
        return 0, 0
    if rest:
        if now < rest:
            return 0, rest
        return 0, 0
    if idle >= pause * 60:
        return 0, 0
    seconds += dt
    if seconds >= threshold * 60:
        return 0, now + pause * 60
    return seconds, 0
