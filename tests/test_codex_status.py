from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock

from desktop_pet.services.codex_status import CodexStatus, scan, latest_event


class TestCodexStatus(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.file = self.home / 'sessions' / 'rollout-1.jsonl'
        self.file.parent.mkdir()
        self.db = sqlite3.connect(self.home / 'state_5.sqlite')
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE threads(rollout_path, archived, agent_nickname, updated_at)')
        self.now = datetime.now(timezone.utc)
        self.db.execute('INSERT INTO threads VALUES(?,0,NULL,?)', (str(self.file),int(self.now.timestamp())))
        self.db.commit()

    def event(self, kind):
        return json.dumps(dict(timestamp=self.now.isoformat(), ordinal=1, type='event_msg',
            payload=dict(type=kind, message='sensitive'))).encode()

    def test_scan_recognizes_only_completed_event_lines(self):
        self.file.write_bytes(self.event('task_started') + b'\n' + self.event('task_complete'))
        state, error = scan(self.home, {}, self.now.timestamp())
        self.assertFalse(error)
        self.assertIn('running', str(state))
        with self.file.open('ab') as out:
            out.write(b'\n')
        state, _ = scan(self.home, state, self.now.timestamp())
        self.assertIn('done', str(state))
        self.assertNotIn('sensitive', str(state))
        self.assertNotIn('rollout', str(state))
        self.db.execute("UPDATE threads SET agent_nickname='worker'")
        self.db.commit()
        self.assertEqual(scan(self.home, state, self.now.timestamp())[0], {})

    def test_wait_and_failure(self):
        for name, expected in [('exec_approval_request', 'waiting'), ('task_failed', 'failed'),
                               ('turn_aborted', 'stopped')]:
            self.file.write_bytes(self.event(name)+b'\n')
            self.assertEqual(latest_event(self.file,0)[1][1], expected)

    def test_disabled_and_deduplicated(self):
        app = Mock()
        app.store.get.side_effect = lambda key, default: default
        service = CodexStatus(app)
        self.addCleanup(service.close)
        service.tick(self.now)
        self.assertIsNone(service._future)
        with self.assertRaises(ValueError):
            service.execute('codex.enabled', {'enabled': 1})
        service.execute('codex.enabled', {'enabled': True})
        service._next = float('inf')
        for count, state in [(0, 'done'), (1, 'waiting'), (1, 'waiting'), (2, 'failed')]:
            future = Mock()
            future.result.return_value = ({'a': (3, (self.now.timestamp(),state))}, '')
            service._future = future
            service.tick(self.now)
            self.assertEqual(app.notify.call_count, count)
            service._since = self.now.timestamp()-1
        self.assertEqual(app.motion_event.call_args.args, ('codex_error',))
        service.execute('codex.enabled', {'enabled': False})
        self.assertFalse(service.snapshot()['rows'])

    def test_start_preserved_and_directory_redacted(self):
        self.db.execute("ALTER TABLE threads ADD COLUMN cwd")
        self.db.execute("UPDATE threads SET cwd = ?", ('/private/name/Project-X',))
        self.db.commit()
        self.file.write_bytes(self.event('turn_started') + b'\n')
        at = self.now.timestamp()
        records, _ = scan(self.home, {}, at)
        self.now = datetime.fromtimestamp(at + 30, timezone.utc)
        with self.file.open('ab') as out:
            out.write(self.event('task_complete') + b'\n')
        records, _ = scan(self.home, records, at + 30)
        event = next(iter(records.values()))[1]
        self.assertEqual(event, (at + 30, 'done', at, 'Project-X'))
        self.assertNotIn('private', str(records))

    def test_waiting_precedes_recent_completions_and_stale(self):
        service = CodexStatus(Mock())
        self.addCleanup(service.close)
        at = self.now.timestamp()
        service._records = {str(i): (1, (at - i, 'done')) for i in range(8)}
        service._records.update(wait=(1, (at - 40, 'waiting')), old=(1, (at - 3600, 'running')))
        data = service.snapshot()
        self.assertEqual(data['rows'][0]['id'], 'wait')
        self.assertEqual(data['counts']['stale'], 1)
        self.assertEqual(data['counts']['done'], 8)

    def test_panel_filter_and_reset(self):
        import test_qt_hub
        from desktop_pet.qt_hub.codex_panel import CodexPanel
        qt = test_qt_hub.QApplication.instance() or test_qt_hub.QApplication([])
        panel = CodexPanel(Mock(is_pending=Mock(return_value=False)))
        self.addCleanup(panel.deleteLater)
        rows = [dict(id='abcde', at=self.now.timestamp(), state=state)
                for state in ('waiting', 'done')]
        panel.update_snapshot({'codex': dict(enabled=True, rows=rows)})
        panel.filter.setCurrentIndex(panel.filter.findData('done'))
        qt.processEvents()
        self.assertEqual(panel.cards[0].status.text(), '已完成')
        self.assertTrue(panel.cards[1].isHidden())
        panel.update_snapshot({'codex': dict(enabled=False)})
        self.assertTrue(panel.cards[0].isHidden())
        self.assertEqual(panel.filter.currentIndex(), 0)
