"""Automated tests for 自律 Modern backend, search engine, and API bridge."""
from __future__ import annotations

import sys
import tempfile
from unittest.mock import patch
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import focus_core, timing
from backend.plans_core import days_label, matches, overlaps, span
from backend.search_engine import displays, search_items, website
import app as main_app


def test_domain_and_url():
    assert focus_core.domain('https://www.Bilibili.com/video/BV1') == 'www.bilibili.com'
    host, url = website('bilibili.com/read')
    assert host == 'bilibili.com' and url == 'https://bilibili.com/read'
    try:
        website('javascript:alert(1)')
        raise AssertionError('Should reject non-http scheme')
    except ValueError:
        pass


def test_schedule_matching():
    rule = {'name': '夜间', 'start': '23:00', 'end': '06:00', 'days': [0], 'enabled': True}
    assert matches(rule, datetime(2026, 12, 21, 23, 30))  # Monday 23:30
    assert matches(rule, datetime(2026, 12, 22, 5, 59))   # Tuesday 05:59
    assert not matches(rule, datetime(2026, 12, 22, 6, 0))
    assert span(rule) == '23:00 – 次日 06:00'
    assert days_label({'days': [0, 1, 2, 3, 4]}) == '周一至周五'
    assert days_label({'days': []}) == '待补重复日'

    r2 = {'name': '凌晨', 'start': '02:00', 'end': '04:00', 'days': [1], 'enabled': True}
    assert overlaps(rule, r2)


def test_search_ranking_and_empty():
    cfg = {'allowed_apps': ['code.exe'], 'deny': ['zhihu.com'], 'rules': [], 'groups': [], 'profiles': {}}
    assert search_items('', [], cfg, opened=[]) == []
    res = search_items('b站', [('VS Code', r'C:\code.exe')], cfg, opened=[])
    assert any(x['kind'] == '网站' and 'bilibili.com' in x['subtitle'] for x in res)
    url_res = search_items('https://example.org/docs', [], cfg, opened=[])
    assert url_res[0]['kind'] == '网站' and url_res[0]['host'] == 'example.org'
    with patch('backend.search_engine.g.GetWindowText', side_effect=['首页', '视频'] * 3):
        opened = [((1, 101), '哔哩哔哩.exe'), ((2, 101), '哔哩哔哩.exe')]
        for query in ('B 站', '哔哩哔哩', 'Bilibili'):
            results = search_items(query, [('客户端', r'C:\apps\bilibili.exe')], cfg, opened)
            assert [r['value'][0] for r in results if r['kind'] == '窗口'] == [1, 2]
            assert any(r['kind'] == '应用' for r in results)
            if query == 'B 站':
                assert any(r['kind'] == '网站' and r['host'] == 'bilibili.com' for r in results)


def test_api_crud_in_sandbox():
    with tempfile.TemporaryDirectory() as td:
        old_cfg = focus_core.CFG
        focus_core.CFG = Path(td) / 'focus.json'
        try:
            main_app.CFG = focus_core.CFG
            api = main_app.ZiluAPI()
            # Override save_cfg target to temp file
            import importlib
            main_app.CFG = focus_core.CFG
            st = api.get_state()
            assert st['running'] is False and st['armed'] is False
            assert len(st['schemes']) >= 1
            assert not st['schedules']

            r = api.set_duration(30)
            assert r['ok'] and r['state']['durationMinutes'] == 30

            r = api.save_profile('写论文', '白名单', ['notepad.exe', 'code.exe'])
            assert r['ok'] and any(p['name'] == '写论文' for p in r['state']['profiles'])

            r = api.save_schedule({
                'name': '晚间复习',
                'start': '19:00',
                'end': '21:00',
                'days': [0, 2, 4],
                'method': '写论文',
                'enabled': True,
            })
            assert r['ok'] and any(s['name'] == '晚间复习' for s in r['state']['schedules'])

            # Referenced profile cannot be deleted
            r = api.delete_profile('写论文')
            assert not r['ok']

            r = api.set_theme('dark')
            assert r['ok'] and r['theme'] == 'dark'

            api.shutdown()
        finally:
            focus_core.CFG = old_cfg
            main_app.CFG = old_cfg


def test_displays():
    rects = displays()
    assert len(rects) >= 1
    x, y, r, b = rects[0]
    assert r > x and b > y


if __name__ == '__main__':
    for fn in (test_domain_and_url, test_schedule_matching, test_search_ranking_and_empty, test_api_crud_in_sandbox, test_displays):
        fn()
        print(f'PASS {fn.__name__}')
    print('ALL TESTS PASSED')
