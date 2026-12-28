"""自律 Modern — pywebview (WebView2) desktop app wrapping the real backend logic."""
from __future__ import annotations

import ctypes
import hmac
import os
import sys
import threading
import time
import uuid
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

import webview
import win32api
import win32event
import desktop
from exit_dialog import ExitGuard, confirm_focus_end
import win32gui as g

from backend import timing
from backend.demo_data import ensure_defaults
from backend.focus_core import (
    BROWSERS,
    CFG,
    JOURNAL,
    PRESET_SITES,
    SAFE,
    digest,
    domain,
    exe_name,
    fmt_duration,
    minute,
    notifications,
    notify_change,
    pretty,
    query_domain,
    read,
    running_apps,
    save,
    scan_windows,
)
from backend.plans_core import days_label, matches, overlaps, span
from curtain_win import CurtainController

UI_DIR = Path(__file__).resolve().parent / 'ui'


from partner import Partner, GUARDS, LIMITS
from backend.search_engine import catalog
from entry_models import Entries, Quiet, migrate

class ZiluAPI(Entries):
    """Exposed to JavaScript as `window.pywebview.api`."""

    def __init__(self):
        self.cfg = ensure_defaults(read(CFG, {}))
        if self.cfg.get('manual_policy') == '单项限时':
            self.cfg['manual_policy'] = '只计时'
        migrate(self.cfg)
        self._active_index=None
        self._quiet_name=""
        self._quiet=Quiet()
        self.save_cfg()

        # Runtime state (never auto-locks on startup!)
        # Bridge calls run on separate threads, concurrently with timer expiry.
        self._focus_lock = threading.RLock()
        self.running = False
        self.armed = False
        self.until = 0.0
        self.duration_minutes = int(self.cfg.get('minutes', 45))
        self.manual_policy = str(self.cfg.get('manual_policy', '只计时'))
        self.streak = 0.0
        self.rest = 0.0
        self.ai_active = False
        self._partner = Partner(self)
        self.ai_limit_minutes = int(self.cfg.get('ai_limit_minutes', 3))
        self._ensure_ai_targets()
        self._curtain = CurtainController(self)
        self._focus_revision = 0
        self._end_prompt = None
        self._desktop_error = ''

        self._stop_evt = threading.Event()
        self._worker = threading.Thread(target=self._loop, daemon=True)
        self._worker.start()

    def _ensure_ai_targets(self):
        from backend.demo_data import DEFAULT_CONFIG
        import copy
        if not isinstance(self.cfg.get('ai_targets'), list):
            self.cfg['ai_targets'] = copy.deepcopy(DEFAULT_CONFIG['ai_targets'])
        if not isinstance(self.cfg.get('custom_layouts'), list):
            self.cfg['custom_layouts'] = []
        # Ensure newly added built-in targets appear even if old sandbox focus.json exists
        existing_ids = {t.get('id') for t in self.cfg['ai_targets']}
        changed = False
        for item in DEFAULT_CONFIG['ai_targets']:
            if item['id'] not in existing_ids:
                self.cfg['ai_targets'].append(copy.deepcopy(item))
                changed = True
        if changed:
            self.save_cfg()

    def save_cfg(self):
        save(CFG, self.cfg)

    def resolve_profile(self, name: str):
        if name == '白名单':
            return '白名单', self.cfg.get('allowed_apps', [])
        if name == '屏蔽名单':
            return '屏蔽名单', self.cfg.get('deny', [])
        v = self.cfg.get('profiles', {}).get(name)
        return (v['kind'], v['items']) if v else ('', [])

    def _verify_pwd(self, password: str | None) -> bool:
        if 'pwd' not in self.cfg:
            return True
        if password is None:
            return False
        salt, val = self.cfg['pwd']
        return hmac.compare_digest(val, digest(salt, password))

    def _loop(self):
        prev = time.monotonic()
        while not self._stop_evt.wait(0.5):
            now_mono = time.monotonic()
            dt = min(1.5, max(0.0, now_mono - prev))
            prev = now_mono
            with self._focus_lock:
                if self.running and self.until and time.time() >= self.until:
                    self._finish_countdown()
                    day = timing.usage(self.cfg, datetime.now())
                    day['rounds'] += 1
                    self.save_cfg()
                elif self.running:
                    day = timing.usage(self.cfg, datetime.now())
                    timing.measure(day, dt, '', '', False, dt)
                # A schedule can enter/leave its time slot while minimized or
                # following a wake from sleep. Arming alone is not an active slot.
                self._sync_desktop()

            try:self._quiet.update(self)
            except Exception:self._quiet.warning='免打扰应用失败，请检查通知设置'

    # ---------- State snapshot ----------

    def get_state(self) -> dict:
        now = datetime.now()
        day = timing.usage(self.cfg, now)
        options = list(self.cfg['profiles'])
        schemes = [
            {'name': '只计时', 'kind': '计时', 'count': 0, 'builtin': True},
            *[
                {
                    'name': name,
                    'kind': self.resolve_profile(name)[0],
                    'count': len(self.resolve_profile(name)[1]),
                    'builtin': name in ('白名单', '屏蔽名单'),
                }
                for name in options
            ],
        ]

        schedules_out = []
        for idx, s in enumerate(self.cfg.get('schedules', [])):
            method = s.get('method', '跟随计划')
            eff = self.cfg.get('plan_mode', '屏蔽名单') if method == '跟随计划' else method
            schedules_out.append({
                'index': idx,
                'name': s['name'],
                'start': s['start'],
                'end': s['end'],
                'span': span(s),
                'days': sorted(s.get('days', [])),
                'daysLabel': days_label(s),
                'method': method,
                'effectiveMethod': eff,
                'quiet': s.get('quiet',''),
                'enabled': bool(s.get('enabled')),
                'activeNow': matches(s, now),
            })

        pending_count = sum(1 for s in self.cfg.get('schedules', []) if not s.get('days'))
        next_tip = self._next_schedule_tip(now)


        left = max(0, int(self.until - time.time() + 0.99)) if (self.running and self.until) else (self.duration_minutes * 60)
        end_label = time.strftime('%H:%M 结束', time.localtime(self.until)) if (self.running and self.until) else (
            time.strftime('预计 %H:%M 结束', time.localtime(time.time() + self.duration_minutes * 60))
            if self.duration_minutes else '手动结束'
        )

        return {
            'theme': self.cfg.get('theme', 'light'),
            'hasPassword': 'pwd' in self.cfg,
            'running': self.running,
            'activeIndex': self._active_index if self.running else None,
            'countdowns': [dict(v,index=i) for i,v in enumerate(self.cfg['countdowns'])],
            'quietProfiles': [dict(v,name=k) for k,v in self.cfg['quiet_profiles'].items()],
            'quietWarning': self._quiet.warning,
            'armed': self.armed,
            'curtainOpen': self._curtain.is_open,
            'focusRequired': self._curtain.required,
            'desktopError': self._desktop_error,
            'durationMinutes': self.duration_minutes,
            'remainingSeconds': left,
            'endLabel': end_label,
            'manualPolicy': self.manual_policy,
            'aiEnabled': self.ai_active,
            'aiSelectedCount': sum(1 for t in self.cfg.get('ai_targets', []) if t.get('enabled')),
            'planMode': self.cfg.get('plan_mode', '屏蔽名单'),
            'todayActive': fmt_duration(day.get('active', 0)),
            'todayFocus': fmt_duration(day.get('focus', 0)),
            'todayRounds': int(day.get('rounds', 0)),
            'schemes': schemes,
            'profiles': [
                {
                    'name': name,
                    'kind': self.resolve_profile(name)[0],
                    'items': list(self.resolve_profile(name)[1]),
                    'itemLabels': [pretty(x) for x in self.resolve_profile(name)[1]],
                    'builtin': name in ('白名单', '屏蔽名单'),
                }
                for name in options
            ],
            'schedules': schedules_out,
            'pendingSchedules': pending_count,
            'nextScheduleTip': next_tip,
            'presetSites': [{'host': h, 'name': n} for h, n in PRESET_SITES],
            'aiActive': self.ai_active,
            'aiStatus': self._partner.status,
            'guards': {k:self.cfg.get(k,v) for k,v in GUARDS.items()},
            'aiReturn': self.cfg.get('ai_return',True),
            'aiNotify': self.cfg.get('ai_notify',True),
            'aiTargets': list(self.cfg.get('ai_targets', [])),
            'aiLimitMinutes': self.ai_limit_minutes,
            'planSummary': (
                '计划已启用 · 今日活跃 ' + fmt_duration(day.get('active', 0))
                if self.armed else '保存不会自动启动限制'
            ),
        }

    def _next_schedule_tip(self, now: datetime) -> str:
        items = self.cfg.get('schedules', [])
        active_now = [v for v in items if matches(v, now)]
        if active_now:
            v = min(active_now, key=lambda x: (x['end'] <= now.strftime('%H:%M'), x['end']))
            return '当前时段 · ' + v['name'] + (' 至明天 ' if v['end'] <= now.strftime('%H:%M') else ' 至今天 ') + v['end']
        upcoming = [
            (d, x['start'], x['name'])
            for x in items
            if x.get('enabled')
            for d in range(8)
            if (now.weekday() + d) % 7 in x.get('days', []) and (d or x['start'] > now.strftime('%H:%M'))
        ]
        if not upcoming:
            if any(not v.get('days') for v in items):
                return '有待补全重复日的时段'
            return '尚未启用定时时段'
        d, t, name = min(upcoming)
        day_str = '今天' if d == 0 else ('明天' if d == 1 else '周' + '一二三四五六日'[(now.weekday() + d) % 7])
        return f'下次 · {day_str} {t} {name}'

    # ---------- Theme & Window ----------

    def set_theme(self, theme: str) -> dict:
        if theme not in ('light', 'dark'):
            return {'ok': False, 'error': '无效主题'}
        self.cfg['theme'] = theme
        self.save_cfg()
        return {'ok': True, 'theme': theme}

    def search_favorites(self,query):
        from backend.search_engine import search_items
        c=self._curtain
        c._preload_apps()
        return dict(items=search_items(query,c.apps_cache or [],self.cfg,opened=[]),
                    pins=self.cfg.get("search_pins",[]),loading=c.loading)

    def change_favorite(self,item,add):
        c=self._curtain
        if c.is_open:
            return dict(ok=False,error='请在专注桌面中调整标签')
        try:
            pins=list(self.cfg.get('search_pins',[]))
            if add:
                item=c._normalize(item)
                if item['kind'] not in ('应用','网站'):
                    raise ValueError('只支持固定应用和网站')
                if not any(p['value']==item['value'] for p in pins):
                    pins.append(item)
            else:
                pins=[p for p in pins if p['value']!=item['value']]
            self.cfg['search_pins']=pins
            self.save_cfg()
            return dict(ok=True)
        except Exception as exc:
            return dict(ok=False,error=str(exc))

    def open_curtain(self) -> dict:
        with self._focus_lock:
            if self._stop_evt.is_set():
                return {'ok': False, 'error': '自律正在退出'}
            return self._curtain.open(manual=True)

    # ---------- Focus Timer ----------

    def set_duration(self, minutes: int) -> dict:
        if self.running:
            return {'ok': False, 'error': '请先结束当前专注'}
        m = int(minutes)
        if not 0 <= m <= 1440:
            return {'ok': False, 'error': '时长需在 0–1440 分钟之间'}
        self.duration_minutes = m
        self.cfg['minutes'] = m
        self.save_cfg()
        return {'ok': True, 'state': self.get_state()}

    def set_policy(self, name: str) -> dict:
        if self.running:
            return {'ok': False, 'error': '专注进行中无法切换方案'}
        if name != '只计时' and not self.resolve_profile(name)[0]:
            return {'ok': False, 'error': '请选择已有方案'}
        self.manual_policy = name
        self.cfg['manual_policy'] = name
        self.save_cfg()
        return {'ok': True, 'state': self.get_state()}

    def start_countdown(self, index, password=None) -> dict:
        with self._focus_lock:
            if self._stop_evt.is_set():
                return {'ok': False, 'error': '自律正在退出'}
            if type(index) is not int or not 0 <= index < len(self.cfg['countdowns']):
                return {'ok': False, 'error': '请选择有效的倒计时'}
            return super().start_countdown(index, password)

    def _active_slots(self):
        if not self.armed:
            return ()
        now = datetime.now()
        return tuple(i for i, slot in enumerate(self.cfg['schedules']) if matches(slot, now))

    def _sync_desktop(self):
        # Called under _focus_lock. Keep the same windows, layout and tabs
        # until the last overlapping source has ended.
        if self._stop_evt.is_set():
            return False
        ctrl = self._curtain
        active = self._active_slots()
        if not self.running and not active:
            ctrl.release()
            return True
        if ctrl.is_open and ctrl.required:
            return True
        opened = ctrl.open(manual=False)
        if opened['ok']:
            self._desktop_error = ''
            return True
        # A partial overlay must never strand the user or leave a timer
        # running invisibly. A new attempt requires deliberate user action.
        self.running = False
        self.until = 0.0
        if active:
            self.armed = False
        self._desktop_error = '专注桌面打开失败，已停止本次专注，请重新启动。'
        return False

    def _finish_countdown(self):
        self.running = False
        self.until = 0.0
        self._sync_desktop()

    def stop_countdown(self, password: str | None = None) -> dict:
        # A delayed Stop click after natural expiry must never start a new session.
        with self._focus_lock:
            if self.running:
                if not self._verify_pwd(password):
                    return {'ok': False, 'error': '密码不正确', 'needPwd': True}
                self._finish_countdown()
            return {'ok': True, 'message': '已结束本次倒计时', 'state': self.get_state()}

    def toggle_focus(self, password: str | None = None) -> dict:
        with self._focus_lock:
            if self._stop_evt.is_set():
                return {'ok': False, 'error': '自律正在退出'}
            if self.running:
                return self.stop_countdown(password)
            return self._begin_countdown(password)

    def _begin_countdown(self, password) -> dict:
        if type(self.duration_minutes) is not int or not 0 <= self.duration_minutes <= 1440:
            return {'ok': False, 'error': '请选择有效的倒计时时长'}
        if self.manual_policy != '只计时':
            _, items = self.resolve_profile(self.manual_policy)
            if not items:
                return {'ok': False, 'error': f'「{self.manual_policy}」还没有选择程序或网站'}
        if not self._verify_pwd(password):
            return {'ok': False, 'error': '密码不正确', 'needPwd': True}

        self.running = True
        self.until = (time.time() + self.duration_minutes * 60) if self.duration_minutes else 0.0
        self._focus_revision += 1
        if not self._sync_desktop():
            return dict(ok=False, error=self._desktop_error, state=self.get_state())
        return dict(ok=True, message=f'已开始专注 · {self.manual_policy}', state=self.get_state())

    # ---------- Plan Arm / Disarm ----------

    def toggle_plan(self, password: str | None = None, expected_armed=None) -> dict:
        with self._focus_lock:
            if self._stop_evt.is_set():
                return dict(ok=False, error='自律正在退出')
            if expected_armed is not None and self.armed != expected_armed:
                return dict(ok=False, error='计划状态已更新，请重新操作', state=self.get_state())
            if not self._verify_pwd(password):
                return dict(ok=False, error='密码不正确', needPwd=True)
            if not self.armed and not any(s.get('enabled') and s.get('days') for s in self.cfg['schedules']):
                return dict(ok=False, error='请先选择至少一个时段')
            self.armed = not self.armed
            self._focus_revision += 1
            if not self.armed:
                self.streak = self.rest = 0.0
            else:
                self._desktop_error = ''
            if not self._sync_desktop():
                return dict(ok=False, error=self._desktop_error, state=self.get_state())
            return dict(ok=True, message='定时已启动' if self.armed else '计划已停止', state=self.get_state())

    def set_plan_mode(self, name: str) -> dict:
        if self.armed:
            return {'ok': False, 'error': '请先停止计划'}
        self.cfg['plan_mode'] = name
        self.save_cfg()
        return {'ok': True, 'state': self.get_state()}

    # ---------- Profiles CRUD ----------

    def save_schedule(self, payload: dict) -> dict:
        if self.armed:
            return {'ok': False, 'error': '请先停止计划'}
        try:
            start = minute(payload['start'])
            end = minute(payload['end'])
        except ValueError as e:
            return {'ok': False, 'error': str(e)}
        days = sorted({int(d) for d in payload.get('days', []) if 0 <= int(d) <= 6})
        if start == end:
            return {'ok': False, 'error': '开始和结束时间不能相同'}
        if not days:
            return {'ok': False, 'error': '请至少选择一天重复日'}
        if not payload.get('method') or payload['method']=='跟随计划':
            payload['method']=self.cfg['plan_mode']
        if not self._check_pair(payload):return dict(ok=False,error='请选择有效的方案')
        rule = {
            'quiet': payload.get('quiet',''),
            'name': (payload.get('name') or '专注时段').strip()[:16],
            'start': start,
            'end': end,
            'days': days,
            'method': payload.get('method') or '跟随计划',
            'enabled': bool(payload.get('enabled', True)),
        }
        idx = payload.get('index')
        items = self.cfg.setdefault('schedules', [])
        if idx is None:
            items.append(rule)
        else:
            items[int(idx)] = rule
        conflict = [
            x['name'] for i, x in enumerate(items)
            if i != (idx if idx is not None else len(items) - 1) and x.get('enabled') and overlaps(rule, x)
        ]
        self.save_cfg()
        msg = '已保存' + (f'（与「{conflict[0]}」时间重叠）' if conflict else '')
        return {'ok': True, 'message': msg, 'state': self.get_state()}

    def toggle_schedule(self, index: int) -> dict:
        if self.armed:
            return {'ok': False, 'error': '请先停止计划'}
        s = self.cfg['schedules'][int(index)]
        if not s.get('days'):
            return {'ok': False, 'error': '请先为该时段补全重复日'}
        s['enabled'] = not s.get('enabled')
        self.save_cfg()
        return {'ok': True, 'state': self.get_state()}

    def delete_schedule(self, index: int) -> dict:
        if self.armed:
            return {'ok': False, 'error': '请先停止计划'}
        self.cfg['schedules'].pop(int(index))
        self.save_cfg()
        return {'ok': True, 'message': '已删除时段', 'state': self.get_state()}

    def batch_set_pending_days(self, days: list[int]) -> dict:
        if self.armed:
            return {'ok': False, 'error': '请先停止计划'}
        ds = sorted({int(d) for d in days if 0 <= int(d) <= 6})
        if not ds:
            return {'ok': False, 'error': '请至少选择一天'}
        count = 0
        for s in self.cfg.get('schedules', []):
            if not s.get('days'):
                s['days'] = ds
                s['enabled'] = False
                count += 1
        self.save_cfg()
        return {'ok': True, 'message': f'已为 {count} 条时段补全重复日', 'state': self.get_state()}

    # ---------- Pickers (Running Apps / Notifications / Browser Sites) ----------

    def _installed(self):
        self._curtain._preload_apps()
        if self._curtain.apps_cache is None:
            self._curtain.apps_cache=catalog()
        return {Path(p).name.lower() for _,p in self._curtain.apps_cache if Path(p).name.lower() not in SAFE}

    def get_picker_pool(self) -> dict:
        apps = sorted({n for _, n in scan_windows() if n not in SAFE} | set(running_apps()) | self._installed())
        return {
            'sites': [{'value': h, 'label': n, 'kind': '网站'} for h, n in PRESET_SITES],
            'apps': [{'value': a, 'label': pretty(a), 'kind': '程序'} for a in apps],
        }

    def scan_browser_sites(self) -> dict:
        hosts = set()
        for (h, _), n in scan_windows():
            if n in BROWSERS and not g.IsIconic(h):
                try:
                    raw = query_domain(h)
                    if raw and raw != '?':
                        hosts.add(domain(raw).removeprefix('www.'))
                except Exception:
                    pass
        return {'hosts': sorted(hosts)}

    def get_notification_pool(self) -> dict:
        try:
            ids = notifications()
        except OSError:
            ids = []
        apps = set(running_apps()) | self._installed()
        return {
            'mute': [{'id': x, 'label': pretty(x), 'selected': x in self.cfg.get('mute', [])} for x in sorted(set(ids) | set(self.cfg.get('mute', [])))],
            'pop': [{'id': x, 'label': pretty(x), 'selected': x in self.cfg.get('pop', [])} for x in sorted(set(apps) | set(self.cfg.get('pop', [])))],
        }

    def toggle_ai_target(self, target_id: str) -> dict:
        for item in self.cfg.get('ai_targets', []):
            if item.get('id') == target_id:
                item['enabled'] = not item.get('enabled')
                self.save_cfg()
                break
        return {'ok': True, 'state': self.get_state()}

    def add_ai_target(self, name: str, kind: str = '桌面') -> dict:
        clean = name.strip()[:20]
        if not clean:
            return {'ok': False, 'error': '请输入 AI 名称'}
        if kind not in ('桌面', '网页'):
            kind = '桌面'
        targets = self.cfg.setdefault('ai_targets', [])
        if any(t['name'].lower() == clean.lower() and t['kind'] == kind for t in targets):
            return {'ok': False, 'error': '已存在相同对象'}
        targets.append({
            'id': 'custom-' + uuid.uuid4().hex[:8],
            'name': clean,
            'kind': kind,
            'enabled': True,
            'custom': True,
        })
        self.save_cfg()
        return {'ok': True, 'message': f'已添加「{clean}」', 'state': self.get_state()}

    def remove_ai_target(self, target_id: str) -> dict:
        targets = self.cfg.get('ai_targets', [])
        self.cfg['ai_targets'] = [t for t in targets if not (t.get('id') == target_id and t.get('custom'))]
        self.save_cfg()
        return {'ok': True, 'state': self.get_state()}

    def set_ai_limit(self, minutes: int) -> dict:
        self.ai_limit_minutes = max(1, min(60, int(minutes)))
        self.cfg['ai_limit_minutes'] = self.ai_limit_minutes
        self.save_cfg()
        return {'ok': True, 'state': self.get_state()}

    def set_guard(self,key,value):
        if key not in GUARDS:
            return dict(ok=False,error='未知选项')
        if key in LIMITS:
            if type(value)!=int or not 1<=value<=LIMITS[key]:
                return dict(ok=False,error=f'请输入 1 到 {LIMITS[key]} 之间的整数')
        elif type(value)!=bool:
            return dict(ok=False,error='无效开关')
        self.cfg[key]=value
        self.save_cfg()
        return dict(ok=True,state=self.get_state())

    def set_ai_option(self,key,value):
        if key not in ('ai_notify','ai_return'):return dict(ok=False,error='无效选项')
        self.cfg[key]=bool(value)
        self.save_cfg()
        return dict(ok=True,state=self.get_state())

    def toggle_ai_watch(self):
        if self.ai_active:self._partner.stop()
        else:
            error=self._partner.start()
            if error:return dict(ok=False,error=error)
        return dict(ok=True,state=self.get_state())

    def _request_desktop_close(self, token):
        ctrl = self._curtain
        with self._focus_lock:
            if not token or ctrl._session is not token or self._stop_evt.is_set():
                return dict(ok=False, error='专注桌面已关闭')
            slots = self._active_slots()
            if not self.running and not slots:
                ctrl.close(session=token)
                return dict(ok=True)
            if self._end_prompt is not None:
                return dict(ok=False, error='请先完成验证')
            self._end_prompt = token
            snapshot = self._focus_revision, self.running, slots
            action = '结束倒计时并停止定时计划' if slots and self.running else (
                '停止定时计划' if slots else '结束倒计时')
            owner = ctrl.primary
        try:
            # Never hold the timer lock while the user is considering the
            # prompt. Expiry and normal shutdown must continue to work.
            if not confirm_focus_end(owner, self, action):
                return dict(ok=False, cancelled=True)
            with self._focus_lock:
                if (ctrl._session is not token or self._stop_evt.is_set() or
                        snapshot != (self._focus_revision, self.running, self._active_slots())):
                    return dict(ok=False, error='专注状态已变化，请重试')
                if slots:
                    self.armed = False
                    self.streak = self.rest = 0.0
                self.running = False
                self.until = 0.0
                ctrl.close(session=token)
                return dict(ok=True)
        except Exception:
            ctrl.note = '未能打开验证窗口，请重试'
            return dict(ok=False, error=ctrl.note)
        finally:
            with self._focus_lock:
                self._end_prompt = None

    def close_curtain(self):
        res = self._request_desktop_close(self._curtain._session)
        return dict(res, state=self.get_state())

    # ---------- Password ----------

    def set_password(self, old_pwd: str | None, new_pwd: str | None) -> dict:
        if not self._verify_pwd(old_pwd):
            return {'ok': False, 'error': '原密码不正确'}
        if not new_pwd:
            self.cfg.pop('pwd', None)
            self.save_cfg()
            return {'ok': True, 'message': '已移除密码保护', 'state': self.get_state()}
        if len(new_pwd) < 6:
            return {'ok': False, 'error': '密码至少需要 6 位'}
        salt = os.urandom(16).hex()
        self.cfg['pwd'] = [salt, digest(salt, new_pwd)]
        self.save_cfg()
        return {'ok': True, 'message': '密码已更新', 'state': self.get_state()}

    def shutdown(self):
        with self._focus_lock, ExitStack() as cleanup:
            if self._stop_evt.is_set():
                return
            self._stop_evt.set()
            # Revoke temporary TOPMOST before unrelated cleanup (e.g.
            # restoring notifications) can fail or block on disk access.
            cleanup.callback(self._quiet.close)
            cleanup.callback(self._partner.stop)
            self._curtain.close()


