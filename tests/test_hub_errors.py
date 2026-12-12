import unittest
from unittest.mock import Mock, patch

from desktop_pet.navigation import Navigation


@patch('desktop_pet.navigation.messagebox.showerror')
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
        self.assertIn('Qt unavailable', error.call_args.args[1])

    def test_open_editor_sends_one_request(self, factory, error):
        self.assertTrue(self.app.open_productivity_editor('reminder'))
        factory.return_value.show.assert_called_once_with('focus', editor='reminder')
        error.assert_not_called()


class RendererErrorTests(unittest.TestCase):
    def test_failure_stops_renderer_and_reports_once(self):
        from desktop_pet.app import App
        app = App.__new__(App)
        app.renderer = host = Mock()
        app.pet = Mock()
        app.show_renderer_failure = Mock()
        host.events.return_value = [{'event': 'error', 'stage': 'decode', 'message': 'wave.webp'}]
        app.poll_renderer()
        self.assertIsNone(app.renderer)
        host.close.assert_called_once()
        app.pet.withdraw.assert_called_once()
        app.pet.deiconify.assert_not_called()
        app.show_renderer_failure.assert_called_once_with('decode', 'wave.webp', 'wave.webp')

    def test_broken_pipe_is_reported(self):
        from desktop_pet.webp_host import WebPHost
        host = WebPHost.__new__(WebPHost)
        host.connection = Mock()
        host.connection.poll.side_effect = EOFError()
        self.assertEqual(host.events()[0]['event'], 'error')
