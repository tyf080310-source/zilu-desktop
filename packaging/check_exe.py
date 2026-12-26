"""Exercise the packaged UI only in a temporary, non-interactive Windows desktop.

Run before deploying. Does not call focus, scheduling, startup, or lock controls.
"""
import ctypes as c
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time
import uuid
import psutil
import pywintypes
import win32con as con
import win32event
import win32gui as gui
import win32process as wp
import win32service

def ensure_no_instance(exe):
    # The app mutex is session-wide, even when the test desktop is separate.
    # Check renamed binaries too, and never send anything to an existing instance.
    names = {'自律.exe', Path(exe).name.casefold()}
    if any((proc.info['name'] or '').casefold() in names for proc in psutil.process_iter(['name'])):
        sys.exit('已有自律 EXE 实例，跳过隔离测试。')
    try:
        mutex = win32event.OpenMutex(con.SYNCHRONIZE, False, r'Local\Zilu.App.1')
    except pywintypes.error as exc:
        if exc.winerror == 2:  # ERROR_FILE_NOT_FOUND
            return
        sys.exit('无法确认自律单实例状态，跳过隔离测试。')
    mutex.Close()
    sys.exit('已有自律 EXE 实例，跳过隔离测试。')

def wait(fn, timeout=12):
    limit=time.monotonic()+timeout
    while time.monotonic()<limit:
        value=fn()
        if value:
            return value
        time.sleep(.12)
    raise AssertionError('Timeout: '+str(fn.__code__.co_firstlineno))

def minimize(h):
    gui.PostMessage(h, con.WM_SYSCOMMAND, con.SC_MINIMIZE, 0)
    wait(lambda: gui.IsIconic(h))
    # Allow asynchronous pywebview minimized callbacks to run. The isolated
    # desktop lacks Explorer, so verify native taskbar eligibility directly.
    time.sleep(.75)
    assert gui.IsIconic(h) and gui.IsWindowVisible(h), 'Minimized window was hidden'
    style = gui.GetWindowLong(h, con.GWL_EXSTYLE)
    assert not (style & con.WS_EX_TOOLWINDOW), 'Tool windows have no taskbar entry'
    assert not gui.GetWindow(h, con.GW_OWNER) or style & con.WS_EX_APPWINDOW

def children(h):
    result=[]
    def add(child,_):
        buf=c.create_unicode_buffer(150)
        c.windll.user32.SendMessageW(child,con.WM_GETTEXT,150,buf)
        result.append((child,gui.GetClassName(child),buf.value))
    gui.EnumChildWindows(h,add,None)
    return result

def smoke(exe, protected):
    ensure_no_instance(exe)
    name='ZiluTest'+uuid.uuid4().hex
    desktop=win32service.CreateDesktop(name,0,0x1ff,None)
    si=wp.STARTUPINFO()
    si.lpDesktop=name
    with tempfile.TemporaryDirectory(prefix='ZiluCheck-', ignore_cleanup_errors=True) as td:
        env=os.environ.copy()
        env.update(LOCALAPPDATA=td,WEBVIEW2_USER_DATA_FOLDER=str(Path(td)/'WebView'))
        cfg=Path(td)/'ZiluDesktop'/'data'/'focus.json'
        if protected:
            cfg.parent.mkdir(parents=True)
            password=secrets.token_hex(8)
            salt=os.urandom(16)
            encoded=hashlib.pbkdf2_hmac('sha256',password.encode(),salt,600000).hex()
            cfg.write_text(json.dumps({'pwd':[salt.hex(),encoded]}),'utf8')
        def start():
            return wp.CreateProcess(exe,'"'+exe+'"',None,None,False,0,env,str(Path(exe).parent),si)
        proc,_,pid,_=start()
        def handles():
            try:
                return desktop.EnumDesktopWindows()
            except OSError:
                return []
            except gui.error:
                return []
        def windows():
            return [(h,gui.GetWindowText(h),gui.GetClassName(h)) for h in handles() if gui.IsWindowVisible(h)]
        def find(title):
            return next((h for h,t,k in windows() if title==t and k.startswith('WindowsForms')),None)
        try:
            h=wait(lambda: find('自律'),30)
            time.sleep(3)
            classes={gui.GetClassName(w) for w in handles() if gui.IsWindow(w)}
            tray_present='Shell_TrayWnd' in classes and 'Zilu.Tray.v1' in classes
            print('Tray window on noninteractive desktop:',tray_present,flush=True)
            assert cfg.is_file() and len([t for _,t,_ in windows() if t.startswith("自律")])==1, windows()
            assert 'pwd' in json.loads(cfg.read_bytes()) if protected else 'pwd' not in json.loads(cfg.read_bytes())
            icons=[gui.SendMessage(h,con.WM_GETICON,k,0) for k in (0,1)]
            assert any(icons)
            print('PASS: main window, icon, isolated config. Password enabled:', protected,flush=True)
            minimize(h)
            gui.PostMessage(h,con.WM_SYSCOMMAND,con.SC_RESTORE,0)
            wait(lambda:gui.IsWindowVisible(h) and not gui.IsIconic(h))
            print('PASS: taskbar-eligible minimized main window and native restore',flush=True)
            if not protected:
                gui.PostMessage(h,con.WM_CLOSE,0,0)
            else:
                gui.PostMessage(h,con.WM_SYSCOMMAND,con.SC_CLOSE,0)
                dialog=wait(lambda:find('退出自律'))
                def controls(d):
                    items=children(d)
                    field=next(a for a,b,v in items if 'EDIT' in b.upper())
                    buttons={v:a for a,b,v in items if 'BUTTON' in b.upper()}
                    return field,buttons
                field,buttons=controls(dialog)
                assert gui.GetWindowLong(field,con.GWL_STYLE) & con.ES_PASSWORD
                gui.SendMessage(field,con.WM_SETTEXT,0,'incorrect')
                gui.PostMessage(buttons['退出'],con.BM_CLICK,0,0)
                wait(lambda:any('密码不正确' in v for _,_,v in children(dialog)))
                gui.PostMessage(buttons['取消'],con.BM_CLICK,0,0)
                wait(lambda:not gui.IsWindow(dialog))
                assert gui.IsWindowVisible(h)
                print('PASS: wrong password denied and Cancel kept the app open',flush=True)
                if tray_present:
                    minimize(h)
                    second,*_=start()
                    assert win32event.WaitForSingleObject(second,20000)==0
                    wait(lambda:gui.IsWindowVisible(h) and not gui.IsIconic(h))
                    print('PASS: restore via second launch',flush=True)
                minimize(h)
                gui.PostMessage(h,con.WM_CLOSE,0,0)
                dialog=wait(lambda:find('退出自律'))
                assert gui.IsWindowVisible(h) and not gui.IsIconic(h)
                field,buttons=controls(dialog)
                gui.SendMessage(field,con.WM_SETTEXT,0,password)
                gui.PostMessage(buttons['退出'],con.BM_CLICK,0,0)
            assert win32event.WaitForSingleObject(proc,16000)==0
            print('PASS: normal exit',flush=True)
        except Exception:
            print('Isolated test windows:',windows(),flush=True)
            raise
        finally:
            if win32event.WaitForSingleObject(proc,0)!=0:
                parent=psutil.Process(pid)
                for child in parent.children():
                    if os.path.normcase(child.exe())==os.path.normcase(exe):
                        child.terminate()
                parent.wait(15)
            desktop.CloseDesktop()

if __name__ == '__main__':
    binary=str(Path(sys.argv[1]).resolve(strict=True))
    smoke(binary,True)
    smoke(binary,False)
