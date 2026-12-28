"""Reversible, per-monitor search surface and a shelf of user-selected windows."""
from __future__ import annotations
from collections import deque
import ctypes
import subprocess
import threading
import time
from pathlib import Path
from uuid import uuid4

import psutil
import webview
import win32con as C
import win32gui as g
from backend.focus_core import exe_name, identify, scan_windows
from backend.plans_core import jump_window, window_bounds
from backend.popup_guard import PopupSignals, obstruction
from backend.system_status import StatusArea, quick_settings
from layout_lock import WindowLayoutLock, exposed_windows
from backend.search_engine import catalog, displays, find_browser, is_allowed, search_items, website

FLAGS = 0x0013 | 0x4000  # preserve position and size, no activation, async
RESTORE_CHECKS = 8
UI_DIR = Path(__file__).resolve().parent / 'ui'
WECHAT = ('weixin.exe','wechat.exe')
BILIBILI = ('哔哩哔哩.exe', 'bilibili.exe')


def _player_candidate(h, pid, window_class):
    """Only full-size interactive windows of the same Bilibili client."""
    try:
        if not g.IsWindowVisible(h) or g.IsIconic(h):
            return False
        if g.GetClassName(h) != window_class or identify(h) != (h, pid):
            return False
        if g.GetWindowLong(h, C.GWL_EXSTYLE) & (C.WS_EX_TOOLWINDOW | C.WS_EX_NOACTIVATE):
            return False
        owner = g.GetWindow(h, C.GW_OWNER)
        if owner and identify(owner) != (owner, pid):
            return False
        x, y, right, bottom = g.GetWindowRect(h)
        return right - x >= 320 and bottom - y >= 180
    except Exception:
        return False  # destroyed during enumeration


def _player_windows(source):
    windows = []
    window_class = g.GetClassName(source[0])
    def collect(h, _):
        if _player_candidate(h, source[1], window_class):
            windows.append(h)
    g.EnumWindows(collect, None)
    return windows


def executable(key):
    try:
        return psutil.Process(key[1]).exe().casefold()
    except Exception:
        return ''


def visible(key):
    try:
        return bool(key and identify(key[0]) == key and g.IsWindowVisible(key[0]))
    except Exception:
        return False


def owned_by(window, owner):
    """Verify both identities before following Win32's owner chain."""
    if window[1] != owner[1] or identify(window[0]) != window:
        return False
    return g.GetAncestor(window[0], 3) == owner[0] and identify(owner[0]) == owner


def pinned_popups(owner):
    """Windows can demote a pinned tool palette when its owner is lowered."""
    result = []
    def collect(h, _):
        try:
            if h == owner[0] or not g.GetWindow(h, C.GW_OWNER):
                return
            child = (h, owner[1])
            if owned_by(child, owner) and g.GetWindowLong(h, C.GWL_EXSTYLE) & C.WS_EX_TOPMOST:
                result.append(child)
        except Exception:
            pass  # A transient window was destroyed during enumeration.
    g.EnumWindows(collect, None)
    return result


def wechat_windows():
    """Only login/main candidates, including untitled Qt windows. Never read chat text."""
    rows = []
    def collect(h, _):
        try:
            if not g.IsWindowVisible(h) or g.IsIconic(h) or g.GetWindow(h,4):
                return
            cls = g.GetClassName(h)
            if not (cls.startswith(('Qt','WeChatMainWnd','WeChatLoginWnd','WeixinMainWnd'))):
                return
            if g.GetWindowLong(h,-20) & 0x08000080:
                return
            x,y,r,b = g.GetWindowRect(h)
            if r-x < 210 or b-y < 220 or exe_name(h) not in WECHAT:
                return
            key = identify(h)
            if key:
                rows.append((key,executable(key),(r-x)*(b-y)))
        except Exception:
            pass
    g.EnumWindows(collect,None)
    return rows


def screen_box(rect, scale):
    x,y,r,b=rect
    return dict(x=round(x/scale),y=round(y/scale),width=round((r-x)/scale),height=round((b-y)/scale))


