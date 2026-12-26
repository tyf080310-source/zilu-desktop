"""Exercise shelf, layout and AI transitions without any desktop integration."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import curtain_win as win
import layout_lock as lock


class SessionTests(unittest.TestCase):
    def setUp(self):
        ctrl = self.ctrl = win.CurtainController(SimpleNamespace(ai_active=False))
        ctrl.is_open, ctrl.searching, ctrl._session = True, False, object()
        ctrl.rects = [(0, 0, 1200, 800)]
        self.bar = win.BarAPI(ctrl)
        self.frames = {1: (0, 0, 500, 800), 2: (500, 0, 1200, 800), 3: (0, 0, 1200, 800)}
        self.tabs = {}
        for h in self.frames:
            key = (h, 100 + h)
            app = f'{h}.exe'
            t = ctrl._new(dict(title=app, kind='窗口', value=list(key)))
            t.update(key=key, app=app, shown=True)
            ctrl.raised[key] = False
            self.tabs[h] = t
        self.iconic, self.gone, self.blocked = set(), set(), set()
        gui = self.gui = Mock()
        gui.EnumWindows.side_effect = lambda fn, arg: [fn(h, arg) for h in self.frames]
        gui.IsWindow.side_effect = gui.IsWindowVisible.side_effect = lambda h: h not in self.gone
        gui.GetWindowRect.side_effect = self.frames.get
        gui.GetClassName.return_value = 'TestClass'
        gui.GetWindowPlacement.return_value = (0, 1)
        gui.GetWindowLong.return_value = 0
        gui.IsIconic.side_effect = self.iconic.__contains__
        gui.GetForegroundWindow.return_value = 1
        pid = lambda h: (h, 100+h)
        process = Mock()
        process.GetWindowThreadProcessId.side_effect = lambda h: [200+h, 100+h]
        self.enterContext(patch.multiple(lock, gui=gui, wp=process, _cancel_drag=Mock(), user32=Mock()))
        self.jump = Mock()
        self.enterContext(patch.multiple(win, g=gui, window_bounds=self.frames.get,
                                         identify=pid, exe_name=lambda h: f'{h}.exe', jump_window=self.jump))
        ctrl._allowed = lambda app, host='': app not in self.blocked
        ctrl._stack = Mock()

    def lock_two(self):
        self.assertEqual(self.ctrl.shelf()['lockable'], 2)
        self.assertTrue(self.bar.set_layout_lock(True)['ok'])
        self.assertEqual(self.ctrl.locked_windows(), ((1, 101), (2, 102)))
        self.assertEqual([t['locked'] for t in self.ctrl.shelf()['tabs']], [True, True, False])

    def test_search_recall_and_ai(self):
        self.lock_two()
        self.ctrl.show_search()
        self.assertFalse(self.ctrl.raised)
        self.assertEqual(self.ctrl.shelf()['lockCount'], 2)
        self.assertTrue(self.bar.recall_layout()['ok'])
        self.assertFalse(self.ctrl.searching)
        self.assertEqual(set(self.ctrl.raised), {(1, 101), (2, 102)})
        self.ctrl.show_search()
        self.assertTrue(self.ctrl.activate(self.tabs[3]['id'])['ok'])
        self.gui.GetForegroundWindow.return_value = 3
        self.assertTrue(self.ctrl.return_to((3, 103), (2, 102), self.ctrl.return_context()))
        self.jump.assert_called_with((2, 102))
        self.assertEqual(set(self.ctrl.raised), {(1, 101), (2, 102)})

    def test_recall_hides_extra_tabs_without_forgetting_them(self):
        self.lock_two()
        self.assertTrue(self.bar.recall_layout()['ok'])
        self.assertFalse(self.tabs[3]['shown'])
        self.assertIn(self.tabs[3]['id'], self.ctrl.tabs)
        self.ctrl.show_search()
        self.assertTrue(self.ctrl.activate(self.tabs[1]['id'])['ok'])
        self.assertNotIn((3, 103), self.ctrl.raised)
        self.assertTrue(self.ctrl.activate(self.tabs[3]['id'])['ok'])
        self.assertIn((3, 103), self.ctrl.raised)

    def test_delayed_ai_does_not_switch_after_desktop_exit(self):
        self.lock_two()
        context = self.ctrl.return_context()
        self.gui.GetForegroundWindow.return_value = 3
        self.ctrl.close()
        self.assertFalse(self.ctrl.return_to((3, 103), (2, 102), context))
        self.jump.assert_not_called()

    def test_minimize_does_not_dismiss_group(self):
        self.lock_two()
        self.iconic.update([1, 2, 3])
        self.ctrl._tick()
        self.assertFalse(self.ctrl.searching)
        self.assertEqual(set(self.ctrl.raised), set(self.ctrl.locked_windows()))
        self.assertTrue(self.bar.set_layout_lock(False)['ok'])
        self.ctrl._tick()
        self.assertTrue(self.ctrl.searching)
        self.assertFalse(self.bar.set_layout_lock(True)['ok'])

    def test_remove_close_and_policy_change(self):
        self.lock_two()
        self.ctrl.remove(self.tabs[2]['id'])
        self.assertEqual(self.ctrl.locked_windows(), ((1, 101),))
        self.blocked.add('1.exe')
        self.ctrl._tick()
        self.assertFalse(self.ctrl.locked_windows())
        self.assertFalse(self.bar.recall_layout()['ok'])
        self.assertNotIn((1, 101), self.ctrl.raised)
        self.assertTrue(self.bar.set_layout_lock(True)['ok'])
        self.gone.add(3)
        self.ctrl._tick()
        self.assertFalse(self.ctrl.locked_windows())

    def test_session_token_and_exit(self):
        self.lock_two()
        self.ctrl._session = object()
        self.assertFalse(self.bar.set_layout_lock(False)['ok'])
        self.assertFalse(self.bar.recall_layout()['ok'])
        self.assertTrue(self.ctrl.locked_windows())
        self.ctrl.close()
        self.assertFalse(self.ctrl.locked_windows())
        self.assertFalse(self.ctrl.raised)

    def test_background_window_is_never_selected(self):
        self.tabs[1]['shown'] = False
        self.iconic.add(2)
        self.ctrl.raised.pop((3, 103))
        self.assertFalse(self.bar.set_layout_lock(True)['ok'])
        self.assertFalse(self.ctrl.locked_windows())

    def test_spanning_display_and_occlusion(self):
        screens = [(-600, 0, 0, 600), (0, 0, 1200, 800)]
        order = [(1, (-500, 0, 600, 600)), (2, (600, 0, 1200, 600)),
                 (3, (0, 0, 1200, 600)), (4, (-700, 0, -600, 600)),
                 (5, (-550, 0, -250, 600)), (6, (0, 0, 1200, 800))]
        self.assertEqual(lock.exposed_windows(order, screens), [1, 2, 5, 6])


if __name__ == '__main__':
    unittest.main()
