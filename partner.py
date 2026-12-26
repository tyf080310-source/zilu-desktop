"""Opt-in button state observer. No chat content or message database access."""
import threading,time,subprocess
import win32gui as gui
from backend import focus_core as core
from pathlib import Path

GUARDS=dict(avoid_wait=False,read_limit=False,ask_limit=False,
            emergency_seconds=8,read_minutes=3,ask_count=3,ask_gap=10)
LIMITS=dict(emergency_seconds=60,read_minutes=120,ask_count=99,ask_gap=120)


class GuardSession:
    """Volatile per-window timers. Stopping the observer drops all counters."""
    def __init__(self,api):
        self.api=api
        self.read={}
        self.last_read=None
        self.questions={}
        self.retry={}
        self.previous=None

    def opt(self,key):
        return self.api.cfg.get(key,GUARDS[key])

    def forget(self,key):
        self.read.pop(key,None)
        self.retry.pop(key,None)
        self.questions.pop(key,None)

    def sent(self,key,now):
        self.read.pop(key,None)
        self.retry.pop(key,None)
        if not self.opt('ask_limit'):
            return False
        count,stamp=self.questions.get(key,(0,now))
        if now-stamp>=60*self.opt('ask_gap'):
            count=0
        count+=1
        reached=count>=self.opt('ask_count')
        self.questions[key]=(0 if reached else count,now)
        return reached

    def completed(self,key,name):
        self.retry.pop(key,None)
        if self.opt('read_limit'):
            self.read[key]=[name,0.0]

    def reading(self,key,name,now):
        prev=self.last_read
        self.last_read=None
        if not self.opt('read_limit'):
            self.read.clear()
        if key not in self.read:
            return False
        record=self.read[key]
        if record[0]!=name:
            self.read.pop(key,None)
            return False
        if prev and prev[0]==key:
            record[1]+=max(0,min(3,now-prev[1]))
        self.last_read=(key,now)
        if record[1]>=60*self.opt('read_minutes'):
            self.read.pop(key)
            return True
        return False

    def block_entry(self,key,now):
        if not self.opt('avoid_wait') or self.previous==key:
            return False
        if self.retry.pop(key,0)>now:
            return False
        self.retry[key]=now+self.opt('emergency_seconds')
        return True


def detect(h):
    tool=Path(__file__).with_name('ReplyState.exe')

    if tool:
        try:
            fields=subprocess.run([str(tool),str(h)],text=True,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=2.5).stdout.split()
            return fields[0],int(fields[1])
        except Exception:pass
    return 'unknown',-1

class OutputWatch:
    def __init__(self,metric,now):
        self.metric=metric
        self.since=self.sample=now
        self.warned=False

    def observe(self,state,metric,now,limit):
        # A missing sample or suspend gap cannot establish continuous silence.
        gap=now-self.sample
        self.sample=now
        if state!='busy' or metric<0:
            self.since=now
            return None
        if metric!=self.metric:
            self.metric=metric
            self.since=now
            if self.warned:
                self.warned=False
                return 'resume'
        if gap>12:
            self.since=now
        if not self.warned and now-self.since>=limit:
            self.warned=True
            return 'warn'
        return None