class CurtainController:
    def __init__(self, app):
        self.app = app
        self.is_open = False
        self.primary = self.bar = self.selected = None
        self.secondaries = []
        self.rects = []
        self.apps_cache = None
        self.loading = False
        self._lock = threading.RLock()
        self._session = None
        self.required = False
        self._layout = WindowLayoutLock()
        self.tabs = {}
        self.raised = {}  # key -> whether this controller added TOPMOST
        self._bili_seen = {}  # pid -> already visible client windows
        self._bili_front = None
        # Separate from the shelf: an async lower may outlive its tab or session.
        self._restoring = {}  # (hwnd, pid) -> (attempts, successfully posted)
        self._original_pins = {}  # owner -> its already pinned tool windows
        # Timed-out windows are only reconsidered when explicitly shown again.
        self._unconfirmed = deque(maxlen=64)
        self._restorer = None
        self._status = None
        self._quick_until = 0
        self.searching = True
        self.note = ''
        self._recent = []
        self.reset = 0
        self.scale = 1
        self._last_bounds = 0
        self._request = 0

    def _preload_apps(self):
        if self.apps_cache is not None or self.loading:
            return
        self.loading = True
        def load():
            try:
                self.apps_cache = catalog()
            except Exception:
                self.apps_cache = []
            finally:
                self.loading = False
        threading.Thread(target=load, daemon=True).start()

    def _get_hwnd(self, win):
        try:
            return int(win.native.Handle.ToInt64())
        except Exception:
            return None

    def open(self, manual=True):
        with self._lock:
            if self.is_open:
                if not manual and not self.required:
                    self.required = True
                    self.show_search()
                elif manual:
                    self.show_search()
                return {'ok':True}
            token = self._session = object()
            self._quick_until = 0
            self.required = not manual
            try:
                self.is_open = True
                self.searching = True
                self._preload_apps()
                self.note = ''
                self.tabs.clear()
                for item in self.app.cfg.get('search_pins',[]):
                    if isinstance(item,dict) and item.get('kind') in ('应用','网站') and item.get('value'):
                        self._new(item,True)
                if not all((UI_DIR / name).is_file() for name in ('workspace.html', 'workspace.js', 'shelf.html')):
                    raise FileNotFoundError('缺少专注桌面文件')
                self.scale = ctypes.windll.user32.GetDpiForSystem()/96 or 1
                self.rects = displays()
                style = dict(frameless=True,shadow=False,on_top=True,easy_drag=False,
                             min_size=(1,1),background_color='#12110F')
                self.primary = webview.create_window('自律 · 专注桌面',(UI_DIR/'workspace.html').as_uri(),
                    **style,**screen_box(self.rects[0],self.scale),js_api=CurtainAPI(self))
                self._guard(self.primary, token)
                for rect in self.rects[1:]:
                    sec = webview.create_window('自律 · 遮罩',html='<body style="background:#12110f"></body>',
                        **style,**screen_box(rect,self.scale),focus=False)
                    self.secondaries.append(sec)
                    self._guard(sec, token)
                self.bar = webview.create_window('自律 · 标签栏',(UI_DIR/'shelf.html').as_uri(),
                    **style,**screen_box(self._bar_rect(),self.scale),focus=False,js_api=BarAPI(self))
                self._guard(self.bar, token)
                self._status = StatusArea()
                threading.Thread(target=self._status.watch, daemon=True).start()
                threading.Thread(target=self._watch,args=(token,),daemon=True).start()
                return {'ok':True}
            except Exception as exc:
                error = '无法打开专注桌面：' + str(exc)
        # Destroy partial windows outside the controller lock. Native closed
        # callbacks can arrive asynchronously, even after a new session opens.
        self.close(session=token)
        return {'ok':False,'error':error}

    def _guard(self, window, token):
        # WinForms invokes closing synchronously. Never block that thread on
        # a lock held by a bridge call which may itself be destroying a form.
        def closing():
            if self._session is token and self.required:
                self.note = '请从底栏结束专注'
                return False
            return True
        window.events.closing += closing
        window.events.closed += lambda: self.close(session=token)

    def release(self):
        """End a timed workspace even when it began on a manual search page."""
        with self._lock:
            if not self.required:
                return
            token = self._session
        self.close(session=token)

    def _bar_rect(self):
        x,y,r,b = self.rects[0]
        return (x,b-round(48*self.scale),r,b)

    def _fit(self):
        now=time.monotonic()
        if now-self._last_bounds>2:
            rects=displays()
            if rects != self.rects and self._layout.keys:
                self._layout.clear()
                self.note='显示器布局已变化，已解锁'
            if len(rects)==len(self.rects):
                self.rects=rects
            self.scale = ctypes.windll.user32.GetDpiForSystem()/96 or 1
            self._last_bounds=now
        for win,box in zip([self.primary,*self.secondaries,self.bar],[*self.rects,self._bar_rect()]):
            h=self._get_hwnd(win)
            if not h or not g.IsWindow(h):
                continue
            if g.IsIconic(h) or not g.IsWindowVisible(h):
                # Restore only our own search surfaces and shelf, not user apps.
                ctypes.windll.user32.ShowWindowAsync(ctypes.c_void_p(h), 4)
                continue
            if tuple(g.GetWindowRect(h))!=box:
                x,y,r,b=box
                g.SetWindowPos(h,0,x,y,r-x,b-y,0x4014)  # preserve z-order and focus

    def _stack(self):
        """Repair only an inverted stack. No stealing focus, hiding Explorer or disabling keys."""
        if not self.is_open or self._session is None:
            return
        ph,bh = self._get_hwnd(self.primary),self._get_hwnd(self.bar)
        if not ph or not bh:
            return
        # WinForms disables the owner during password/exit confirmation. Never
        # re-stack a cover over the dialog needed to leave this workspace.
        if not g.IsWindowEnabled(ph) or not g.IsWindowEnabled(bh):
            return
        order={}
        def collect(h,_):
            if g.IsWindowVisible(h):
                order[h]=len(order)
        g.EnumWindows(collect,None)
        covers=[ph]+[self._get_hwnd(w) for w in self.secondaries]
        # Only the windows actually raised for this session belong above the
        # covers. Merely being pinned, installed or in a scheme is insufficient.
        blocker = obstruction(order, [*covers, bh], self.raised, self.rects,
                              time.monotonic() < self._quick_until)
        for h in covers:
            if h in order and (not g.GetWindowLong(h,-20)&8 or
                               (blocker is not None and blocker < order[h])):
                g.SetWindowPos(h,-1,0,0,0,0,FLAGS)
                order[h]=-1
        top=min((order[h] for h in covers if h in order),default=0)
        changed=False
        for key in sorted(self.raised,key=lambda k:order.get(k[0],0),reverse=True):
            h=key[0]
            if h not in order or not visible(key) or g.IsIconic(h):
                continue
            pinned = bool(g.GetWindowLong(h, C.GWL_EXSTYLE) & C.WS_EX_TOPMOST)
            if order[h] > top or not pinned:
                if not pinned and not self.raised[key]:
                    self._claim(key)
                g.SetWindowPos(h,-1,0,0,0,0,FLAGS)
                changed=True
        if bh in order and (changed or order[bh]>min([top]+[order.get(k[0],99999) for k in self.raised]) or not g.GetWindowLong(bh,-20)&8):
            g.SetWindowPos(bh,-1,0,0,0,0,FLAGS)

    def search(self, query):
        self._preload_apps()
        items=search_items(query,self.apps_cache or [],self.app.cfg) if query.strip() else []
        return dict(items=items,loading=self.loading,hint='↑ ↓ 选择  ·  ↵ 打开' if items else
                    ('正在索引应用…' if self.loading else '未找到匹配项，可输入完整网址'))

    def _allowed(self,app,host=''):
        a=self.app
        return bool(app) and is_allowed(a.cfg,a.running,a.manual_policy,a.armed,a.streak,a.rest,app,host,a.resolve_profile)

    def _new(self,item,pin=False):
        tab=dict(id=uuid4().hex,item=item,pin=pin,key=None,app='',host='',path='',pending=None,
                 shown=False,watch=False,ignore=set(),area=0)
        self.tabs[tab['id']]=tab
        return tab

    def _find(self,item):
        for t in self.tabs.values():
            if item['kind']=='窗口':
                if t['key']==tuple(item['value']):
                    return t
            elif item['kind']==t['item']['kind'] and item['value']==t['item']['value']:
                return t

    def _save_pins(self):
        self.app.cfg['search_pins']=[t['item'] for t in self.tabs.values() if t['pin']]
        self.app.save_cfg()

    def _normalize(self,item):
        kind=item['kind']
        value=item['value']
        if kind=='网站':
            host,url=website(str(value))
            return dict(kind=kind,value=url,title=item.get('title') or host,host=host)
        if kind=='应用':
            for title,path in self.apps_cache or []:
                if str(value).casefold()==path.casefold():
                    return dict(kind=kind,value=path,title=title,app=Path(path).name.lower())
            raise ValueError('应用尚未索引，请重新搜索')
        if kind=='窗口':
            key=(int(value[0]),int(value[1]))
            if not visible(key):
                raise ValueError('窗口已关闭，请重新搜索')
            app=exe_name(key[0])
            return dict(kind=kind,value=list(key),title=item.get('title') or app.removesuffix('.exe'),app=app)
        raise ValueError('未知类型')

    def add(self,item):
        with self._lock:
            try:
                if not self.is_open:
                    raise ValueError('已返回桌面')
                if self.required:
                    raise ValueError('专注时请通过搜索打开')
                item=self._normalize(item)
                t=self._find(item) or self._new(item)
                if item['kind']=='窗口':
                    t.update(key=tuple(item['value']),app=item['app'],path=executable(tuple(item['value'])))
                    return dict(ok=True,message='已添加到本次标签栏')
                t['pin']=True
                self._save_pins()
                return dict(ok=True,message='已固定，下次仍会保留')
            except Exception as e:
                return dict(ok=False,error=str(e))

    def launch(self,item):
        with self._lock:
            if not self.is_open:
                return dict(ok=False,error='已返回桌面')
            try:
                item=self._normalize(item)
                t=self._find(item)
                if not t and item['kind']=='窗口' and item['app'] in WECHAT:
                    t=next((v for v in self.tabs.values() if v['item']['kind']=='应用' and
                            v['item']['value'].casefold()==executable(tuple(item['value'])) and not visible(v['key'])),None)
                if not t:
                    t=self._new(item)
                if item['kind']=='窗口':
                    t.update(key=tuple(item['value']),app=item['app'],path=executable(tuple(item['value'])))
                return self.activate(t['id'], from_search=True)
            except Exception as exc:
                return dict(ok=False,error=str(exc))

    def activate(self,tid, *, from_search=False):
        with self._lock:
            t=self.tabs.get(tid)
            if not self.is_open or not t:
                return dict(ok=False,error='标签已移除')
            if self.required and not from_search and not (t['key'] or t['pending']):
                return dict(ok=False,error='请先搜索并打开')
            try:
                self._request+=1
                if visible(t['key']):
                    return self._reveal(t)
                item=t['item']
                if item['kind']=='窗口' and not t['watch']:
                    raise ValueError('该窗口已关闭，请重新搜索')
                path=find_browser() if item['kind']=='网站' else (t['path'] if item['kind']=='窗口' else item['value'])
                if not path:
                    raise ValueError('未找到可用应用')
                app=Path(path).name.lower()
                host=item.get('host','')
                if not self._allowed(app,host):
                    raise ValueError('当前访问方案不允许打开')
                if t['pending']:
                    t['pending']['request']=self._request
                    return dict(ok=True,pending=True,message='正在打开…')
                if host and any(other['host'] and other['pending'] for other in self.tabs.values()):
                    raise ValueError('请等上一个网页打开后再添加')
                old={k for k,_ in scan_windows()}
                t.update(path=path.casefold(),app=app,host=host)
                if app in WECHAT:
                    matches=[(k,a) for k,p,a in wechat_windows() if p==t['path']]
                    if matches:
                        t['key']=max(matches,key=lambda row:row[1])[0]
                        return self._reveal(t)
                    for k in old:
                        if executable(k)==t['path'] and g.IsIconic(k[0]):
                            t['key']=k
                            return self._reveal(t)
                t['pending']=dict(old=old,until=time.monotonic()+16,request=self._request)
                subprocess.Popen([path]+(['--app='+item['value']] if host else []),cwd=str(Path(path).parent))
                return dict(ok=True,pending=True,message='正在打开…')
            except Exception as exc:
                t['pending']=None
                if not t['pin'] and not visible(t['key']):
                    self.tabs.pop(tid,None)
                self.note=str(exc)
                return dict(ok=False,error=self.note)

    def _claim(self, key):
        if key not in self._original_pins:
            pins = [k for k in pinned_popups(key) if not self.raised.get(k) and k not in self._restoring]
            if pins:
                self._original_pins[key] = pins
        self.raised[key] = True

    def _raise(self,t,focus=False):
        key=t['key']
        if not visible(key):
            return False
        h=key[0]
        app=exe_name(h)
        if not self._allowed(app,t['host']):
            return False
        # A previous NOTOPMOST may still be queued. Its TOPMOST bit is ours,
        # even when this is the first activation in a new workspace.
        with self._lock:
            if not self.is_open or self._session is None or not visible(key):
                return False
            if app in BILIBILI and not t['host'] and key[1] not in self._bili_seen:
                # Never reveal old background windows just because the client opened.
                self._bili_seen[key[1]] = set(_player_windows(key))
            if key in self._restoring or key in self._unconfirmed:
                self._restoring.pop(key, None)
                if key in self._unconfirmed:
                    self._unconfirmed.remove(key)
                self.raised[key] = True
            elif not self.raised.get(key):
                if g.GetWindowLong(h, C.GWL_EXSTYLE) & C.WS_EX_TOPMOST:
                    self.raised[key] = False
                else:
                    self._claim(key)
            t['shown']=True
            if focus:
                self.selected=key
                self._remember(key)
                jump_window(key)
            g.SetWindowPos(h,-1,0,0,0,0,FLAGS)
        return True

    def click_tab(self, tid, session):
        """A shelf click toggles the active window. Search/AI always reveal."""
        with self._lock:
            if not self.is_open or self._session is not session:
                return dict(ok=False, error='专注桌面已关闭')
            tab = self.tabs.get(tid)
            key = tab and tab['key']
            if (not key or self.searching or key != self.selected or key not in self.raised
                    or not visible(key) or g.IsIconic(key[0])
                    or g.GetForegroundWindow() not in (key[0], self._get_hwnd(self.bar))):
                return self.activate(tid)
            if key in self._layout:
                return dict(ok=False, error='请先解锁布局，再收起窗口')
            if not g.IsWindowEnabled(key[0]):
                return self.activate(tid)
            if not ctypes.windll.user32.ShowWindowAsync(ctypes.c_void_p(key[0]), C.SW_SHOWMINNOACTIVE):
                return dict(ok=False, error='窗口暂时无法收起')
            self._request += 1
            tab['shown'] = False
            self._lower(key)
            if not self.raised:
                self.show_search()
            else:
                self.selected = next((k for k in self._recent if k in self.raised and visible(k)
                                      and not g.IsIconic(k[0])), None)
                if self.selected:
                    jump_window(self.selected)
            return dict(ok=True)

    def _reveal(self,t):
        key=t['key']
        if not visible(key) or not self._allowed(exe_name(key[0]),t['host']):
            self.note='当前访问方案不允许打开此窗口，请按域名搜索网站。'
            return dict(ok=False,error=self.note)
        for other in list(self.tabs.values()):
            if other is not t and other['key']==key:
                if other['pin'] and not t['pin']:
                    self.tabs.pop(t['id'],None)
                    t=other
                elif not other['pin']:
                    self.tabs.pop(other['id'],None)
        if self.searching:
            for other in self.tabs.values():
                if other is not t and other['shown'] and visible(other['key']) and (other['key'] in self._layout or not g.IsIconic(other['key'][0])):
                    self._raise(other)
        if t['app'] in WECHAT:
            t.pop('missing',None)
            t.pop('resume',None)
            rows=wechat_windows()
            t.update(watch=True,ignore={k for k,p,a in rows if k!=key},
                     area=next((a for k,p,a in rows if k==key),0))
        if self.app.ai_active and getattr(self.app,'_partner',None) and self.app._partner.states.get(key) in ('已回复','异常','请检查'):
            self.app._partner.states.pop(key,None)
        if not self._raise(t,True):
            return dict(ok=False,error='窗口不可用')
        self.searching=False
        self.note=''
        bh=self._get_hwnd(self.bar)
        if bh:
            g.SetWindowPos(bh,-1,0,0,0,0,FLAGS)
        return dict(ok=True)

    def _lower(self,key):
        with self._lock:
            if self.selected == key:
                self.selected = None
            owned = self.raised.pop(key, False)
            if key and key[1] in self._bili_seen and not any(k[1] == key[1] for k in self.raised):
                del self._bili_seen[key[1]]
                self._bili_front = None
            if not owned:
                return
            self._restoring[key] = (0, False)
            self._restore_step(key)
            if self._restoring and self._restorer is None:
                # One short-lived worker per batch. Do not block the UI on
                # another process or lose the last check on normal app exit.
                self._restorer = threading.Thread(target=self._finish_restores,
                                                  name='ZiluRestore', daemon=False)
                try:
                    self._restorer.start()
                except RuntimeError:
                    # Interpreter shutdown can prevent new threads. Still send
                    # the first NOTOPMOST to every remaining window in close().
                    self._restorer = None
                    self._unconfirmed.extend(self._restoring)
                    self._restoring.clear()

    def _restore_step(self, key):
        """Under _lock. Always post once, even if the raise is also pending."""
        attempts, posted = self._restoring.pop(key)
        h = key[0]
        try:
            if identify(h) != key:
                self._original_pins.pop(key, None)
                return
            if posted and not (g.GetWindowLong(h, -20) & 8):
                # Only undo a side effect of our own release, after Windows
                # processed it. Never normalize an entire process or desktop.
                for child in reversed(self._original_pins.get(key, ())):
                    if (owned_by(child, key) and child not in self._restoring and
                            not g.GetWindowLong(child[0], C.GWL_EXSTYLE) & C.WS_EX_TOPMOST):
                        g.SetWindowPos(child[0], C.HWND_TOPMOST, 0, 0, 0, 0, FLAGS)
                self._original_pins.pop(key, None)
                return
            if attempts < RESTORE_CHECKS:
                g.SetWindowPos(h, -2, 0, 0, 0, 0, FLAGS)
                posted = True
        except Exception:
            # A transient Win32 failure must not discard ownership.
            pass
        if attempts < RESTORE_CHECKS:
            self._restoring[key] = (attempts + 1, posted)
        else:
            self._unconfirmed.append(key)
            self.note = '部分窗口未能确认取消置顶'

    def _finish_restores(self):
        while True:
            time.sleep(.1)
            with self._lock:
                for key in list(self._restoring):
                    self._restore_step(key)
                if not self._restoring:
                    self._restorer = None
                    return

    def remove(self,tid):
        with self._lock:
            t=self.tabs.pop(tid,None)
            if t:
                self._layout.discard(t['key'])
                self._lower(t['key'])
                if t['pin'] and not self.required:
                    self._save_pins()
                if not self.raised and not self.searching:
                    self.show_search()
            return dict(ok=True)

    def show_search(self):
        with self._lock:
            if not self.is_open or self._session is None:
                return
            self._request+=1
            self.searching=True
            self.note=''
            self.reset+=1
            for key in list(self.raised):
                self._lower(key)
            h=self._get_hwnd(self.primary)
            if h:
                try:
                    g.SetWindowPos(h,-1,0,0,0,0,FLAGS)
                    g.SetForegroundWindow(h)
                except Exception:
                    pass

    def _remember(self,key):
        self._recent=[key]+[k for k in self._recent if k!=key][:24]

    def recent(self):
        with self._lock:
            return [k for k in self._recent if k in self.raised]

    def _follow(self,t,rows):
        old=t['key']
        current=visible(old)
        if current:
            t.pop('missing',None)
        elif time.monotonic()-t.setdefault('missing',time.monotonic())>2:
            self._lower(old)
            if not self.raised and not self.searching:
                self.show_search()
                t['resume']=self._request
                t['gap']=time.monotonic()
            if time.monotonic()-t['missing']>120:
                t['watch']=False
                return
        candidates=[(k,a) for k,p,a in rows if p and p==t['path'] and k!=old and k not in t['ignore']
                    and not any(v['key']==k for v in self.tabs.values())]
        if not candidates:
            return
        key,area=max(candidates,key=lambda pair:pair[1])
        if current and (area<1.55*t['area'] or t['area']>430000*self.scale**2):
            return
        if not self._allowed(exe_name(key[0])):
            return
        active=self.selected==old
        self._layout.discard(old)
        self._lower(old)
        t.update(key=key,area=area,ignore={k for k,p,a in rows if k!=key})
        t.pop('missing',None)
        if t.pop('resume',None)==self._request and self.searching:
            if time.monotonic()-t.get('gap',0)<8:
                self._reveal(t)
            else:
                self.note='微信已就绪，点击微信标签打开'
        elif t['shown'] and not self.searching:
            self._raise(t,active)
            self._remember(key)

    def _pending(self,t,opened,rows):
        p=t['pending']
        if time.monotonic()>p['until']:
            t['pending']=None
            self.note='未找到窗口，点标签重试或搜索已打开的窗口'
            return
        candidates=opened if t['app'] not in WECHAT else [(k,t['app']) for k,path,a in rows if path==t['path']]
        for key,name in candidates:
            if t['app']!=name and not (t['app']=='calc.exe' and name in ('calculatorapp.exe','calculator.exe')):
                continue
            if key in p['old'] and (t['host'] or key[0]!=g.GetForegroundWindow()):
                continue
            # A tray notification can arrive before the requested document.
            # Never adopt that popup as the search result just by process name.
            try:
                style = g.GetWindowLong(key[0], C.GWL_EXSTYLE)
                if style & (C.WS_EX_NOACTIVATE | C.WS_EX_TOOLWINDOW):
                    continue
            except g.error:
                continue
            # Windows forwards these launchers to packaged applications.
            if t['app'] not in ('calc.exe', 'notepad.exe') and executable(key) != t['path']:
                continue
            if not self._allowed(name,t['host']):
                continue
            if any(v['key']==key for v in self.tabs.values() if v is not t):
                continue
            t.update(key=key,pending=None,app=name)
            if name in WECHAT:
                t.update(watch=True,area=next((a for k,path,a in rows if k==key),0),
                         ignore={k for k,path,a in rows if k!=key})
            if p['request']==self._request:
                self._reveal(t)
            return

    def _bili_source(self, pid):
        return next((k for k in self.raised if k[1] == pid and identify(k[0]) == k), None)

    def _follow_players(self):
        # The player is an independent top-level window, often without a
        # caption or an owner. Never switch focus away from another program.
        fg = g.GetForegroundWindow()
        front = identify(fg)
        previous, self._bili_front = self._bili_front, front
        if not front or front[1] not in self._bili_seen:
            return
        pid = front[1]
        source = self._bili_source(pid)
        if not source:
            return
        current = _player_windows(source)
        seen = self._bili_seen[pid]
        self._bili_seen[pid] = set(current)
        # A client may reuse a player it already had in the background.
        switched = previous in self.raised and previous[1] == pid and previous != front
        # Raise the foreground player last if multiple windows appeared.
        for h in sorted(reversed(current), key=lambda hwnd: hwnd == fg):
            key = (h, pid)
            if key in self.raised or (h in seen and not (h == fg and switched)):
                continue
            app = exe_name(h)
            if app not in BILIBILI or not self._allowed(app):
                continue
            tab = next((t for t in self.tabs.values() if t['key'] == key), None)
            if tab is None:
                tab = self._new(dict(kind='窗口', title='B 站视频', value=list(key), app=app))
                tab.update(key=key, app=app, player=True)
            if not self._raise(tab, focus=False) and tab.get('player'):
                self.tabs.pop(tab['id'], None)

    def _tick(self):
        # Adopt the player before processing a simultaneous main-window minimize.
        if self._bili_seen and not self.searching:
            self._follow_players()
        tabs=list(self.tabs.values())
        rows=wechat_windows() if any(t['watch'] or (t['pending'] and t['app'] in WECHAT) for t in tabs) else []
        opened=scan_windows() if any(t['pending'] and t['app'] not in WECHAT for t in tabs) else []
        for t in tabs:
            if t['pending']:
                self._pending(t,opened,rows)
            elif t['watch']:
                self._follow(t,rows)
            key=t['key']
            if t.get('player') and not visible(key):
                self._layout.discard(key)
                self._lower(key)
                self.tabs.pop(t['id'], None)
                continue
            if key in self._layout and (not visible(key) or not self._allowed(exe_name(key[0]),t['host'])):
                self._layout.discard(key)
            if key and key in self.raised:
                if not visible(key):
                    if not t['watch']:
                        self._lower(key)
                    continue
                if (g.IsIconic(key[0]) and key not in self._layout) or not self._allowed(exe_name(key[0]),t['host']):
                    self._lower(key)
                    t['shown']=False
        if not self.searching:
            fg=g.GetForegroundWindow()
            self.selected=next((k for k in self.raised if k[0]==fg),self.selected)
            if self.selected and self.selected[0]==fg and self._recent[:1]!=[self.selected]:
                self._remember(self.selected)
            if not self.raised:
                self.show_search()

    def _watch(self,token):
        with PopupSignals() as signals:
            self._watch_desktop(token, signals)

    def _watch_desktop(self, token, signals):
        next_housekeeping = 0
        dirty = False
        next_repair = 0
        while self._session is token:
            with self._lock:
                if self._session is not token:
                    return
                now = time.monotonic()
                regular = now >= next_housekeeping
                if regular or (dirty and now >= next_repair):
                    if regular:
                        next_housekeeping = now + .28
                    dirty = False
                    next_repair = now + .025
                    actions = (self._fit, self._tick, self._stack) if regular else (self._tick, self._stack)
                    for fn in actions:
                        try:
                            fn()
                        except Exception:
                            self.note='窗口已变化，可点标签重试'
                active = bool(self._layout.keys) and not self.searching
                if active:
                    try:
                        if self._layout.repair(self.raised):
                            self.note='部分窗口已关闭或无法复位，已解除对应锁定'
                    except Exception:
                        self._layout.clear()
                        self.note='布局已解锁，请重新摆放窗口'
            deadline = min(next_housekeeping, next_repair) if dirty else next_housekeeping
            delay = max(.001, deadline - time.monotonic())
            dirty = signals.wait(min(delay, .035) if active else delay) or dirty

    def locked_windows(self):
        with self._lock:
            return self._layout.keys

    def _lock_candidates(self):
        if not self.is_open or self.searching:
            return []
        shown = {}
        for tab in self.tabs.values():
            key = tab['key']
            if not tab['shown'] or key not in self.raised or not visible(key):
                continue
            h = key[0]
            if not g.IsIconic(h) and self._allowed(exe_name(h), tab['host']):
                shown[h] = key
        if not shown:
            return []
        # Only the current desktop's exposed shelf windows, not every running app.
        order = []
        def collect(h, _):
            if h in shown:
                order.append((shown[h], window_bounds(h)))
        g.EnumWindows(collect, None)
        return exposed_windows(order, self.rects)

    def set_layout_lock(self, enabled, session):
        with self._lock:
            if not self.is_open or session is not self._session:
                return dict(ok=False,error='已返回桌面')
            if not enabled:
                self._layout.clear()
                return dict(ok=True,message='已解锁，可调整窗口')
            if not self._layout.keys:
                try:
                    self._layout.capture(self._lock_candidates())
                except Exception:
                    return dict(ok=False,error='窗口已变化，请重试')
            count = len(self._layout.keys)
            if not count:
                return dict(ok=False,error='先打开并摆好窗口')
            return dict(ok=True,message=f'已锁定 {count} 个窗口')

    def _raise_layout(self, exclude=()):
        by_key = {t['key']:t for t in self.tabs.values() if t['key']}
        for key in reversed(self._layout.keys):
            if key in exclude:
                continue
            tab = by_key.get(key)
            if not tab or not self._raise(tab):
                self._layout.discard(key)

    def recall_layout(self, session):
        with self._lock:
            if not self.is_open or session is not self._session:
                return dict(ok=False,error='已返回桌面')
            if not self._layout.keys:
                return dict(ok=False,error='请先锁定布局')
            # A still-opening search result must not cover the recalled windows.
            self._request += 1
            self._raise_layout()
            self._layout.repair(self.raised)
            group = self._layout.keys
            if not group:
                return dict(ok=False,error='原窗口已关闭或不再可用')
            # Keep temporary tabs available, but hide them even in gaps between
            # study windows. Searching again must not re-show them implicitly.
            for tab in self.tabs.values():
                if tab['key'] not in group:
                    tab['shown'] = False
                    self._lower(tab['key'])
            self.searching = False
            self.note = ''
            self.selected = group[0]
            self._remember(self.selected)
            jump_window(self.selected)
            self._stack()
            return dict(ok=True)

    def requested(self,h,app):
        if not self.is_open:
            return False
        key=identify(h)
        with self._lock:
            if key in self.raised:
                return True
            if app in BILIBILI and key and key[1] in self._bili_seen and not self.searching:
                # Quiet mode can observe a click-opened video before the next tick.
                source = self._bili_source(key[1])
                fg = identify(g.GetForegroundWindow())
                return bool(source and fg and fg[1] == key[1] and self._allowed(app)
                            and _player_candidate(h, key[1], g.GetClassName(source[0])))
            if app in WECHAT and any(t['app']==app and (t['pending'] or t['watch']) for t in self.tabs.values()):
                return any(k==key and any(t['path']==p for t in self.tabs.values()) for k,p,a in wechat_windows())
            return False

    def return_context(self):
        with self._lock:
            return self._session, self._layout.keys

    def return_to(self, ai, dest, context):
        with self._lock:
            # Domain detection can outlive the session or the captured layout.
            if (not self.is_open or self._session is None or context != self.return_context()
                    or g.GetForegroundWindow() != ai[0]):
                return False
            if self.searching or ai not in self.raised:
                return False
            if dest in self._layout:
                self._raise_layout(exclude=(ai,dest))
            target=next((t for t in self.tabs.values() if t['key']==dest),None)
            if not target or not self._reveal(target)['ok']:
                return False
            # An AI explicitly hidden by the user's auto-return rule should
            # stay on the shelf instead of popping back up with the study group.
            self._layout.discard(ai)
            self._lower(ai)
            for t in self.tabs.values():
                if t['key']==ai:
                    t['shown']=False
            return True

    def shelf(self):
        with self._lock:
            tabs=[]
            for t in self.tabs.values():
                if self.required and not (t['key'] or t['pending']):
                    continue
                item=t['item']
                tabs.append(dict(id=t['id'],title=item['title'],kind=item['kind'],pin=t['pin'],
                    active=bool(t['key'] and self.selected==t['key']),opened=bool(visible(t['key'])),
                    locked=t['key'] in self._layout,pending=bool(t['pending'])))
            partner=getattr(self.app,'_partner',None)
            if self.app.ai_active and partner:
                for t in tabs:
                    key=self.tabs[t['id']]['key']
                    if key:
                        t['status']=partner.states.get(key,'')
                        t['progress']=partner.progress(key)
            message=''
            if self.app.ai_active and partner:
                text,until=partner.message
                if time.monotonic()<until:message=text
            labels=[t['title'] for t in tabs]
            for i,t in enumerate(tabs):
                if labels.count(t['title'])>1:
                    t['title']+=' · '+str(labels[:i+1].count(t['title']))
            count = len(self._layout.keys)
            try:
                lockable = 0 if count else len(self._lock_candidates())
            except Exception:
                lockable = 0
            return dict(tabs=tabs,message=message,required=self.required,ai=self.app.ai_active,searching=self.searching,note=self.note,
                        systemStatus=self._status.view() if self._status else None,
                        locked=bool(count),lockCount=count,lockable=lockable)

    def clock_state(self):
        now=time.localtime()
        countdown=''
        if self.app.running and self.app.until:
            left=max(0,int(self.app.until-time.time()+.99))
            countdown=f'{left//60:02d}:{left%60:02d}'
        return dict(required=self.required,time=time.strftime('%H:%M',now),date=time.strftime('%m月%d日',now),
            weekday='周'+'一二三四五六日'[now.tm_wday],countdown=countdown,running=self.app.running,
            ai=self.app.ai_active,searching=self.searching,reset=self.reset,
            policy=self.app.manual_policy if self.app.running else ('计划中' if self.app.armed else '安静搜索'))

    def close(self, *, session=None):
        with self._lock:
            if session is not None and self._session is not session:
                return
            self._session=None
            if self._status:
                self._status.stop.set()
                self._status = None
            self._layout.clear()
            self.required=False
            self.selected=None
            self.is_open=False
            for key in list(self.raised):
                self._lower(key)
            self.tabs.clear()
            self._bili_seen.clear()
            self._recent.clear()
            wins=[self.bar,*self.secondaries,self.primary]
            self.bar=self.primary=None
            self.secondaries=[]
        for win in wins:
            if win:
                try:
                    win.destroy()
                except Exception:
                    pass


