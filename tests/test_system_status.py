"""Synthetic shell controls only. Never invoke a real settings panel."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import system_status as status


class StatusTests(unittest.TestCase):
    def test_only_system_controls(self):
        role = status._role
        self.assertIsNone(role('SystemTray.NormalButton', 'Wi-Fi'))
        self.assertIsNone(role('SystemTray.OmniButtonRight', '通知中心'))
        self.assertEqual(role('SystemTray.OmniButton', '时钟'), 'clock')
        self.assertEqual(role('SystemTray.AccentButton', '网络'), 'network')
        self.assertEqual(role('SystemTray.OmniButtonCenter', '扬声器 62%'), 'volume')
        self.assertEqual(role('SystemTray.AccentButton', '电池 65%'), 'battery')
        self.assertEqual(role('SystemTray.ControlCenterButton', 'Quick settings'), 'combined')

    def test_shelf_receives_levels_only(self):
        controls = [('network', 'Wi-Fi private-name', None),
                    ('volume', '静音 45% private-device', None)]
        with patch.object(status, 'gui') as gui, patch.object(status, '_buttons', return_value=controls), \
                patch.object(status.psutil, 'sensors_battery', return_value=Mock(percent=60.8)):
            gui.FindWindow.return_value = 5
            area = status.StatusArea()
            area.snapshot = status.sample()
            data = area.view()
            self.assertEqual(data, dict(network='wifi', volume='muted', battery=61,
                                        clock=data['clock']))
        self.assertEqual(status._network('网络未连接'), 'offline')
        self.assertEqual(status._sound('Volume 78%'), 'high')
        self.assertEqual(status._sound('音量 0%'), 'muted')

    def test_missing_shell_keeps_status(self):
        with patch.object(status, 'gui') as gui, patch.object(status, '_buttons') as buttons, \
                patch.object(status.psutil, 'sensors_battery', return_value=Mock(percent=74)), \
                patch.object(status.psutil, 'net_if_stats', return_value={'Wi-Fi': Mock(isup=True)}):
            for handle in (0, 5):
                gui.FindWindow.return_value = handle
                buttons.side_effect = OSError('shell unavailable')
                area = status.StatusArea()
                area.snapshot = status.sample()
                data = area.view()
                self.assertEqual(data['network'], 'wifi')
                self.assertEqual(data['battery'], 74)
                self.assertEqual(data['volume'], 'unknown')
                self.assertRegex(data['clock'], r'^\d\d:\d\d$')
                self.assertNotIn('native', data)

    def test_reject_stale_or_unknown_requests(self):
        with patch.object(status, 'gui') as gui:
            self.assertFalse(status.quick_settings('network', lambda: False))
            self.assertFalse(status.quick_settings('other', lambda: True))
            gui.FindWindow.assert_not_called()

    def test_only_requested_control_can_open_quick_settings(self):
        network, volume = Mock(), Mock()
        controls = [('network', '', network), ('volume', '', volume)]
        with patch.object(status, 'gui') as gui, patch.object(status, '_buttons', return_value=controls), \
                patch.dict(sys.modules, {'System.Windows.Automation': Mock()}):
            gui.FindWindow.return_value = 5
            self.assertTrue(status.quick_settings('volume', lambda: True))
            volume.GetCurrentPattern.return_value.Invoke.assert_called_once_with()
            self.assertFalse(status.quick_settings('network', Mock(side_effect=[True, False])))
            gui.FindWindow.side_effect = [5, 6]
            self.assertFalse(status.quick_settings('network', lambda: True))
            network.GetCurrentPattern.return_value.Invoke.assert_not_called()


if __name__ == '__main__':
    unittest.main()
