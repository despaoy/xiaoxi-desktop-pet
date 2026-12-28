import unittest
from unittest.mock import Mock, patch

from desktop_pet.navigation import Navigation


@patch('desktop_pet.navigation.QMessageBox.critical')
@patch('desktop_pet.qt_hub_host.QtHubHost')
class HubErrorTests(unittest.TestCase):
    def setUp(self):
        self.app = Navigation()
        self.app.root = Mock()
        self.app.leave = Mock()
        self.app.qt_hub_host = None

    def test_failed_start_reports_and_next_request_retries(self, factory, error):
        failed, working = Mock(closed=False), Mock(closed=False)
        failed.start.return_value = False
        factory.side_effect = [failed, working]
        self.assertFalse(self.app.show_hub())
        error.assert_called_once()
        self.assertIsNone(self.app.qt_hub_host)
        self.assertTrue(self.app.show_usage_dashboard())
        working.show.assert_called_once_with('usage', editor=None)

    def test_exception_does_not_open_another_editor(self, factory, error):
        factory.side_effect = RuntimeError('Qt unavailable')
        self.assertFalse(self.app.open_productivity_editor('todo'))
        error.assert_called_once()
        self.assertIn('Qt unavailable', error.call_args.args[2])

    def test_open_editor_sends_one_request(self, factory, error):
        self.assertTrue(self.app.open_productivity_editor('reminder'))
        factory.return_value.show.assert_called_once_with('focus', editor='reminder')
        error.assert_not_called()


class RendererErrorTests(unittest.TestCase):
    def test_failure_stops_renderer_and_reports_once(self):
        from desktop_pet.app import App
        app = App.__new__(App)
        app.renderer = host = Mock()
        app.show_renderer_failure = Mock()
        app.on_renderer_event({'event': 'error', 'stage': 'decode', 'message': 'wave.webp'})
        self.assertIsNone(app.renderer)
        host.close.assert_called_once()
        self.assertEqual(app.renderer_stage, '失败')
        self.assertFalse(hasattr(app, 'pet'))
        app.show_renderer_failure.assert_called_once_with('decode', 'wave.webp', 'wave.webp')
