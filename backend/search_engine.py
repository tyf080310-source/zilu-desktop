"""Display enumeration, Start Menu indexing, URL validation, and ranked Spotlight search."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import win32api
import win32gui as g

from . import timing
from .focus_core import BROWSERS, SITE_MAP, domain, exe_name, scan_windows
from .plans_core import matches

ALIASES = {
    'msedge.exe': 'Edge 微软浏览器',
    'chrome.exe': 'Chrome 谷歌浏览器',
    'blender.exe': 'Blender 建模',
    'notepad.exe': '记事本',
    'calc.exe': '计算器',
    'weixin.exe': '微信',
    'wechat.exe': '微信',
    '哔哩哔哩.exe': '哔哩哔哩',
    'bilibili.exe': '哔哩哔哩',
    'explorer.exe': '文件资源管理器',
    'code.exe': 'VS Code',
    'chatgpt.exe': 'ChatGPT',
    'qq.exe': 'QQ',
}


def displays() -> list[tuple[int, int, int, int]]:
    infos = [win32api.GetMonitorInfo(m) for m, _, _ in win32api.EnumDisplayMonitors()]
    return [tuple(i['Monitor']) for i in sorted(infos, key=lambda i: not (i['Flags'] & 1))]


def catalog() -> list[tuple[str, str]]:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    items: list[tuple[str, str]] = []
    seen: set[str] = set()
    try:
        shell = win32com.client.Dispatch('WScript.Shell')
        for root in ('APPDATA', 'ProgramData'):
            base = os.environ.get(root)
            if not base:
                continue
            folder = Path(base) / 'Microsoft/Windows/Start Menu/Programs'
            if not folder.exists():
                continue
            for path in folder.rglob('*.lnk'):
                try:
                    sc = shell.CreateShortcut(str(path))
                    target = Path(os.path.expandvars(sc.TargetPath))
                    if (
                        sc.Arguments
                        or target.suffix.lower() != '.exe'
                        or not target.is_absolute()
                        or str(target).startswith('\\\\')
                    ):
                        continue
                    low = (target.name + path.stem).lower()
                    if any(t in low for t in ('unins', '卸载', 'setup', '安装', 'shutdown', 'logoff', 'lockscreen', 'restart')):
                        continue
                    if target.is_file():
                        key = str(target).lower()
                        if key not in seen:
                            seen.add(key)
                            items.append((path.stem, str(target)))
                except Exception:
                    continue
        for name, file in (('记事本', 'notepad.exe'), ('计算器', 'calc.exe')):
            path = Path(os.environ['WINDIR']) / 'System32' / file
            if path.exists():
                items.append((name, str(path)))
    finally:
        sc = shell = None
        pythoncom.CoUninitialize()
    return items


def website(raw: str) -> tuple[str, str]:
    if any(c.isspace() or c in '\\<>"' or ord(c) < 32 for c in raw):
        raise ValueError()
    url = urlsplit(raw if '://' in raw else 'https://' + raw)
    if url.scheme not in ('https', 'http') or url.username is not None or url.password is not None:
        raise ValueError()
    host = domain(url.geturl())
    net = host + (':' + str(url.port) if url.port else '')
    return host, url._replace(netloc=net).geturl()


def find_browser() -> str | None:
    files = (
        'Microsoft/Edge/Application/msedge.exe',
        'Google/Chrome/Application/chrome.exe',
        'BraveSoftware/Brave-Browser/Application/brave.exe',
    )
    roots = ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA')
    for file in files:
        for root in roots:
            val = os.environ.get(root)
            if not val:
                continue
            path = Path(val) / file
            if path.is_absolute() and path.is_file():
                return str(path)
    return None


def _norm(s: str) -> str:
    return ''.join(s.casefold().split())


def search_items(raw: str, apps: list[tuple[str, str]], cfg: dict, opened=None) -> list[dict]:
    key = _norm(raw)
    if not key:
        return []
    sites = dict(SITE_MAP)
    configured = list(cfg.get('allowed_apps', [])) + list(cfg.get('deny', []))
    for v in cfg.get('profiles', {}).values():
        configured.extend(v.get('items', []))
    for val in configured:
        if not val.endswith('.exe'):
            sites.setdefault(val, '已配置网站')

    rows: list[tuple[int, dict]] = []

    def add(score_fields: tuple[str, ...], item: dict):
        normed = [_norm(f) for f in score_fields if f]
        if item.get('app','').lower() in ('wechat.exe','weixin.exe'):
            normed.extend(['微信','wechat','weixin','wx'])
        if item.get('app','').lower() in ('哔哩哔哩.exe','bilibili.exe'):
            normed.extend(['b站','哔哩哔哩','bilibili'])
        if any(key in t for t in normed):
            score = min(0 if t == key else 1 if t.startswith(key) else 2 for t in normed)
            rows.append((score, item))

    try:
        host, url = website(raw.strip())
        rows.append((-1, {'title': host, 'subtitle': url, 'kind': '网站', 'value': url, 'host': host}))
    except (ValueError, UnicodeError):
        pass

    for host, name in sites.items():
        add(
            (name, host),
            {'title': name, 'subtitle': host, 'kind': '网站', 'value': 'https://' + host, 'host': host},
        )

    opened_list = scan_windows() if opened is None else opened
    for ident, app in opened_list:
        title = ALIASES.get(app, app.removesuffix('.exe'))
        try:
            caption = g.GetWindowText(ident[0]).strip()
        except Exception:
            continue
        add(
            (title, caption, app),
            {
                'title': title,
                'subtitle': caption[:56] or app,
                'kind': '窗口',
                'value': [ident[0], ident[1]],
                'app': app,
            },
        )

    for name, path in apps:
        add(
            (name, Path(path).name),
            {'title': name, 'subtitle': Path(path).name, 'kind': '应用', 'value': path, 'app': Path(path).name.lower()},
        )

    output: list[dict] = []
    seen: set[str] = set()
    for _, item in sorted(rows, key=lambda x: x[0]):
        token = f"{item['kind']}:{str(item['value']).lower().rstrip('/')}"
        if token in seen:
            continue
        seen.add(token)
        output.append(item)
    return output[:8]


def is_allowed(cfg: dict, running: bool, manual_policy: str, armed: bool, streak: float, rest: float, app: str, host: str, resolve) -> bool:
    now = datetime.now()
    names: list[str] = []
    if running:
        names.append(manual_policy)
    day = timing.usage(cfg, now)
    if armed:
        for rule in cfg.get('schedules', []):
            if matches(rule, now):
                mode = rule.get('method', '跟随计划')
                names.append(cfg.get('plan_mode', '屏蔽名单') if mode == '跟随计划' else mode)
    for name in names:
        kind, items = resolve(name)
        if not kind:
            continue
        if kind == '白名单' and app in BROWSERS and not host and any(not x.endswith('.exe') for x in items):
            return False
        if timing.decision(kind, items, app, host):
            return False
    return True
