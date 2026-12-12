from pathlib import Path
import unittest
from desktop_pet.companion import Dialogue

BASE = Path(__file__).resolve().parent.parent


class CompanionTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0

    def test_dialogue_cooldown_and_no_repeat(self):
        d = Dialogue(BASE/'assets/language/zh-CN.json',lambda:self.now)
        first = d.choose('click')
        self.assertIsNone(d.choose('click'))
        self.now = 21
        self.assertNotEqual(first,d.choose('click'))

    def test_important_line_can_bypass_cooldown(self):
        d = Dialogue(BASE/'assets/language/zh-CN.json',lambda:self.now)
        d.choose('click')
        self.assertIsNotNone(d.choose('reminder',force=True))

    def test_default_dialogue_covers_notifications(self):
        from desktop_pet.app import NOTIFICATION_EVENTS
        dialogue = Dialogue(BASE / 'assets/language/zh-CN.json')
        events = dialogue.data['events']
        self.assertEqual(sum(len(v['lines']) for v in events.values()), 50)
        self.assertTrue(set(NOTIFICATION_EVENTS.values()).issubset(events))
