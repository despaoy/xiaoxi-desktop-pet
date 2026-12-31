"""Exercise report transitions with no timer, network or notification surface."""
from datetime import datetime
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from desktop_pet.services.training_reports import TrainingReports


def experiment():
    return dict(filename='run.jsonl', config=dict(name='A', comparable=True, metric='val_acc'),
                goal=dict(metric='val_acc', value=81, unit='%', baseline=84, direction='max', epoch=9),
                log=dict(metrics=dict(epoch='10/100'), eta=61), records=[dict(run=1)],
                analysis=dict(best=dict(value=81), anomaly=''))


class TrainingReportsTests(TestCase):
    def setUp(self):
        self.values = {}
        store = SimpleNamespace(set=self.values.__setitem__, get=self.values.get)
        self.app = SimpleNamespace(store=store, notify=Mock(), motion_event=Mock())
        timer = patch('desktop_pet.services.training_reports.time.monotonic', return_value=100)
        self.clock = timer.start()
        self.addCleanup(timer.stop)
        self.job = experiment()
        self.jobs = {'log': self.job}
        self.service = TrainingReports(self.app)

    def tick(self, minute=0):
        self.service.tick(self.jobs, datetime(2026, 4, 2, 8, minute))

    def body(self):
        return self.app.notify.call_args.args[1]

    def test_options(self):
        for bad in (None, {'daily': '24:01'}, {'daily': '01:65'}, {'minutes': True},
                    {'minutes': 1441}, {'epochs': -1}, {'quiet': 1}, {'unknown': 1}):
            with self.assertRaises(ValueError):
                self.service.configure(bad)
        self.assertEqual(self.values, {})
        self.service.configure({'minutes': 30, 'epochs': 10, 'daily': '09:01'})
        self.assertEqual(TrainingReports(self.app).options, self.service.options)

    def test_sparse_epoch_and_time_coalesce(self):
        self.service.configure(dict(minutes=2, epochs=5))
        self.tick()
        self.clock.return_value += 120
        self.job['log']['metrics']['epoch'] = '17/100'
        self.tick()
        self.tick()
        self.app.notify.assert_called_once()
        self.assertIn('17/100', self.body())
        self.assertIn('@ epoch 9', self.body())
        self.assertIn('2 分钟', self.body())
        self.clock.return_value += 120
        self.tick()
        self.assertEqual(self.app.notify.call_count, 2)
        self.job['log']['metrics']['epoch'] = '22/100'
        self.tick()
        self.assertEqual(self.app.notify.call_count, 3)

    def test_baseline_and_cooldown(self):
        self.tick()
        best = self.job['analysis']['best']
        best['value'] = 85
        self.tick()
        self.assertIn('突破基准', self.body())
        best['value'] = 86
        self.tick()
        self.app.notify.assert_called_once()
        self.clock.return_value += 301
        self.service.notify(self.job, '达标', 'target')
        best['value'] = 87
        self.tick()
        self.assertEqual(self.app.notify.call_count, 2)
        self.clock.return_value += 305
        best['value'] = 50  # best rolled off the bounded window
        self.tick()
        best['value'] = 82
        self.tick()
        self.assertEqual(self.app.notify.call_count, 2)

    def test_lower_metric_and_reset(self):
        self.job['config']['metric'] = 'RMSE'
        self.job['goal'].update(metric='RMSE', direction='min', unit='', baseline=78)
        self.tick()
        self.job['analysis']['best']['value'] = 80
        self.tick()
        self.assertIn('刷新最佳', self.body())
        self.job['records'] = [dict(run=2)]
        self.job['analysis']['best']['value'] = 70
        self.tick()
        self.app.notify.assert_called_once()

    def test_quiet_merge_and_urgent(self):
        self.app.focused = True
        self.service.notify(self.job, '阶段', 'stage')
        self.service.notify(self.job, '刷新', 'best')
        self.service.notify(self.job, '完成', 'done')
        self.tick()
        self.app.notify.assert_not_called()
        self.app.focused = False
        self.app.pet_occluded = True
        self.tick()
        self.app.pet_occluded = False
        self.values['dnd'] = True
        self.tick()
        self.app.notify.assert_not_called()
        self.values['dnd'] = False
        self.tick()
        self.tick()
        self.app.notify.assert_called_once()
        self.assertIn('完成', self.body())
        self.assertNotIn('刷新', self.body())
        self.app.focused = True
        self.service.notify(self.job, '异常', 'failed')
        self.assertEqual(self.body(), '异常')
        self.app.motion_event.assert_not_called()
        self.app.focused = False
        self.service.notify(self.job, '完成', 'done')
        self.app.motion_event.assert_called_once_with('research_done')

    def test_disable_and_close_drop_pending(self):
        self.app.presence = SimpleNamespace(quiet=True)
        self.service.notify(self.job, '阶段', 'stage')
        self.job['config']['alerts'] = False
        self.app.presence.quiet = False
        self.tick()
        self.job['config']['alerts'] = True
        self.app.presence.quiet = True
        self.service.notify(self.job, '阶段', 'stage')
        self.service.tick({})
        self.app.presence.quiet = False
        self.tick()
        self.app.notify.assert_not_called()

    def test_daily_persistent_once(self):
        self.service.configure({'daily': '08:30'})
        self.tick(29)
        self.app.focused = True
        self.tick(31)
        self.app.notify.assert_not_called()
        self.app.focused = False
        self.tick(32)
        self.service = TrainingReports(self.app)
        self.assertIn('科研简报', self.service.digest)
        self.tick(33)
        self.app.notify.assert_called_once()
        self.service.tick(self.jobs, datetime(2026, 4, 3, 10, 30))
        self.assertEqual(self.app.notify.call_count, 2)

    def test_anomaly_transition(self):
        self.tick()
        self.app.focused = True
        self.job['analysis']['anomaly'] = '非有限值'
        self.tick()
        self.tick()
        self.app.notify.assert_called_once()
        self.job['analysis']['anomaly'] = ''
        self.tick()
        self.app.focused = False
        self.clock.return_value += 301
        self.job['analysis']['anomaly'] = '训练损失突增'
        self.tick()
        self.assertIn('训练损失突增', self.body())
        self.assertEqual(self.app.notify.call_count, 2)

    def test_baseline_bypasses_ordinary_cooldown(self):
        self.tick()
        self.job['analysis']['best']['value'] = 83
        self.tick()
        self.assertIn('刷新最佳', self.body())
        self.job['analysis']['best']['value'] = 85
        self.tick()
        self.assertIn('突破基准', self.body())
        self.assertEqual(self.app.notify.call_count, 2)

    def test_empty_log_waits_for_data(self):
        self.service.configure({'daily': '08:00', 'minutes': 1})
        self.jobs['log'] = dict(config={}, filename='empty', goal={}, log={'metrics': {}})
        self.tick()
        self.clock.return_value += 60
        self.tick(1)
        self.app.notify.assert_not_called()
        self.jobs['log'] = self.job
        self.job['analysis']['anomaly'] = '训练损失突增'
        self.tick(2)
        self.assertIn('最佳 81%', self.body())
        self.assertIn('训练损失突增', self.body())

    def test_speed_requires_sustained_increase_and_resets_on_disconnect(self):
        log = self.job['log']
        log['timestamp'] = 10
        self.tick()
        for i in range(7):
            log['metrics']['epoch'] = f'{12 + i*2}/100'
            log['timestamp'] += 10 if i < 5 else 24
            self.app.notify.assert_not_called()
            self.tick()
        self.assertIn('耗时', self.body())
        self.tick()
        self.app.notify.assert_called_once()
        self.job['fault'] = 'disconnected'
        self.tick()
        self.assertFalse(self.job.get('pace_warning'))
        del self.job['fault']
        log['timestamp'] += 600
        self.tick()
        self.assertFalse(self.job.get('pace_warning'))

    def test_memory_once_per_alias_ignores_physical_devices_and_lost_access(self):
        self.job['remote'] = 'LAB'
        self.jobs['log2'] = dict(experiment(), remote='lab')
        for i, used in enumerate((1024, 1050, 1024, 4096, 4160, 4800)):
            for job in self.jobs.values():
                job['log']['gpu'] = dict(time=str(i), devices=[dict(index='user', used=str(used))])
            if i < 5:
                self.app.notify.assert_not_called()
            self.tick()
            self.tick()
        self.app.notify.assert_called_once()
        self.assertIn('账户可见显存', self.body())
        self.assertNotIn('A ·', self.body())
        for job in self.jobs.values():
            job['log']['gpu'] = dict(time='6', devices=[dict(index='0', used='18000')])
        self.tick()
        self.assertFalse(self.service._hosts)