class CurtainAPI:
    def __init__(self,ctrl):
        self._ctrl=ctrl
        self._session=ctrl._session

    def ai_active(self):
        return self._ctrl.app.ai_active

    def toggle_ai(self):
        res=self._ctrl.app.toggle_ai_watch()
        return dict(active=self._ctrl.app.ai_active,error=res.get('error',''))

    def search(self,query):
        return self._ctrl.search(query)

    def launch(self,item):
        return self._ctrl.launch(item)

    def typing(self):
        with self._ctrl._lock:
            self._ctrl._request+=1
            return True

    def add(self,item):
        return self._ctrl.add(item)

    def close(self):
        return self._ctrl.app._request_desktop_close(self._session)

    def show_search(self):
        with self._ctrl._lock:
            if self._ctrl._session is not self._session:
                return dict(ok=False)
            self._ctrl.show_search()
            return dict(ok=True)

    def clock_state(self):
        return self._ctrl.clock_state()


class BarAPI(CurtainAPI):
    def quick_settings(self, kind):
        def current():
            return self._ctrl.is_open and self._session is self._ctrl._session
        if kind in ('network', 'volume') and current():
            self._ctrl._quick_until = time.monotonic() + 3
        return dict(ok=quick_settings(kind, current))

    def set_layout_lock(self, enabled):
        return self._ctrl.set_layout_lock(enabled, self._session)

    def recall_layout(self):
        return self._ctrl.recall_layout(self._session)

    def search(self):
        return self.show_search()

    def shelf(self):
        return self._ctrl.shelf()

    def activate(self,tid):
        return self._ctrl.click_tab(tid, self._session)

    def remove(self,tid):
        return self._ctrl.remove(tid)
