"""UI-free core Windows utilities and config storage for 自律 Modern."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import winreg
from pathlib import Path
from urllib.parse import urlsplit

import psutil
import win32gui as g
import win32process as wp

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = (Path(os.environ['LOCALAPPDATA']) / 'ZiluDesktop' / 'data'
            if getattr(sys, 'frozen', False) else ROOT / 'data')
DATA_DIR.mkdir(parents=True, exist_ok=True)

CFG = DATA_DIR / 'focus.json'
JOURNAL = DATA_DIR / 'restore-notifications.json'
LAYOUT_FILE = DATA_DIR / 'study-layout.json'
KEY = r'Software\Microsoft\Windows\CurrentVersion\Notifications\Settings'

# Optional read-only reference to helper executables if present in review/install dir
HELPER_CANDIDATES = [
    ROOT / 'helpers',
]

BROWSERS = {'chrome.exe', 'msedge.exe', 'brave.exe', 'firefox.exe'}
SAFE = set(
    (
        'explorer.exe taskmgr.exe python.exe pythonw.exe systemsettings.exe '
        'applicationframehost.exe shellexperiencehost.exe startmenuexperiencehost.exe '
        'securityhealthsystray.exe textinputhost.exe consent.exe logonui.exe '
        'winlogon.exe dwm.exe cmd.exe conhost.exe powershell.exe pwsh.exe '
        'windowsterminal.exe mmc.exe credentialuibroker.exe msedgewebview2.exe'
    ).split()
)

PRESET_SITES = [
    ('bilibili.com', 'B 站'),
    ('x.com', '推特 X'),
    ('twitter.com', '推特旧域名'),
    ('douyin.com', '抖音'),
    ('youtube.com', 'YouTube'),
    ('zhihu.com', '知乎'),
    ('xiaohongshu.com', '小红书'),
    ('weibo.com', '微博'),
    ('taobao.com', '淘宝'),
    ('chatgpt.com', 'ChatGPT'),
]
SITE_MAP = dict(PRESET_SITES)
APP_LABELS = {
    'chrome.exe': 'Chrome',
    'msedge.exe': 'Microsoft Edge',
    'brave.exe': 'Brave',
    'firefox.exe': 'Firefox',
    'weixin.exe': '微信',
    'wechat.exe': '微信',
    'qq.exe': 'QQ',
    'blender.exe': 'Blender',
    'chatgpt.exe': 'ChatGPT 桌面版',
    'hermes agent.exe': 'Hermes 桌面版',
    'notepad.exe': '记事本',
    'calc.exe': '计算器',
    'explorer.exe': '文件资源管理器',
    'code.exe': 'VS Code',
}
MUTE_LABELS = {
    'com.bilibili.bilibiliPC': '哔哩哔哩',
    'com.openai.codex': 'ChatGPT（桌面）',
    'com.moonshot.kimichat': 'Kimi',
    'Bytedance.JianyingPro': '剪映',
    'com.google.gemini.windows': 'Gemini',
}


def helper_exe(name: str) -> Path | None:
    for base in HELPER_CANDIDATES:
        p = base / name
        if p.is_file():
            return p
    return None


def pretty(name: str) -> str:
    return SITE_MAP.get(name, APP_LABELS.get(name, MUTE_LABELS.get(name, name)))


def save(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), 'utf-8')
    tmp.replace(path)


def read(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text('utf-8'))


def digest(salt_hex: str, password: str) -> str:
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), bytes.fromhex(salt_hex), 600000).hex()


def domain(raw: str) -> str:
    s = raw.strip().lower()
    h = urlsplit(s if '://' in s else 'https://' + s).hostname or ''
    h = h.rstrip('.').encode('idna').decode()
    if not re.fullmatch(r'(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z]{2,63}', h):
        raise ValueError('请输入完整域名，例如 example.com')
    return h


def match(host: str, name: str) -> bool:
    return host == name or host.endswith('.' + name)


def minute(s: str) -> str:
    s = s.strip()
    if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', s):
        raise ValueError('时间请用 24 小时制格式，例如 09:00')
    return s


def active(a: str, b: str, t: str) -> bool:
    if a == b:
        return True
    return a <= t < b if a < b else t >= a or t < b


def notifications() -> list[str]:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
        skip = (
            'windows.system',
            'windows.security',
            'microsoft.windows.security',
            'windows.defender',
            'windows.securitycenter',
            'windows.systemtoast',
        )
        return sorted(
            winreg.EnumKey(k, i)
            for i in range(winreg.QueryInfoKey(k)[0])
            if not winreg.EnumKey(k, i).lower().startswith(skip)
        )


def notify_change(items: list[str] | None = None) -> list[str]:
    undo = read(JOURNAL, {})
    failed: list[str] = []
    for name in (items if items is not None else list(undo)):
        try:
            if '\\' in name or not name:
                raise ValueError()
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                KEY + '\\' + name,
                0,
                winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE,
            ) as k:
                try:
                    v, t = winreg.QueryValueEx(k, 'Enabled')
                except FileNotFoundError:
                    v, t = None, winreg.REG_DWORD
                if items is not None:
                    if v == 0:
                        continue
                    if t != winreg.REG_DWORD:
                        raise ValueError()
                    undo[name] = v
                    save(JOURNAL, undo)
                    winreg.SetValueEx(k, 'Enabled', 0, winreg.REG_DWORD, 0)
                else:
                    if v == 0:
                        if undo[name] is None:
                            winreg.DeleteValue(k, 'Enabled')
                        else:
                            winreg.SetValueEx(k, 'Enabled', 0, winreg.REG_DWORD, undo[name])
                    del undo[name]
        except (OSError, ValueError):
            failed.append(name)
    if undo:
        save(JOURNAL, undo)
    elif JOURNAL.exists():
        JOURNAL.unlink()
    return failed


def identify(h: int):
    if not h or not g.IsWindow(h):
        return None
    pid = wp.GetWindowThreadProcessId(h)[1]
    if pid == os.getpid():
        return None
    return (h, pid)


def exe_name(h: int) -> str:
    try:
        return psutil.Process(wp.GetWindowThreadProcessId(h)[1]).name().lower()
    except Exception:
        return ''


def proc(h: int) -> str:
    try:
        p = psutil.Process(wp.GetWindowThreadProcessId(h)[1])
        if p.pid == os.getpid() or p.exe().lower().startswith(os.environ['windir'].lower() + '\\'):
            return ''
        return p.name().lower()
    except Exception:
        return ''


def windows() -> set[int]:
    out: set[int] = set()

    def collect(h, _):
        if g.IsWindowVisible(h) and not g.IsIconic(h):
            out.add(h)

    g.EnumWindows(collect, None)
    return out


def scan_windows():
    rows = []

    def collect(h, _):
        ident = identify(h)
        if not (g.IsWindowVisible(h) and ident) or g.GetWindow(h, 4) or (g.GetWindowLong(h, -20) & 0x80):
            return
        if g.GetClassName(h) in ('Shell_TrayWnd', 'Progman', 'WorkerW', 'Windows.UI.Core.CoreWindow'):
            return
        if not g.GetWindowTextLength(h):
            return
        app = exe_name(h)
        if app and app != 'msedgewebview2.exe':
            rows.append((ident, app))

    g.EnumWindows(collect, None)
    return rows


def popup(h: int) -> bool:
    style = g.GetWindowLong(h, -16)
    ex = g.GetWindowLong(h, -20)
    return (
        g.GetClassName(h) not in ('#32770', '#32768', 'tooltips_class32')
        and not g.GetWindow(h, 4)
        and bool(ex & 0x88 or (style & 0x80000000 and not style & 0xC00000))
    )


def query_domain(h: int) -> str:
    tool = helper_exe('Domain.exe')
    if not tool:
        return '?'
    try:
        return (
            subprocess.run(
                [str(tool)],
                input=str(h) + '\n',
                capture_output=True,
                text=True,
                timeout=2,
                creationflags=subprocess.CREATE_NO_WINDOW,
            ).stdout.strip().lower()
            or '?'
        )
    except Exception:
        return '?'


def running_apps() -> list[str]:
    names = set()
    for p in psutil.process_iter(['name']):
        n = p.info.get('name')
        if n and n.lower().endswith('.exe') and n.lower() not in SAFE:
            names.add(n.lower())
    return sorted(names)


def fmt_duration(seconds: float) -> str:
    n = max(0, int(seconds))
    if n >= 3600:
        return f'{n // 3600} 小时 {(n % 3600) // 60} 分'
    return f'{n // 60} 分 {n % 60:02d} 秒'
