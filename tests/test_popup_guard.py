"""Exercise admission rules without accessing a user's windows."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import popup_guard as guard
import curtain_win


class PopupTests(unittest.TestCase):
    def setUp(self):
        self.gui = Mock(error=OSError)
        self.gui.GetWindow.return_value = 0
        self.gui.IsIconic.return_value = False
        self.gui.GetForegroundWindow.return_value = 11
        self.gui.GetClassName.return_value = 'AppWindow'
        self.gui.GetWindowRect.return_value = (100, 100, 220, 280)
        self.gui.IsWindowEnabled.return_value = True
        self.identity = Mock(side_effect=lambda h: (h, 401))
        self.name = Mock(return_value='study.exe')
        self.enterContext(patch.multiple(guard, gui=self.gui, identify=self.identity, exe_name=self.name))
        self.cloak = self.enterContext(patch.object(guard.ctypes.windll.dwmapi, 'DwmGetWindowAttribute'))

    def blocker(self, order=(3, 12, 11, 1, 2), quick=False):
        return guard.obstruction({h: i for i, h in enumerate(order)}, [1, 2, 3],
                                 {(11, 401): True}, [(0, 0, 1200, 800), (-800, 0, 0, 600)], quick)

    def test_exact_window_and_monitor(self):
        self.assertEqual(self.blocker(), 1)
        self.assertIsNone(self.blocker((3, 11, 1, 12, 2)))
        self.gui.GetWindowRect.return_value = (-620, 0, -520, 100)
        self.assertEqual(self.blocker((3, 11, 1, 12, 2)), 3)
        self.gui.GetWindowRect.return_value = (1200, 0, 1280, 180)
        self.assertIsNone(self.blocker())
        self.gui.GetWindowRect.return_value = (0, 0, 320, 100)
        self.identity.side_effect = lambda h: (h, 999)
        self.assertEqual(self.blocker((3, 11, 1, 2)), 1)

    def test_background_and_hidden_windows(self):
        self.assertIsNone(self.blocker((3, 11, 1, 2, 12)))
        self.gui.IsIconic.return_value = True
        self.assertIsNone(self.blocker())
        self.gui.IsIconic.return_value = False
        self.cloak.side_effect = lambda h, attr, result, size: setattr(result._obj, 'value', 1)
        self.assertIsNone(self.blocker())

    def test_modals_and_menus_require_the_selected_owner(self):
        self.gui.GetClassName.return_value = '#32770'
        self.assertEqual(self.blocker(), 1)
        self.gui.GetWindow.return_value = 11
        self.gui.GetAncestor.return_value = 11
        self.assertIsNone(self.blocker())
        self.gui.GetClassName.return_value = 'Custom'
        self.assertEqual(self.blocker(), 1)
        self.gui.IsWindowEnabled.return_value = False
        self.assertIsNone(self.blocker())
        self.gui.GetAncestor.return_value = 13
        self.assertEqual(self.blocker(), 1)
        self.gui.GetWindow.return_value = 0
        self.gui.GetClassName.return_value = '#32768'
        self.assertIsNone(self.blocker())
        self.gui.GetForegroundWindow.return_value = 13
        self.assertEqual(self.blocker(), 1)

    def test_system_controls_and_notification(self):
        for app in ('taskmgr.exe', 'consent.exe', 'textinputhost.exe', 'credentialuibroker.exe'):
            self.name.return_value = app
            self.assertIsNone(self.blocker())
        self.name.return_value = 'shellexperiencehost.exe'
        self.assertEqual(self.blocker(), 1)
        self.assertIsNone(self.blocker(quick=True))
        self.gui.GetForegroundWindow.return_value = 12
        self.assertIsNone(self.blocker())
        self.gui.GetClassName.return_value = 'Shell_TrayWnd'
        self.assertEqual(self.blocker(), 1)

    def test_disabled_owner_keeps_exit_dialog_on_top(self):
        controller = curtain_win.CurtainController(None)
        controller.primary, controller.bar = 1, 3
        controller._get_hwnd = lambda h: h
        self.gui.IsWindowEnabled.return_value = False
        with patch.object(curtain_win, 'g', self.gui):
            controller._stack()
        self.gui.SetWindowPos.assert_not_called()

    def test_notification_does_not_become_a_search_result(self):
        controller = curtain_win.CurtainController(None)
        controller._allowed = lambda *_: True
        controller._reveal = Mock()
        tab = controller._new(dict(kind='应用', title='Study', value='study.exe'))
        tab.update(app='study.exe', path='study.exe',
                   pending=dict(old=set(), until=float('inf'), request=controller._request))
        self.gui.GetWindowLong.side_effect = lambda h, _: guard.C.WS_EX_NOACTIVATE if h == 17 else 0
        clients = [((h, 401), 'study.exe') for h in (17, 18, 19)]
        with patch.object(curtain_win, 'g', self.gui), patch.object(
                curtain_win, 'executable', lambda key: 'other/study.exe' if key[0] == 18 else 'study.exe'):
            controller._pending(tab, clients, [])
        controller._reveal.assert_called_once_with(tab)
        self.assertEqual(tab['key'], (19, 401))


if __name__ == '__main__':
    unittest.main()
