from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from desktop_pet.services import log_source, remote_sample as remote


class BatchTests(unittest.TestCase):
    @patch.object(Path, 'read_text', return_value='Host lab\n')
    @patch.object(remote, '_request')
    def test_one_probe_independent_logs_and_deltas(self, request, config):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            a, b, c = (folder / f for f in ('a.log', 'b.csv', 'c.tsv'))
            a.write_bytes(b'X' * 90000)
            b.write_bytes(b'epoch,acc\n1,.75\n')
            c.write_bytes(b'X' * 8193)
            setup = """
import os, subprocess, types
if os.name == 'nt':
    os.O_NONBLOCK = os.O_BINARY
os.getuid = lambda: 42
os.stat = lambda path: types.SimpleNamespace(st_uid=42 if path == b'/proc/6' else 47)
def once(*a, **kw):
    assert not hasattr(once, 'called')
    once.called = True
    return b'6, 122\\n10, 800\\n'
subprocess.check_output = once
"""
            packets = []

            def local(alias, args, count):
                self.assertEqual((alias, count), ('lab', 4))
                args = [str(folder / v[1:]) if v.startswith('/') else v for v in args]
                packet = subprocess.check_output([sys.executable, '-B', '-c', setup+remote._PROBE, *args], timeout=5)
                packets.append(packet)
                return packet

            request.side_effect = local
            paths = ['/a.log', '/missing.log', '/b.csv', '/c.tsv']
            first = log_source.sample_many('lab', [(p, None) for p in paths])
            request.assert_called_once()
            self.assertEqual(first[0]['offset'], 90000 - remote.WINDOW)
            self.assertEqual(first[0]['gpu'], 'user,account,N/A,122,N/A,N/A')
            self.assertIn('error', first[1])
            self.assertEqual(first[2]['header'], 'epoch,acc')
            self.assertEqual(first[2]['gpu'], first[0]['gpu'])
            self.assertIn('表头', first[3]['error'])
            with a.open('ab') as f:
                f.write(b'finished\n')
            with b.open('ab') as f:
                f.write(b'2,.80\n')
            (folder / 'missing.log').write_bytes(b'available')
            second = log_source.sample_many('lab', list(zip(paths, first)))
            self.assertEqual(request.call_count, 2)
            self.assertLess(len(packets[-1]), 512)
            for i in range(3):
                self.assertEqual(second[i]['data'], (folder / paths[i][1:]).read_bytes()[-remote.WINDOW:])

    @patch.object(Path, 'read_text', return_value='Host lab\n')
    @patch.object(remote, '_request')
    def test_invalid_paths_never_sent_and_bad_framing(self, request, config):
        sources = [('/a.log', None), ('/b;bad.log', None), ('/c.log', None)]
        for alias in ('root@lab', 'other'):
            self.assertTrue(all('error' in x for x in log_source.sample_many(alias, sources)))
        request.assert_not_called()
        for raw in (b'4\nERR', b'3\nERR3\nERRjunk', b'3\nERR', b'100000\n', b'no\n'):
            request.return_value = raw
            results = log_source.sample_many('lab', sources)
            self.assertIn('格式异常', results[0]['error'])
            self.assertIn('路径', results[1]['error'])
            self.assertNotIn('/b;bad.log', request.call_args.args[1])
            self.assertIn('格式异常', results[2]['error'])
        request.side_effect = OSError('private')
        self.assertNotIn('private', str(log_source.sample_many('lab', sources)))

    @patch.object(log_source, 'sample')
    def test_single_source(self, sample):
        self.assertEqual(log_source.sample_many('lab', [('/a.log', None)]), [sample.return_value])
        sample.assert_called_once_with('/a.log', 'lab', None)

    @patch.object(Path, 'read_text', return_value='Host lab\n')
    def test_single_remote_error_and_recovery(self, config):
        # The same job switches between single and batch mode during backoff.
        setup = """import os, subprocess
if os.name == 'nt':
    os.O_NONBLOCK = os.O_BINARY
subprocess.check_output = lambda *a, **kw: b''
"""
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'train.csv'
            for data, expected in ((None, '读取权限'), (b'x'*8193, '表头'), (b'x,y\n1,2\n', None)):
                if data:
                    target.write_bytes(data)
                frame = subprocess.check_output([sys.executable, '-B', '-c', setup + remote._PROBE,
                                                 str(target)], timeout=5)
                with patch.object(subprocess, 'Popen') as popen:
                    proc = popen.return_value.__enter__.return_value
                    proc.stdout.read.return_value = frame
                    proc.wait.return_value = 0
                    result = log_source.sample('/train.csv', 'lab')
                if expected:
                    self.assertIn(expected, result['error'])
                else:
                    self.assertEqual(result['data'], data)
