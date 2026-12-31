"""No background callers when idle, no lost wakeups when a source is enabled."""
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from desktop_pet.services.research import Research


class ResearchIdleTests(TestCase):
    def setUp(self):
        self.app = SimpleNamespace(store={}, smoke=True)
        self.service = Research(self.app)
        self.addCleanup(self.service.close)

    def test_idle_keeps_opt_in_sources_independent(self):
        s = self.service
        with patch.object(s.reports, 'tick') as report, patch.object(s, '_sync') as sync, \
                patch.object(s, '_submit') as submit:
            s.tick(None)
            report.assert_not_called()
            sync.assert_not_called()
            submit.assert_not_called()
            s.enabled = True
            s.tick(None)
            self.assertEqual(submit.call_args.args[0], 'gpu')
            s.enabled = False
            s.ingress = Mock()
            s.ingress.drain.return_value = []
            s.projects.root = Path.cwd()
            with patch.object(s.projects, 'tick') as scan:
                s.tick(None)
                scan.assert_called_once()
                s.ingress.drain.assert_called_once()

    def test_dual_views_share_data_then_last_stop_drains_pending(self):
        s = self.service
        key = s._add(str(Path('a.log').absolute()), '', {})
        self.app.smoke = self.app.pet_hidden = self.app.pet_occluded = False
        self.app.qt = object()
        dock, compare = Mock(), Mock()
        s._dock, s.compare = dock, compare
        with patch.object(s, '_jobs', wraps=s._jobs) as build:
            s._sync()
            build.assert_called_once()
            self.assertIs(dock.sync.call_args.args[0], compare.set_jobs.call_args.args[0])
        generation = s._versions[key]
        s._pending.add(key)
        s.execute('research.stop', {'id': key})
        dock.close.assert_called_once()
        compare.close.assert_called_once()
        s._results.put((key, generation, {'error': 'late'}))
        s.tick(None)
        self.assertFalse(s._pending)
        self.assertFalse(s.snapshot()['jobs'])
