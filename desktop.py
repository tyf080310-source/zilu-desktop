"""Windows notification area and optional current-user startup."""
import sys,threading,winreg
from pathlib import Path
import win32api as api,win32gui as gui,win32con as C
RUN=r'Software\Microsoft\Windows\CurrentVersion\Run'
NAME='ZiluDesktop'
CLASS='Zilu.Tray.v1'
SHOW=C.WM_APP+71
CLICK=C.WM_APP+72

def startup():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN) as k:
            return winreg.QueryValueEx(k,NAME)[0].casefold()==('"'+sys.executable+'" --tray').casefold()
    except OSError:return False

def toggle():
    enabled=startup()
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,RUN,0,winreg.KEY_SET_VALUE) as k:
        if enabled:winreg.DeleteValue(k,NAME)
        else:winreg.SetValueEx(k,NAME,0,winreg.REG_SZ,'"'+sys.executable+'" --tray')

class Tray:
    def __init__(self,window):
        self.window=window
        self.hwnd=0
        self.ready=False
        self.quit=threading.Event()
    def restore(self):
        try:
            self.window.show()
            self.window.restore()
            gui.SetForegroundWindow(int(self.window.native.Handle.ToInt64()))
        except Exception:pass
    def start(self):
        if hasattr(self, "thread"):return
        self.thread=threading.Thread(target=self.loop,daemon=True)
        self.thread.start()
    def notify(self):
        nid=(self.hwnd,1,gui.NIF_ICON|gui.NIF_MESSAGE|gui.NIF_TIP,CLICK,self.icon,'自律 v1.3.6 · 双击打开')
        gui.Shell_NotifyIcon(gui.NIM_ADD,nid)
        self.ready=True
    def cleanup(self):
        if self.hwnd:gui.PostMessage(self.hwnd,C.WM_CLOSE,0,0)
    def proc(self,h,m,w,l):
        if m==self.restart:
            try:self.notify()
            except Exception:self.ready=False;self.restore()
        elif m==SHOW or (m==CLICK and l==C.WM_LBUTTONDBLCLK):
            self.restore()
        elif m==CLICK and l==C.WM_RBUTTONUP:
            menu=gui.CreatePopupMenu()
            try:
                gui.AppendMenu(menu,0,1,'打开自律')
                gui.AppendMenu(menu,C.MF_CHECKED if startup() else 0,2,'开机自启（仅驻留托盘）')
                gui.AppendMenu(menu,C.MF_SEPARATOR,0,None)
                gui.AppendMenu(menu,0,3,'退出自律')
                x,y=gui.GetCursorPos()
                gui.SetForegroundWindow(h)
                cmd=gui.TrackPopupMenu(menu,C.TPM_RETURNCMD|C.TPM_RIGHTBUTTON,x,y,0,h,None)
                if cmd==1:self.restore()
                if cmd==2:
                    try:toggle()
                    except OSError:gui.MessageBox(h,'无法更新开机自启，请检查系统权限。','自律',16)
                if cmd==3:
                    # Use the same close route as Alt+F4 and the title bar.
                    main=int(self.window.native.Handle.ToInt64())
                    gui.PostMessage(main,C.WM_CLOSE,0,0)
            finally:gui.DestroyMenu(menu)
        elif m==C.WM_DESTROY:
            self.ready=False
            try:gui.Shell_NotifyIcon(gui.NIM_DELETE,(h,1))
            except Exception:pass
            gui.PostQuitMessage(0)
        else:return gui.DefWindowProc(h,m,w,l)
        return 0
    def loop(self):
        try:
            self.restart=gui.RegisterWindowMessage('TaskbarCreated')
            wc=gui.WNDCLASS()
            wc.hInstance=api.GetModuleHandle(None)
            wc.lpszClassName=CLASS
            wc.lpfnWndProc=self.proc
            atom=gui.RegisterClass(wc)
            self.icon=gui.LoadImage(0,str(Path(__file__).with_name('umbrella.ico')),C.IMAGE_ICON,32,32,C.LR_LOADFROMFILE)
            self.hwnd=gui.CreateWindow(atom,'ZiluDesktop',0,0,0,0,0,0,0,wc.hInstance,None)
            self.notify()
            # Only an explicit tray launch hides the window, after the icon
            # exists. Ordinary minimization must keep the native taskbar entry.
            if '--tray' in sys.argv:
                self.window.hide()
            gui.PumpMessages()
        except Exception:
            self.ready=False
            self.restore()
        finally:self.quit.set()
