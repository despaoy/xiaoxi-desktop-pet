from datetime import datetime, timedelta
import unittest

import test_hub_backend
from desktop_pet.services.timer import TimerService


class TimerAdjustmentTests(unittest.TestCase):
    tearDown = test_hub_backend.BackendTests.tearDown

    def setUp(self):
        test_hub_backend.BackendTests.setUp(self)
        self.now = datetime(2026, 10, 24, 10)
        self.timer = self.productivity.timer
        self.timer.clock = lambda: self.now
        self.call = self.backend.execute

    def test_live_and_paused_adjustments_preserve_elapsed(self):
        self.call('timer.start', {'minutes': 33})
        self.now += timedelta(minutes=12, seconds=5)
        revision = self.timer.revision
        self.call('timer.adjust', {'delta': 5, 'timer_revision': revision})
        self.assertEqual(self.timer.current['minutes'], 38)
        self.assertEqual(self.timer.current['due'], '2026-10-24T10:38:00')
        with self.assertRaises(ValueError):
            self.call('timer.adjust', {'delta': 5, 'timer_revision': revision})
        self.call('timer.pause')
        self.now += timedelta(minutes=30)
        self.call('timer.adjust', {'delta': -5})
        self.assertTrue(self.timer.current['paused'])
        self.assertEqual(self.timer.current['remaining'], 1255)
        self.call('timer.resume')
        self.call('timer.adjust', {'delta': 5})
        self.now += timedelta(seconds=1555)
        self.assertEqual(self.timer.complete_due()[0]['minutes'], 38)
        self.assertEqual(self.store.event_sum('2026-10-24', 'focus_planned_minutes'), 38)
        self.assertEqual(self.timer.options['focus'], 33)
        self.productivity.focus_action()
        self.assertEqual(self.timer.current['minutes'], 33)

    def test_options_survive_restart_and_stay_separate(self):
        options = dict(focus=33, focus_presets=[7, 15, 30, 47], break_presets=[3, 7, 10, 13])
        self.call('timer.configure', options)
        self.assertIn('33', self.productivity.focus_label())
        self.call('timer.break', {'minutes': 10})
        self.call('timer.adjust', {'delta': 5})
        self.call('timer.stop')
        self.assertEqual(TimerService.read_options(self.store), {**options, 'break': 10})
        self.call('timer.break')
        self.assertEqual(self.timer.current['minutes'], 10)
        self.call('timer.stop')
        self.call('timer.start')
        self.assertEqual(self.timer.current['minutes'], 33)

    def test_refused_adjustments_leave_state_intact(self):
        self.timer.start(240)
        revision = self.timer.revision
        self.now += timedelta(minutes=235)
        for delta in (True, 5, -5, 1, 0, '5'):
            with self.assertRaises(ValueError):
                self.timer.adjust(delta)
        self.assertEqual(revision, self.timer.revision)
        self.timer.stop()
        self.timer.start(1)
        self.now += timedelta(minutes=1)
        with self.assertRaises(ValueError):
            self.timer.adjust(5)
        self.assertTrue(self.timer.complete_due())

    def test_invalid_options_do_not_partially_write(self):
        original = self.timer.options
        for changes in ({'focus': False}, {'focus': 0}, {'break': 61}, {'unknown': 0},
                        {'focus': 40, 'break_presets': [5, 10, 15, 61]},
                        {'focus_presets': [1, 2, 3]}, {'focus_presets': [1, 1, 2, 3]}):
            with self.assertRaises(ValueError):
                self.call('timer.configure', changes)
        with self.assertRaises(ValueError):
            self.call('timer.break', {'minutes': None})
        self.assertEqual(self.timer.options, original)
