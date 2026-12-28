"""Show only Windows' network, audio, power and clock controls on the focus shelf."""
from __future__ import annotations

from functools import cache
import os
from pathlib import Path
import re
import threading
import time

import psutil
import win32gui as gui


_SYSTEM_BUTTONS = ('SystemTray.AccentButton', 'SystemTray.OmniButtonCenter',
                   'SystemTray.OmniButton', 'SystemTray.ControlCenterButton')


def _role(cls, label):
    # Only Windows' built-in controls. Never match a third-party notification
    # icon by its tooltip, or include the overflow or Show Desktop buttons.
    if cls not in _SYSTEM_BUTTONS:
        return None
    if re.search(r'时钟|時鐘|\bclock\b', label, re.I):
        return 'clock'
    sound = re.search(r'音量|静音|靜音|volume|muted|speaker', label, re.I)
    network = re.search(r'网络|網路|网络连接|network|wi-?fi|ethernet|internet|以太网', label, re.I)
    if cls == 'SystemTray.ControlCenterButton' or (network and sound):
        return 'combined'
    if cls == 'SystemTray.OmniButtonCenter' or sound:
        return 'volume'
    if re.search(r'电池|電池|battery', label, re.I):
        return 'battery'
    return 'network' if network else None


@cache
def _automation():
    import clr
    wpf = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/WPF'
    for name in ('WindowsBase', 'UIAutomationTypes', 'UIAutomationClient'):
        clr.AddReference(str(wpf / (name + '.dll')))
    from System import IntPtr
    from System.Windows.Automation import AutomationElement as Element, PropertyCondition, TreeScope
    return IntPtr, Element, PropertyCondition, TreeScope


def _buttons(tray):
    # Run UI Automation off the window-management and WinForms threads.
    IntPtr, Element, PropertyCondition, TreeScope = _automation()
    root = Element.FromHandle(IntPtr(tray))
    match = PropertyCondition(Element.AutomationIdProperty, 'SystemTrayIcon')
    for button in root.FindAll(TreeScope.Descendants, match):
        info = button.Current
        cls = str(info.ClassName)
        if cls not in _SYSTEM_BUTTONS:
            continue
        label = str(info.Name)
        kind = _role(cls, label)
        if kind:
            yield kind, label, button


def _sound(label):
    if re.search('静音|靜音|muted', label, re.I):
        return 'muted'
    percent = re.search(r'(\d{1,3})\s*%', label)
    if not percent:
        return 'unknown'
    level = int(percent.group(1))
    return 'muted' if not level else 'low' if level < 34 else 'medium' if level < 67 else 'high'


def _network(label):
    if re.search('未连接|未連線|无 Internet|断开|disconnected|not connected|no internet', label, re.I):
        return 'offline'
    if re.search('以太网|ethernet', label, re.I):
        return 'wired'
    if re.search('无线|wi-?fi|wlan', label, re.I):
        return 'wifi'
    for name, adapter in psutil.net_if_stats().items():
        if adapter.isup and re.search('无线|wi-?fi|wlan', name, re.I):
            return 'wifi'
    return 'wired' if label else 'unknown'


def sample():
    """Read only coarse levels. Keep power, network and clock independent of Explorer."""
    status = dict(network='unknown', volume='unknown', battery=None)
    try:
        power = psutil.sensors_battery()
        if power is not None:
            status['battery'] = round(power.percent)
    except (OSError, NotImplementedError):
        pass
    try:
        tray = gui.FindWindow('Shell_TrayWnd', None)
        if tray:
            for kind, label, _ in _buttons(tray):
                if kind in ('network', 'combined'):
                    status['network'] = _network(label)
                if kind in ('volume', 'combined'):
                    status['volume'] = _sound(label)
    except Exception:
        # Explorer may restart or be unavailable on a noninteractive desktop.
        pass
    if status['network'] == 'unknown':
        try:
            status['network'] = _network('')
        except (OSError, psutil.Error):
            pass
    return status


def quick_settings(kind, valid):
    """Invoke only an explicitly clicked quick control from the current shell."""
    if kind not in ('network', 'volume') or not valid():
        return False
    try:
        tray = gui.FindWindow('Shell_TrayWnd', None)
        if tray:
            for role, _, button in _buttons(tray):
                if role not in (kind, 'combined'):
                    continue
                from System.Windows.Automation import InvokePattern
                action = button.GetCurrentPattern(InvokePattern.Pattern)
                if valid() and gui.FindWindow('Shell_TrayWnd', None) == tray:
                    action.Invoke()
                    return True
                break
    except Exception:
        pass
    return False


class StatusArea:
    """Only sample data. The shelf owns its buttons even when the taskbar is hidden."""

    def __init__(self):
        self.stop = threading.Event()
        self.snapshot = {}

    def watch(self):
        while not self.stop.is_set():
            try:
                self.snapshot = sample()
            except Exception:
                self.snapshot = {}
            self.stop.wait(2)

    def view(self):
        result = dict(network='unknown', volume='unknown', battery=None, clock=time.strftime('%H:%M'))
        result.update(self.snapshot)
        return result
