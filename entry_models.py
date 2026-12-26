"""Independent, reusable policies for countdown and scheduled sessions."""
from datetime import datetime
import ctypes
import threading
import re
from backend import focus_core as core
from backend.plans_core import matches

def migrate(c):
    if c.get('pair_version'):return
    profiles=c.setdefault('profiles',{})
    aliases={}
    for old,key,label in [('白名单','allowed_apps','学习工具'),('屏蔽名单','deny','减少干扰')]:
        if not c.get(key):
            aliases[old]='只计时'
            continue
        name=label
        i=2
        while name in profiles:
            name=label+str(i);i+=1
        profiles[name]=dict(kind=old,items=list(c[key]))
        aliases[old]=name
    def mapped(name):
        return aliases.get(name,name)
    c['plan_mode']=mapped(c.get('plan_mode','只计时'))
    c['manual_policy']=mapped(c.get('manual_policy','只计时'))
    for v in c['schedules']:
        old=v.get('method','跟随计划')
        v['method']=c['plan_mode'] if old=='跟随计划' else mapped(old)
        v.setdefault('quiet','')
    c['quiet_profiles']={}
    if c.get('mute') or c.get('pop'):
        c['quiet_profiles']['日常免打扰']={'mute':list(c['mute']),'pop':list(c['pop'])}
    c['countdowns']=[dict(name='日常专注',minutes=int(c.get('minutes',45)),method=c['manual_policy'],quiet='')]
    c['pair_version']=1

def should_quiet(p,host):
    mode=p.get('siteMode','off')
    if mode not in ('allow','deny') or not host:return False
    hit=any(core.match(host,x) for x in p.get('sites',[]))
    return hit if mode=='deny' else not hit

def web_origin(value):
    origin=re.search(r'https?://([^/:?#\s]+)',value,re.I)
    if not origin:return ''
    try:return core.domain(origin[1])
    except ValueError:return ''

class Quiet:
    def __init__(self):
        self.lock=threading.Lock()
        self.web_key=None;self.web_ids=set()
        self.muted=set();self.pop=set();self.seen=set();self.warning=''
        self.closed=False
        if core.JOURNAL.exists():
            if core.notify_change():self.warning='部分通知未恢复，请检查系统通知设置'
    def update(self,api):
        with self.lock:
            if self.closed:return
            c=api.cfg
            now=datetime.now()
            picks=[api._quiet_name] if api.running else []
            if api.armed:picks.extend(x.get('quiet','') for x in c['schedules'] if matches(x,now))
            profiles=[c['quiet_profiles'].get(k,{}) for k in picks]
            muted={x for p in profiles for x in p.get('mute',[])}
            pop={x for p in profiles for x in p.get('pop',[])}
            web=[p for p in profiles if p.get('siteMode') in ('allow','deny')]
            key=tuple((p['siteMode'],tuple(p['sites'])) for p in web)
            if key!=self.web_key:
                self.web_ids=set()
                if web:
                    for appid in core.notifications():
                        origin=web_origin(appid)
                        if origin and any(should_quiet(p,origin) for p in web):self.web_ids.add(appid)
                self.web_key=key
                self.seen=core.windows() if web else self.seen
            muted.update(self.web_ids)
            if muted!=self.muted:
                failures=core.notify_change() if self.muted else []
                if muted:failures+=core.notify_change(sorted(muted))
                self.warning='部分应用的通知设置未生效或未恢复' if failures else ''
                self.muted=muted
            if pop or web:
                current=core.windows()
                if pop==self.pop:
                    for h in current-self.seen:
                        try:
                            if not core.popup(h):continue
                            app=core.proc(h)
                            block=app in pop
                            if web and app in core.BROWSERS:
                                try:host=core.domain(core.query_domain(h))
                                except ValueError:host=''
                                if host:block=any(should_quiet(p,host) for p in web)
                            if block and api._curtain.requested(h,app):
                                continue
                            if block and core.proc(h)==app:
                                ctypes.windll.user32.ShowWindowAsync(h,6)
                        except Exception:continue
                self.seen=current
            self.pop=pop
    def close(self):
        with self.lock:
            self.closed=True
            if core.JOURNAL.exists():core.notify_change()

