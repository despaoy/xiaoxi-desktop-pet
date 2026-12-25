from types import SimpleNamespace
import unittest

import test_context_menu
from desktop_pet.menu import clock_text
from desktop_pet.services.timer import TimerService


class MenuTimerTests(unittest.TestCase):
    tearDown = test_context_menu.MenuTkTests.tearDown
    open = test_context_menu.MenuTkTests.open

    def setUp(self):
        test_context_menu.MenuTkTests.setUp(self)
        self.timer = TimerService(self.store, lambda value: None)
        self.app.plugins = SimpleNamespace(plugins={'productivity': SimpleNamespace(timer=self.timer)})

    def test_adjust_while_running_and_stale(self):
        self.timer.start(25)
        menu = self.open()
        strip = menu.timer_strip
        strip.controls[5].invoke()
        self.assertEqual(self.timer.current['minutes'], 30)
        strip.controls[-5].invoke()
        self.assertEqual(self.timer.current['minutes'], 25)
        self.timer.stop()
        self.timer.start(35)
        strip.controls[5].invoke()
        self.assertEqual(self.timer.current['minutes'], 35)
        self.assertIn('变化', strip.caption.cget('text'))
        menu.close()

    def test_paused_time_bounds_and_dpi(self):
        self.timer.start(5, kind='休息')
        self.timer.toggle_pause()
        for scale in (1, 1.5, 2):
            self.root.tk.call('tk', 'scaling', scale * 96 / 72)
            menu = self.open()
            strip = menu.timer_strip
            self.assertEqual(strip.controls[-5].cget('state'), 'disabled')
            self.assertIn('暂停', strip.caption.cget('text'))
            strip.controls[5].invoke()
            self.assertTrue(self.timer.current['paused'])
            self.assertGreater(self.timer.current['remaining'], 300)
            strip.controls[-5].invoke()
            self.assertGreaterEqual(strip.caption.winfo_width(), strip.caption.winfo_reqwidth())
            menu.close()
            self.assertIsNone(strip.job)
        self.timer.stop()
        self.timer.start(240)
        menu = self.open()
        strip = menu.timer_strip
        self.assertEqual(strip.controls[5].cget('state'), 'disabled')
        self.assertGreaterEqual(strip.caption.winfo_width(), strip.caption.winfo_reqwidth())
        menu.close()


class ClockTests(unittest.TestCase):
    def test_round_up(self):
        self.assertEqual(clock_text(3599.9), '1:00:00')
        self.assertEqual(clock_text(.1), '0:01')
