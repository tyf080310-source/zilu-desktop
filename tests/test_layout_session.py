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
                                         identify=pid, exe_name=lambda h: f'{h}.exe', jump_window=self.jump,
                                         threading=SimpleNamespace(Thread=Mock()), time=Mock()))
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

    def test_no_activation_or_pinning_from_inactive_desktop(self):
        self.ctrl.close()
        self.gui.SetWindowPos.reset_mock()
        self.gui.GetForegroundWindow.return_value = 3
        self.assertFalse(self.ctrl.return_to((3, 103), (2, 102), self.ctrl.return_context()))
        self.assertFalse(self.ctrl._raise(self.tabs[2], focus=True))
        self.ctrl.show_search()
        self.ctrl._stack()
        self.gui.SetWindowPos.assert_not_called()
        self.jump.assert_not_called()
        self.ctrl.is_open, self.ctrl._session = True, object()
        self.ctrl.tabs[self.tabs[2]['id']] = self.tabs[2]
        self.assertFalse(self.bar.activate(self.tabs[2]['id'])['ok'])
        self.jump.assert_not_called()

    def test_shelf_click_toggle_and_explicit_search(self):
        ctrl = self.ctrl
        tab = self.tabs[2]
        with patch.object(win, 'ctypes') as api:
            minimize = api.windll.user32.ShowWindowAsync
            self.assertTrue(self.bar.activate(tab['id'])['ok'])
            self.jump.assert_called_with((2, 102))
            minimize.assert_not_called()
            self.gui.GetForegroundWindow.return_value = 2
            self.assertTrue(ctrl.activate(tab['id'], from_search=True)['ok'])
            minimize.assert_not_called()
            self.assertTrue(self.bar.activate(tab['id'])['ok'])
            minimize.assert_called_once()
            self.assertFalse(tab['shown'])
            self.assertNotIn(tab['key'], ctrl.raised)
            self.iconic.add(2)
            self.assertTrue(self.bar.activate(tab['id'])['ok'])
            self.assertIn(tab['key'], ctrl.raised)
            self.assertTrue(tab['shown'])
            self.jump.assert_called_with(tab['key'])
            minimize.assert_called_once()

    def test_shelf_click_respects_locked_layout(self):
        self.lock_two()
        self.ctrl.selected = self.tabs[1]['key']
        with patch.object(win, 'ctypes') as api:
            self.assertFalse(self.bar.activate(self.tabs[1]['id'])['ok'])
            api.windll.user32.ShowWindowAsync.assert_not_called()
        self.assertEqual(len(self.ctrl.locked_windows()), 2)

    def bili_client(self):
        ctrl = self.ctrl
        ctrl.tabs.clear()
        ctrl.raised.clear()
        self.frames.clear()
        self.frames[1] = (0, 0, 1100, 760)
        self.gui.GetWindow.return_value = 0
        self.gui.GetClassName.return_value = 'Chrome_WidgetWin_1'
        self.enterContext(patch.multiple(win, identify=lambda h: (h, 101) if h else None,
                                         exe_name=lambda h: '哔哩哔哩.exe'))
        tab = ctrl._new(dict(title='哔哩哔哩', kind='窗口', value=[1, 101]))
        tab.update(app='哔哩哔哩.exe', key=(1, 101))
        ctrl.required = True
        return tab

    def test_bili_new_players_and_dnd_without_stealing_focus(self):
        main = self.bili_client()
        ctrl = self.ctrl
        ctrl._raise(main)
        ctrl._tick()
        self.frames[2] = self.frames[3] = (0, 0, 900, 550)
        self.gui.GetForegroundWindow.return_value = 2
        self.assertTrue(ctrl.requested(2, main['app']))
        self.iconic.add(1)  # client minimizes its home page while opening a player
        ctrl._tick()
        ctrl._tick()
        self.assertEqual(set(ctrl.raised), {(2, 101), (3, 101)})
        self.assertEqual(len(ctrl.tabs), 3)
        self.assertEqual(ctrl.selected, (2, 101))
        self.assertFalse(ctrl.searching)
        self.jump.assert_not_called()
        ctrl.show_search()
        self.frames[4] = self.frames[2]
        self.gui.GetForegroundWindow.return_value = 4
        ctrl._tick()
        self.assertFalse(ctrl.raised)
        self.assertFalse(ctrl.requested(4, main['app']))
        self.assertEqual(len(ctrl.tabs), 3)

    def test_bili_only_follows_suitable_permitted_client_windows(self):
        main = self.bili_client()
        ctrl = self.ctrl
        self.frames[2] = self.frames[1]  # old background player
        ctrl._raise(main)
        for h in range(3, 8):
            self.frames[h] = self.frames[1]
        self.frames[3] = (0, 0, 220, 120)
        self.gui.GetWindowLong.side_effect = lambda h, _: 0x80 if h == 4 else 0
        self.gui.GetClassName.side_effect = lambda h: 'tooltip' if h == 5 else 'Chrome_WidgetWin_1'
        self.gui.GetWindow.side_effect = lambda h, _: 99 if h == 7 else 0
        with patch.object(win, 'identify', lambda h: (h, 999 if h in (6, 99) else 101)):
            ctrl._tick()
            self.assertEqual(set(ctrl.raised), {(1, 101)})
            self.assertFalse(ctrl.requested(4, main['app']))
            self.gui.GetForegroundWindow.return_value = 2  # client reuses the old player
            ctrl._tick()
            self.assertEqual(set(ctrl.raised), {(1, 101), (2, 101)})
            player = next(t for t in ctrl.tabs.values() if t.get('player'))
            ctrl.remove(player['id'])
            ctrl._tick()
            self.assertEqual(len(ctrl.tabs), 1)
            self.blocked.add(main['app'])
            self.frames[8] = self.frames[1]
            self.assertFalse(ctrl.requested(8, main['app']))
            ctrl._tick()
            self.assertFalse(ctrl.raised)
            self.assertEqual(len(ctrl.tabs), 1)

    def test_ai_reopened_before_restore_inherits_original_state(self):
        ctrl = self.ctrl
        ai, target = (3, 103), (1, 101)
        ctrl.raised[ai] = True
        self.gui.GetWindowLong.return_value = 8  # the old TOPMOST is still visible
        self.gui.GetForegroundWindow.return_value = 3
        self.assertTrue(ctrl.return_to(ai, target, ctrl.return_context()))
        self.assertIn(ai, ctrl._restoring)
        self.assertTrue(ctrl.activate(self.tabs[3]['id'])['ok'])
        self.assertNotIn(ai, ctrl._restoring)
        self.assertTrue(ctrl.raised[ai])
        self.gui.SetWindowPos.reset_mock()
        ctrl._finish_restores()
        self.gui.SetWindowPos.assert_not_called()  # no late lowering after reopen
        ctrl.close()
        self.gui.GetWindowLong.return_value = 0
        ctrl._finish_restores()
        self.gui.SetWindowPos.assert_called_once_with(3, -2, 0, 0, 0, 0, win.FLAGS)

    def test_exit_retries_failure_and_verifies_the_async_result(self):
        ctrl = self.ctrl
        ctrl.raised[(1, 101)] = True
        self.gui.SetWindowPos.side_effect = [OSError('busy'), None, None]
        self.gui.GetWindowLong.side_effect = [8, 0]
        ctrl.close()
        self.assertFalse(ctrl.raised)
        ctrl._finish_restores()
        self.assertFalse(ctrl._restoring)
        self.assertIsNone(ctrl._restorer)
        self.assertEqual(self.gui.SetWindowPos.call_count, 3)
        for call in self.gui.SetWindowPos.call_args_list:
            self.assertEqual(call.args, (1, -2, 0, 0, 0, 0, win.FLAGS))

    def test_reused_handle_and_preexisting_pin_are_left_alone(self):
        ctrl = self.ctrl
        ctrl.raised.clear()
        self.gui.GetWindowLong.side_effect = [0, 8]
        ctrl._raise(self.tabs[1])
        ctrl._raise(self.tabs[2])
        self.gui.SetWindowPos.reset_mock()
        ctrl.show_search()
        with patch.object(win, 'identify', return_value=(1, 999)):
            ctrl._finish_restores()
        self.gui.SetWindowPos.assert_called_once_with(1, -2, 0, 0, 0, 0, win.FLAGS)
        self.assertFalse(ctrl._restoring)

    def test_unresponsive_window_cannot_keep_app_alive_indefinitely(self):
        ctrl = self.ctrl
        ctrl.raised[(1, 101)] = True
        self.gui.SetWindowPos.side_effect = OSError('not available')
        ctrl.close()
        ctrl._finish_restores()
        self.assertEqual(self.gui.SetWindowPos.call_count, win.RESTORE_CHECKS)
        self.assertFalse(ctrl._restoring)
        self.assertIsNone(ctrl._restorer)
        self.gui.SetWindowPos.side_effect = None
        self.gui.GetWindowLong.return_value = 8
        ctrl._session, ctrl.is_open = object(), True
        ctrl._raise(self.tabs[1])
        self.assertTrue(ctrl.raised[(1, 101)])
        self.assertFalse(ctrl._unconfirmed)
        ctrl.close()
        self.gui.GetWindowLong.return_value = 0
        ctrl._finish_restores()
        self.gui.SetWindowPos.assert_called_with(1, -2, 0, 0, 0, 0, win.FLAGS)

    def test_worker_creation_failure_does_not_interrupt_close(self):
        self.ctrl.raised.update({(1, 101): True, (2, 102): True})
        win.threading.Thread.return_value.start.side_effect = RuntimeError('shutting down')
        self.ctrl.close()
        self.assertEqual([c.args[:2] for c in self.gui.SetWindowPos.call_args_list],
                         [(1, -2), (2, -2)])
        self.assertFalse(self.ctrl.raised)
        self.assertIsNone(self.ctrl._restorer)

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
