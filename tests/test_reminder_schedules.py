from datetime import datetime
import unittest
from desktop_pet.reminders import next_due


class ReminderScheduleTests(unittest.TestCase):
    def test_late_start_preserves_daily_clock(self):
        row={'due':'2026-10-23T09:30:00','repeat':'daily'}
        self.assertEqual(next_due(row,datetime(2026,10,26,11)),datetime(2026,10,27,9,30))

    def test_weekdays_skip_weekend_and_month_boundary(self):
        row={'due':'2026-10-30T09:30:00','repeat':'weekdays'}
        self.assertEqual(next_due(row,datetime(2026,10,30,9,30)),datetime(2026,11,2,9,30))

    def test_weekly_and_legacy_interval_skip_missed_occurrences(self):
        self.assertEqual(next_due({'due':'2026-10-23T09:30:00','repeat':'weekly'},datetime(2026,11,6,10)),datetime(2026,11,13,9,30))
        self.assertEqual(next_due({'due':'2026-10-23T09:30:00','interval':60},datetime(2026,10,23,12,5)),datetime(2026,10,23,12,30))
        self.assertIsNone(next_due({'due':'2026-10-23T09:30:00','interval':0},datetime(2026,10,23,12)))
