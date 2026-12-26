"""Safe isolated demo config so testing never touches production focus.json."""
from __future__ import annotations

DEFAULT_CONFIG = {
    'minutes': 45,
    'manual_policy': '只计时',
    'plan_mode': '只计时',
    'theme': 'light',
    'allowed_apps': [],
    'deny': [],
    'profiles': {},
    'mute': [],
    'pop': [],
    'schedules': [],
    'daily': 0,
    'stretch': 50,
    'pause': 10,
    'history': {},
    'ai_limit_minutes': 3,
    'ai_targets': [
        {'id': 'hermes', 'name': 'Hermes', 'kind': '桌面', 'enabled': False, 'custom': False},
        {'id': 'deepseek', 'name': 'DeepSeek', 'kind': '桌面', 'enabled': False, 'custom': False},
        {'id': 'harness', 'name': 'Harness', 'kind': '桌面', 'enabled': False, 'custom': False},
        {'id': 'chatgpt', 'name': 'ChatGPT', 'kind': '桌面', 'enabled': False, 'custom': False},
        {'id': 'muse', 'name': 'Muse', 'kind': '桌面', 'enabled': False, 'custom': False},
        {'id': 'antigravity', 'name': 'Antigravity', 'kind': '桌面', 'enabled': False, 'custom': False},
        {'id': 'gemini', 'name': 'Gemini', 'kind': '桌面', 'enabled': False, 'custom': False},
        {'id': 'chatgpt-web', 'name': 'ChatGPT 网页版', 'kind': '网页', 'enabled': False, 'custom': False},
        {'id': 'muse-web', 'name': 'Muse 网页版', 'kind': '网页', 'enabled': False, 'custom': False},
        {'id': 'gemini-web', 'name': 'Gemini 网页版', 'kind': '网页', 'enabled': False, 'custom': False},
    ],
    'custom_layouts': [],
}


def ensure_defaults(cfg: dict) -> dict:
    import copy
    for k, v in DEFAULT_CONFIG.items():
        if k not in cfg:
            cfg[k] = copy.deepcopy(v)
    return cfg