def main():
    ctypes.windll.user32.SetProcessDPIAware()
    packaged = getattr(sys, 'frozen', False)
    if packaged:
        mutex = win32event.CreateMutex(None, False, r'Local\Zilu.App.1')
        if win32api.GetLastError() == 183:
            for _ in range(50):
                tray_hwnd = g.FindWindow(desktop.CLASS, 'ZiluDesktop')
                if tray_hwnd:
                    g.PostMessage(tray_hwnd, desktop.SHOW, 0, 0)
                    break
                time.sleep(.1)
            return
    api = ZiluAPI()
    win = webview.create_window(
        '自律',
        (UI_DIR / 'index.html').as_uri(),
        width=980,
        height=690,
        min_size=(840, 580),
        background_color='#F8F7F3' if api.cfg.get('theme', 'light') == 'light' else '#111210',
        js_api=api,
    )
    guard = ExitGuard(win, api)
    win.events.closing += guard.check
    tray = desktop.Tray(win) if packaged else None
    if tray:
        win.events.loaded += tray.start

    def closed():
        try:
            api.shutdown()
        finally:
            if tray:
                tray.cleanup()

    win.events.closed += closed
    try:
        webview.start(debug=False, gui='edgechromium', icon=str(UI_DIR.parent / 'umbrella.ico'))
    finally:
        # The event loop can also unwind without a normal closed callback.
        api.shutdown()


if __name__ == '__main__':
    main()
