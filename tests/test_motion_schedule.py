import random
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from desktop_pet.services.motion import MotionSchedule
from plugins.companion.plugin import Plugin


class MotionTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.schedule = MotionSchedule(lambda: self.now, random.Random(19))
        self.state = dict(visible=True, focused=False, dnd=False, editing=False,
                          notificationBusy=False, preferences={})

    def tick(self, idle=0, unlocked=True, event=None):
        return self.schedule.decide(self.state, idle, unlocked, event)

    def test_intervals_and_clip_cooldowns(self):
        times = {}
        for self.now in range(7200):
            clip = self.tick()
            if clip:
                self.assertIn(clip, ['nod', 'think'])
                self.assertGreaterEqual(self.now-times.get(clip,-1000), self.schedule.cooldown[clip])
                times[clip] = self.now
                self.assertGreaterEqual(self.schedule.next_at-self.schedule.ends,100)
                self.assertLessEqual(self.schedule.next_at-self.schedule.ends,180)
        self.assertEqual(set(times),{'nod','think'})

    def test_return_only_once_after_long_absence(self):
        for n in (45, 290, 300, 601):
            self.now = n
            self.assertIsNone(self.tick(n))
        self.assertEqual(self.tick(), 'wave')
        self.now += 25
        self.assertIsNone(self.tick())
        self.tick(301)
        self.assertIsNone(self.tick())

    def test_quiet_conditions_and_no_catchup(self):
        for key,value in [('focused',True),('dnd',True),('visible',False),('editing',True)]:
            self.now += 500
            self.state[key] = value
            self.assertIsNone(self.tick())
            self.assertIsNone(self.tick(event='success'))
            self.state[key] = not value
            self.assertIsNone(self.tick())
        self.assertIsNone(self.tick(unlocked=False,event='success'))

    def test_manual_and_quiet_priority(self):
        self.now=190
        self.assertTrue(self.tick())
        self.state['focused']=True
        self.assertEqual(self.tick(),'idle')
        self.assertIsNone(self.tick())
        self.assertEqual(self.schedule.manual('wave'),'wave')
        self.assertIsNone(self.tick())
        self.state['focused']=False
        self.assertIsNone(self.tick(event='success'))
        self.assertEqual(self.schedule.manual('idle'),'idle')

    def test_hidden_character_never_polls_inputs_or_greets_on_unhide(self):
        host = SimpleNamespace(ready=True, state=Mock())
        app = SimpleNamespace(renderer=host, pet_hidden=True, renderer_context=Mock(return_value=self.state))
        plugin = Plugin(SimpleNamespace(app=app, add_action=Mock()))
        plugin.motion = self.schedule
        self.tick(301)
        self.now = 900
        with patch('plugins.companion.plugin.platform_win.idle_seconds') as idle, \
             patch('plugins.companion.plugin.platform_win.unlocked') as unlocked:
            plugin.tick(None)
            plugin.respond('success')
            app.renderer_context.assert_not_called()
            idle.assert_not_called()
            unlocked.assert_not_called()
        self.assertIsNone(self.tick())
        host.state.assert_not_called()

    def test_notification_does_not_compete_with_random_clip(self):
        self.state['notificationBusy']=True
        self.now=250
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(event='reminder'),'think')
        self.now+=4
        self.assertIsNone(self.tick(event='limit'))
        self.now+=20
        self.assertIsNone(self.tick(event='reminder'))
        self.assertEqual(self.tick(event='focus_end'),'nod')

    def test_delayed_start_only_extends_matching_clip_once(self):
        self.schedule.manual('wave')
        self.schedule.manual('nod')
        original = self.schedule.ends
        self.now = 1.3
        self.schedule.playback_started('wave')
        self.assertEqual(self.schedule.ends, original)
        self.schedule.playback_started('nod')
        self.now = 2.5
        self.schedule.playback_started('nod')
        self.assertAlmostEqual(self.schedule.ends, original + 1.3)
        self.assertAlmostEqual(self.schedule.block_until, original + 6.3)

    def test_options_are_independent(self):
        self.state['preferences']={'frequency':'high','actions':False}
        self.now=500
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(event='success'),'nod')
        self.state['preferences']={'frequency':'low','responses':False}
        self.assertEqual(self.tick(),'idle')
        self.assertIsNone(self.tick(event='break_end'))
        self.assertTrue(240 <= self.schedule.next_at-self.now <= 420)

    @patch('plugins.companion.plugin.platform_win.unlocked',return_value=True)
    @patch('plugins.companion.plugin.platform_win.idle_seconds',return_value=0)
    def test_plugin_responds_without_showing_hidden_window(self,*_):
        host=SimpleNamespace(ready=True,state=Mock())
        app=SimpleNamespace(renderer=host,renderer_context=lambda:self.state,set_pet_hidden=Mock())
        plugin=Plugin(SimpleNamespace(app=app,add_action=Mock()))
        plugin.motion=self.schedule
        plugin.respond('focus_end')
        host.state.assert_called_once_with(clip='nod')
        app.set_pet_hidden.assert_not_called()
        plugin.play('think')
        self.state['dnd']=True
        plugin.tick(None)
        host.state.assert_called_with(clip='think')
        self.assertEqual(host.state.call_count,2)