class Partner:
    def __init__(self,api):
        self.api=api
        self.status='未启动'
        self.stop_event=threading.Event()
        self.states={}
        self.verified={}
        self.rules=None
        self.message=('',0)
    def stop(self):
        self.stop_event.set()
        self.states.clear()
        self.message=('',0)
        self.verified={}
        self.rules=None
        self.api.ai_active=False
        self.status='未启动'
    def start(self):
        if not any(x['enabled'] for x in self.api.cfg['ai_targets']):return '请先选择要关注的 AI'
        if not Path(__file__).with_name('ReplyState.exe').exists():return '未找到 AI 状态检测组件'
        self.stop_event=threading.Event()
        self.api.ai_active=True
        self.status='已启动，等待提问'
        threading.Thread(target=self.watch,args=(self.stop_event,),daemon=True).start()
    def target(self,h):
        name=core.exe_name(h).lower()
        if not name:return ''
        web=name in core.BROWSERS
        targets=[x for x in self.api.cfg['ai_targets'] if x['enabled'] and (x['kind']=='网页')==web]
        if not targets:return ''
        base=name.removesuffix('.exe').replace(' ','')
        host=core.query_domain(h).lower().strip('.') if web else ''
        for item in targets:
            label=item['name'].lower().replace('网页版','').replace(' ','')
            if web:
                site={'chatgpt':'chatgpt.com','gemini':'gemini.google.com','deepseek':'deepseek.com'}.get(label,label)
                if core.match(host,site) or ('.' not in site and site in host.split('.')):return item['name']
            elif base==label or base in (label+'-desktop',label+'desktop',label+'agent',label+'-agent'):
                return item['name']
        return ''
    def _return(self,key,last,last_inside):
        curtain=self.api._curtain
        context = curtain.return_context()
        session, group = context
        courses = [target for target in group if target != key]
        if session is not None:
            candidates=([last] if last_inside else [])+curtain.recent()+courses
        else:
            candidates=([last] if not last_inside else [])
        if not any(candidates):self.status='请先点一下学习窗口'
        for dest in dict.fromkeys(candidates):
            if not dest or dest==key or (courses and dest not in courses):
                continue
            if core.identify(dest[0])!=dest or not gui.IsWindowVisible(dest[0]) or self.target(dest[0]):
                continue
            if not self.api.ai_active or gui.GetForegroundWindow()!=key[0]:
                return
            if not curtain.return_to(key, dest, context):
                if context != curtain.return_context():
                    return False
                continue
            for _ in range(8):
                if gui.GetForegroundWindow()==dest[0]:
                    self.verified[key]=dest
                    return True
                time.sleep(.035)
            self.status='未能切回，请先点一下学习窗口'
            return False
        return False

    def notice(self,text):
        self.status=text
        self.message=(text,time.monotonic()+5)

    def progress(self,key):
        rules=self.rules
        if not rules or not rules.opt('read_limit'):return None
        record=rules.read.get(key)
        if not record:return None
        return max(0,round(100*(1-record[1]/(60*rules.opt('read_minutes'))),2))

    def watch(self,stop):
        last=None;last_inside=False
        waiting={}
        rules=self.rules=GuardSession(self.api)
        baseline=set()
        while not stop.wait(.28):
            try:
                fg=gui.GetForegroundWindow()
                key=core.identify(fg)
                now=time.monotonic()
                if not rules.opt('ask_limit'):rules.questions.clear()
                if not rules.opt('avoid_wait'):rules.retry.clear()
                name=self.target(fg) if key else ''
                if not key or key in waiting or not name:
                    rules.last_read=None
                if not rules.opt('read_limit'):rules.read.clear()
                if key and key not in waiting:
                    if name:
                        state,n=detect(fg)
                        if stop.is_set():return
                        if state=='ready':baseline.add(key)
                        if state=='busy' and key in baseline and gui.GetForegroundWindow()==fg:
                            baseline.discard(key)
                            self.verified.pop(key,None)
                            waiting[key]=[name,OutputWatch(n,time.monotonic()),0]
                            rules.previous=key
                            self.status=name+' 正在回答'
                            self.states[key]='回答中'
                            remind=rules.sent(key,now)
                            if self.api.cfg.get('ai_return',True) or rules.opt('avoid_wait'):
                                self._return(key,last,last_inside)
                            if remind:
                                self.notice(f"已连续提问 {rules.opt('ask_count')} 次，先动手试一试")
                        elif state=='ready' and gui.GetForegroundWindow()==fg and rules.reading(key,name,now):
                            moved=self._return(key,last,last_inside)
                            self.notice('阅读时间到，已返回学习窗口' if moved else '阅读时间到，请回到学习窗口')
                        elif state!='ready':
                            rules.last_read=None
                    elif core.exe_name(fg) not in core.SAFE and gui.GetWindowTextLength(fg) and not gui.GetWindow(fg,4):
                        curtain=self.api._curtain
                        group=curtain.locked_windows()
                        if not curtain.is_open or (key in curtain.raised and (not group or key in group)):
                            last=key;last_inside=curtain.is_open
                for old in list(rules.read):
                    if core.identify(old[0])!=old or (old==key and name!=rules.read[old][0]):
                        rules.forget(old)
                for k,t in list(waiting.items()):
                    if stop.is_set():return
                    if core.identify(k[0])!=k:
                        rules.forget(k)
                        self.states.pop(k,None)
                        waiting.pop(k);self.status='目标窗口已关闭';continue
                    if core.exe_name(k[0]) in core.BROWSERS and self.target(k[0])!=t[0]:
                        rules.forget(k)
                        self.states.pop(k,None)
                        waiting.pop(k);self.status='AI 页面已切换，停止跟踪本次回复';continue
                    if not any(x['enabled'] and x['name']==t[0] for x in self.api.cfg['ai_targets']):
                        self.states.pop(k,None)
                        waiting.pop(k);continue
                    state,n=detect(k[0])
                    if stop.is_set():return
                    change=t[1].observe(state,n,time.monotonic(),60*self.api.ai_limit_minutes)
                    if change=='resume':
                        self.states[k]='回答中'
                        self.status=t[0]+' 已恢复输出'
                    elif change=='warn':
                        self.states[k]='请检查'
                        self.status=f'{t[0]} 已有 {self.api.ai_limit_minutes} 分钟未检测到新输出'
                    t[2]=t[2]+1 if state=='ready' else 0
                    if t[2]>=2 or state=='error':
                        waiting.pop(k)
                        if state=='ready':
                            baseline.add(k)
                            rules.completed(k,t[0])
                        if state=='ready' and not self.api.cfg.get('ai_notify',True):
                            self.states.pop(k,None)
                        else:
                            self.states[k]='已回复' if state=='ready' else '异常'
                        self.status=t[0]+(' 已回复' if state=='ready' else ' 连接异常')
                    elif state=='busy' and k==key and not t[1].warned and rules.block_entry(k,now):
                        if self._return(k,last,last_inside):
                            rules.retry[k]=time.monotonic()+rules.opt('emergency_seconds')
                            self.notice(f"仍在回答，{rules.opt('emergency_seconds')} 秒内再打开可紧急查看")
                        else:
                            rules.retry.pop(k,None)
                rules.previous=key
            except Exception:
                if not stop.is_set():self.status='窗口暂时不可识别，正在重试'