class Entries:
    def _entries(self):
        return self.cfg['schedules']+self.cfg['countdowns']
    def _check_pair(self,p):
        return (p.get('method','只计时')=='只计时' or p.get('method') in self.cfg['profiles']) and (not p.get('quiet') or p['quiet'] in self.cfg['quiet_profiles'])
    def _done(self):
        self.save_cfg()
        return dict(ok=True,state=self.get_state(),message='已保存')
    def _save_named(self,field,name,old,value):
        if self.running or self.armed:return dict(ok=False,error='请先停止正在运行的专注和计划')
        name=name.strip()
        if not 1<=len(name)<=12 or name in ['只计时','跟随计划','白名单','黑名单','屏蔽名单','不限制','关闭','不启用','单项限时']:
            return dict(ok=False,error='请换一个 1–12 字的方案名')
        key='profiles' if field=='method' else 'quiet_profiles'
        store=self.cfg[key]
        if name!=old and name in store:return dict(ok=False,error='方案名已存在')
        if old and old not in store:return dict(ok=False,error='原方案不存在')
        if old and old!=name:
            del store[old]
            for row in self._entries():
                if row.get(field)==old:row[field]=name
            if field=='method':
                for k in ('plan_mode','manual_policy'):
                    if self.cfg.get(k)==old:self.cfg[k]=name
                if self.manual_policy==old:self.manual_policy=name
        store[name]=value
        res=self._done();res['name']=name
        return res
    def save_profile(self,name,kind,items,original_name=None):
        if kind not in ('白名单','屏蔽名单'):return dict(ok=False,error='请选择限制方式')
        cleaned=sorted({x.strip().lower() for x in items if x.strip()})
        if not cleaned:return dict(ok=False,error='请选择程序或网站')
        return self._save_named('method',name,original_name,dict(kind=kind,items=cleaned))
    def save_quiet(self,name,mute,pop,original_name=None,site_mode='off',sites=None):
        if site_mode not in ('off','allow','deny'):return dict(ok=False,error='请选择网页模式')
        try:domains=sorted({core.domain(x) for x in (sites or [])})
        except ValueError:return dict(ok=False,error='请输入正确域名')
        if site_mode!='off' and not domains:return dict(ok=False,error='请先选择网站')
        if not mute and not pop and site_mode=='off':return dict(ok=False,error='请选择应用或网站')
        return self._save_named('quiet',name,original_name,dict(mute=sorted(set(mute)),pop=sorted(set(pop)),siteMode=site_mode,sites=domains))
    def delete_profile(self,name,quiet=False):
        if self.running or self.armed:return dict(ok=False,error='请先停止专注和计划')
        if any(r.get('quiet' if quiet else 'method')==name for r in self._entries()):
            return dict(ok=False,error='该方案正在使用，请先到对应条目更换')
        self.cfg['quiet_profiles' if quiet else 'profiles'].pop(name,None)
        if not quiet:
            if self.cfg['plan_mode']==name:self.cfg['plan_mode']='只计时'
            if self.manual_policy==name:self.cfg['manual_policy']=self.manual_policy='只计时'
        return self._done()
    def save_countdown(self,p):
        if self.running:return dict(ok=False,error='请先结束倒计时')
        if not self._check_pair(p):return dict(ok=False,error='方案已改变，请重新选择')
        m=int(p['minutes'])
        if not 0<=m<=1440:return dict(ok=False,error='最长 24 小时')
        item=dict(name=p['name'].strip()[:16] or '专注',minutes=m,method=p['method'],quiet=p.get('quiet',''))
        rows=self.cfg['countdowns']
        if p.get('index') is None:rows.append(item)
        else:rows[int(p['index'])]=item
        return self._done()
    def delete_countdown(self,index):
        if self.running:return dict(ok=False,error='请先结束倒计时')
        self.cfg['countdowns'].pop(int(index))
        return self._done()
    def start_countdown(self,index,password=None):
        if self.running:return dict(ok=False,error='已有倒计时在运行')
        if not self._verify_pwd(password):return dict(ok=False,needPwd=True,error='密码不正确')
        row=self.cfg['countdowns'][int(index)]
        if not self._check_pair(row):return dict(ok=False,error='方案不存在，请重新选择')
        self._active_index=int(index)
        self._quiet_name=row['quiet']
        self.duration_minutes=row['minutes']
        self.manual_policy=row['method']
        return self.toggle_focus(password)
