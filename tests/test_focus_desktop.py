"""Countdown lifecycle tests. No real windows, persistent settings, or workers."""
import sys
from datetime import datetime
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import curtain_win


class ClosedCallbacks(list):
    def __iadd__(self, callback):
        self.append(callback)
        return self


class FocusDesktopTests(unittest.TestCase):
    def setUp(self):
        # Keep real locks, but never start the app, catalog, or window watch threads.
        fake_threads = SimpleNamespace(Thread=Mock(), Event=threading.Event, RLock=threading.RLock)
        self.enterContext(patch.object(app, 'threading', fake_threads))
        self.enterContext(patch.object(curtain_win, 'threading', fake_threads))
        self.enterContext(patch.object(app, 'read', return_value={}))
        self.enterContext(patch.object(app, 'save'))
        self.enterContext(patch.object(app, 'Quiet'))
        self.ai_start = self.enterContext(patch.object(app.Partner, 'start'))
        self.enterContext(patch.object(curtain_win, 'ctypes')).windll.user32.GetDpiForSystem.return_value = 96
        self.enterContext(patch.object(curtain_win, 'displays', return_value=[
            (0, 0, 1200, 800), (1200, 0, 2400, 800)]))
        self.windows = []
        self.create = self.enterContext(patch.object(app.webview, 'create_window', side_effect=self.window))
        self.api = app.ZiluAPI()
        self.ctrl = self.api._curtain
        self.confirm = self.enterContext(patch.object(app, 'confirm_focus_end', return_value=False))
        self.clock = self.enterContext(patch.object(app, 'datetime'))
        self.clock.now.return_value = datetime(2026, 12, 21, 10, 0)
        self.api.cfg['schedules'] = [
            dict(enabled=True, days=[0], start='11:00', end='12:00', name='学习', method='只计时')
        ]

    def window(self, *args, **kwargs):
        win = SimpleNamespace(events=SimpleNamespace(closed=ClosedCallbacks(), closing=ClosedCallbacks()),
                              bridge=kwargs.get('js_api'), destroy=Mock())
        self.windows.append(win)
        return win

    def tick(self, *, expired=False):
        if expired:
            self.api.until = 1
        with patch.object(self.api._stop_evt, 'wait', side_effect=[False, True]):
            self.api._loop()

    def test_startup_and_future_schedule_leave_desktop_and_ai_off(self):
        self.api.cfg['schedules'][0]['enabled'] = True
        self.assertTrue(self.api.toggle_plan()['ok'])
        self.tick()
        self.assertTrue(self.api.toggle_plan()['ok'])
        self.create.assert_not_called()
        self.ai_start.assert_not_called()

    def test_invalid_starts_do_not_show_desktop(self):
        for index in (-1, 1, None):
            self.assertFalse(self.api.start_countdown(index)['ok'])
        row = self.api.cfg['countdowns'][0]
        row['method'] = 'missing'
        self.assertFalse(self.api.start_countdown(0)['ok'])
        self.api.cfg['profiles']['missing'] = {'kind': '白名单', 'items': []}
        self.assertFalse(self.api.start_countdown(0)['ok'])
        row.update(method='只计时', minutes=-1)
        self.assertFalse(self.api.start_countdown(0)['ok'])
        self.assertFalse(self.api.running)
        self.create.assert_not_called()

    def test_password_and_stop(self):
        with patch.object(self.api, '_verify_pwd', side_effect=lambda pwd: pwd == 'correct'):
            self.assertTrue(self.api.start_countdown(0)['needPwd'])
            self.create.assert_not_called()
            state = self.api.start_countdown(0, 'correct')['state']
            self.assertTrue(state['running'] and state['curtainOpen'])
            self.assertEqual(len(self.windows), 3)
            self.assertFalse(self.api.stop_countdown('wrong')['ok'])
            self.assertTrue(self.ctrl.is_open)
            state = self.api.stop_countdown('correct')['state']
            self.assertFalse(state['running'] or state['curtainOpen'])
            for win in self.windows:
                win.destroy.assert_called_once()
            self.ai_start.assert_not_called()

    def test_auto_exit_and_delayed_stop(self):
        self.api.ai_active = True
        self.api.start_countdown(0)
        self.tick(expired=True)
        self.assertFalse(self.api.running or self.ctrl.is_open)
        self.assertTrue(self.api.ai_active)
        self.assertFalse(self.api.stop_countdown()['state']['running'])
        self.assertEqual(len(self.windows), 3)
        for win in self.windows:
            win.destroy.assert_called_once()

    def test_cannot_dismiss_timer_without_ending_and_stale_controls_do_nothing(self):
        self.api.start_countdown(0)
        old = self.windows[0]
        self.assertTrue(self.ctrl.required and self.ctrl.shelf()['required'] and self.ctrl.clock_state()['required'])
        for win in self.windows:
            self.assertFalse(win.events.closing[0]())
        self.assertFalse(old.bridge.close()['ok'])
        self.assertFalse(self.api.close_curtain()['ok'])
        self.assertTrue(self.api.running and self.ctrl.is_open)
        self.confirm.return_value = True
        self.assertTrue(self.windows[-1].bridge.close()['ok'])
        self.assertFalse(self.api.running or self.ctrl.is_open)
        self.assertTrue(self.api.start_countdown(0)['state']['curtainOpen'])
        old.events.closed[0]()
        self.assertFalse(old.bridge.close()['ok'])
        self.assertTrue(self.ctrl.required)
        self.windows[-1].events.closed[0]()
        self.tick()
        self.assertTrue(self.ctrl.is_open and self.ctrl.required)

    def test_expiry_restores_windows_even_if_desktop_was_already_open(self):
        self.assertTrue(self.api.open_curtain()['ok'])
        self.ctrl.searching = False
        self.api.start_countdown(0)
        self.assertTrue(self.ctrl.required and self.ctrl.searching)
        self.tick(expired=True)
        self.assertFalse(self.ctrl.is_open)
        self.assertFalse(self.ctrl.required)
        self.assertTrue(self.windows[0].events.closing[0]())
        self.assertEqual(len(self.windows), 3)
        self.assertFalse(self.windows[-1].bridge.close()['ok'])
        for win in self.windows:
            win.destroy.assert_called_once()
        self.assertFalse(self.ctrl.is_open)
        self.confirm.assert_not_called()

    def test_schedule_matches_at_start_and_expiry(self):
        self.assertTrue(self.api.toggle_plan()['ok'])
        self.assertFalse(self.ctrl.required)
        for hour, required in ((11, True), (12, False)):
            self.clock.now.return_value = datetime(2026, 12, 21, hour, 0)
            self.tick()
            self.tick()
            self.assertEqual(self.ctrl.required, required)
            self.assertEqual(self.ctrl.is_open, required)
            self.assertTrue(self.api.armed)
            self.assertEqual(len(self.windows), 3)
        self.ai_start.assert_not_called()

    def test_cross_midnight_and_overlapping_countdown(self):
        self.api.cfg['schedules'][0].update(start='23:00', end='06:00')
        self.clock.now.return_value = datetime(2026, 12, 22, 5, 15)
        self.assertTrue(self.api.toggle_plan()['state']['focusRequired'])
        self.api.start_countdown(0)
        self.tick(expired=True)
        self.assertTrue(self.ctrl.required)
        self.assertFalse(self.api.running)
        self.assertEqual(len(self.windows), 3)
        self.api.start_countdown(0)
        self.clock.now.return_value = datetime(2026, 12, 22, 6, 0)
        self.tick()
        self.assertTrue(self.ctrl.required and self.api.running)
        self.api.stop_countdown()
        self.assertTrue(self.api.armed)
        self.assertFalse(self.ctrl.is_open)

    def test_immediate_schedule_and_confirmed_stop(self):
        self.api.cfg['schedules'][0].update(start='09:00')
        with patch.object(self.api, '_verify_pwd', side_effect=lambda value: value == 'ok'):
            self.assertFalse(self.api.toggle_plan()['ok'])
            self.assertFalse(self.ctrl.is_open)
            self.assertTrue(self.api.toggle_plan('ok', False)['state']['focusRequired'])
            self.assertFalse(self.api.toggle_plan('ok', False)['ok'])
            self.assertFalse(self.api.toggle_plan('bad', True)['ok'])
            self.assertFalse(self.windows[-1].bridge.close()['ok'])
            self.assertTrue(self.ctrl.required and self.api.armed)
            self.confirm.return_value = True
            self.assertTrue(self.windows[-1].bridge.close()['ok'])
            self.assertFalse(self.ctrl.is_open or self.api.armed)
            self.assertFalse(self.api.toggle_plan('ok', True)['ok'])
            self.assertFalse(self.api.armed)

    def test_prompt_cannot_stop_a_different_session(self):
        self.api.start_countdown(0)
        def replace_session(*args):
            self.api.stop_countdown()
            self.api.start_countdown(0)
            return True
        self.confirm.side_effect = replace_session
        self.assertFalse(self.windows[-1].bridge.close()['ok'])
        self.assertTrue(self.ctrl.is_open and self.api.running)

    def test_hidden_favorites_stay_saved(self):
        pin = dict(kind='网站', value='https://example.org/', title='test')
        self.api.cfg['search_pins'] = [pin]
        self.api.start_countdown(0)
        self.assertEqual(self.ctrl.shelf()['tabs'], [])
        tid = next(iter(self.ctrl.tabs))
        self.assertFalse(self.ctrl.activate(tid)['ok'])
        self.assertFalse(self.ctrl.add(pin)['ok'])
        self.ctrl.tabs[tid]['pending'] = {'request': 4}
        self.assertEqual(len(self.ctrl.shelf()['tabs']), 1)
        self.ctrl.remove(tid)
        self.assertEqual(self.api.cfg['search_pins'], [pin])
        self.api.stop_countdown()
        self.api.open_curtain()
        self.assertEqual(len(self.ctrl.shelf()['tabs']), 1)

    def test_partial_creation_failure_unwinds_without_invisible_focus(self):
        self.create.side_effect = [self.window(), self.window(), RuntimeError('shelf unavailable')]
        res = self.api.start_countdown(0)
        self.assertFalse(res['ok'] or res['state']['running'])
        self.assertFalse(res['state']['curtainOpen'])
        self.assertIn('打开失败', res['error'])
        for win in self.windows:
            win.destroy.assert_called_once()
        self.tick()
        self.assertEqual(self.create.call_count, 3)
        self.create.side_effect = self.window
        self.assertTrue(self.api.start_countdown(0)['ok'])

    def test_schedule_failure_stops_plan(self):
        self.assertTrue(self.api.toggle_plan()['ok'])
        self.create.side_effect = RuntimeError('desktop not available')
        self.clock.now.return_value = datetime(2026, 12, 21, 11, 30)
        self.tick()
        self.tick()
        self.assertFalse(self.api.armed or self.ctrl.is_open)
        self.assertIn('打开失败', self.api.get_state()['desktopError'])
        self.create.assert_called_once()

    def test_duplicate_starts_and_shutdown(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.api.start_countdown, [0, 0]))
        self.assertEqual(sum(r['ok'] for r in results), 1)
        self.assertTrue(self.api.running and self.ctrl.is_open)
        self.assertEqual(len(self.windows), 3)
        self.api.shutdown()
        self.assertFalse(self.ctrl.is_open)
        self.assertFalse(self.api.start_countdown(0)['ok'])
        self.assertFalse(self.api.open_curtain()['ok'])

    def test_shutdown_restores_windows_even_if_notification_cleanup_fails(self):
        self.api.open_curtain()
        key = (123, 456)
        self.ctrl.raised[key] = True
        self.api._quiet.close.side_effect = OSError('notification restore failed')
        with patch.object(curtain_win, 'identify', return_value=key), \
                patch.object(curtain_win, 'g') as gui:
            with self.assertRaises(OSError):
                self.api.shutdown()
            self.api.shutdown()  # event-loop fallback must be harmless
            gui.SetWindowPos.assert_called_once_with(123, -2, 0, 0, 0, 0, curtain_win.FLAGS)
        self.api._quiet.close.assert_called_once()
        self.assertFalse(self.ctrl.is_open)
        for win in self.windows:
            win.destroy.assert_called_once()


if __name__ == '__main__':
    unittest.main()
