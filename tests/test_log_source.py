import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

from desktop_pet.services import log_source as source
from desktop_pet.services import remote_sample as remote


class LogSourceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)

    def test_sources_and_rejections(self):
        with patch.object(Path, 'read_text', return_value='Host lab\n'):
            for name in ['metrics.log', 'train.txt', 'run.out', 'a.json', 'b.jsonl', 'train.CSV',
                         'train.tsv', 'events.out.tfevents.1745034127.host.969.0']:
                source.validate_source(str(self.base / name))
                source.validate_source('/runs/' + name, 'lab')
            for name in ('image.png', 'x.py', 'tfevents.log.exe'):
                with self.assertRaises(ValueError):
                    source.validate_source(str(self.base / name))
                with self.assertRaises(ValueError):
                    source.validate_source('/runs/' + name, 'lab')
            for name in ('file.txt', '', None, 'foo\0bar.log', r'\\host\share\log.txt'):
                with self.assertRaises(ValueError):
                    source.validate_source(name)
            with self.assertRaises(ValueError):
                source.validate_source('/logs/test.csv', 'other')
        self.assertIn('error', source.sample(self.base / 'missing.log'))

    def test_tail_header_unchanged_append_and_rotation(self):
        path = self.base / 'summary.csv'
        content = b'\xef\xbb\xbfepoch,acc\r\n' + b'1,50\r\n' * 15000
        path.write_bytes(content)
        first = source.sample(path)
        self.assertEqual(first['header'], 'epoch,acc')
        self.assertEqual(first['data'], content[-65536:])
        self.assertEqual(first['offset'], len(content)-65536)
        self.assertIs(source.sample(path, '', first), first)
        with path.open('ab') as stream:
            stream.write(b'2,62\r\n')
        next_sample = source.sample(path, '', first)
        self.assertEqual(next_sample['data'], path.read_bytes()[-65536:])
        path.write_bytes(b'epoch,loss\n' + b'3,2\n'*30000)
        refreshed = source.sample(path, '', next_sample)
        self.assertEqual(refreshed['data'], path.read_bytes()[-65536:])
        self.assertEqual(refreshed['header'], 'epoch,loss')
        path.write_bytes(b'epoch,lr\n')
        self.assertEqual(source.sample(path, '', refreshed)['data'], b'epoch,lr\n')
        path.write_bytes(b'c'*9000+b'\n')
        self.assertIn('error', source.sample(path))

    def test_rewrite_with_same_suffix_is_not_an_append(self):
        path = self.base / 'results.log'
        repeated = b'2,0.4\n' * 60
        path.write_bytes(b'epoch,loss\n' + repeated)
        previous = source.sample(path)
        path.write_bytes(b'epoch,miou\n' + repeated + b'5,0.9\n')
        self.assertEqual(source.sample(path, '', previous)['data'], path.read_bytes())

    def test_partial_unicode_and_large_append(self):
        path = self.base / 'metrics.jsonl'
        content = '{"epoch":10,"备注":"完成"}\n'.encode()
        path.write_bytes(content[:-4])
        first = source.sample(path)
        with path.open('ab') as stream:
            stream.write(content[-4:])
        second = source.sample(path, '', first)
        self.assertEqual(second['data'], content)
        with path.open('ab') as stream:
            stream.write(b'X'*100000)
        self.assertEqual(source.sample(path, '', second)['data'], b'X'*65536)

    def probe(self, path, previous=None):
        setup = "import subprocess; subprocess.check_output=lambda *a, **kw: b'gpu'\n"
        if os.name == 'nt':
            setup += 'import os; os.O_NONBLOCK = os.O_BINARY\n'
        command = [sys.executable, '-c', setup + remote._PROBE, str(path)]
        if previous:
            command.extend(map(str, (previous['inode'], previous['size'],
                                      zlib.crc32(previous['data']))))
        packet = subprocess.check_output(command, timeout=5)
        return packet.replace(b'\r\n', b'\n', 1) if os.name == 'nt' else packet

    @patch.object(remote, 'validate_remote')
    def test_probe_incremental_roundtrip_and_changed_tail(self, validate):
        path = self.base / 'run.tsv'
        path.write_bytes(b'step\tloss\n' + b'1\t0.5\n'*14000)
        packet = self.probe(path)
        with patch.object(remote, '_sample', return_value=packet) as request:
            first = source.sample('/run.tsv', 'lab')
            self.assertEqual(first['header'], 'step\tloss')
            self.assertEqual(first['gpu'], '')
            self.assertEqual(first['data'], path.read_bytes()[-65536:])
            with path.open('ab') as stream:
                stream.write(b'2\t0.41\n')
            packet = self.probe(path, first)
            self.assertLess(len(packet), 200)
            request.return_value = packet
            self.assertIn('error', source.sample('/run.tsv', 'lab'))
            second = source.sample('/run.tsv', 'lab', first)
            self.assertEqual(second['data'], path.read_bytes()[-65536:])
            self.assertEqual(second['offset'], path.stat().st_size-65536)
            request.return_value = self.probe(path, second)
            self.assertEqual(source.sample('/run.tsv', 'lab', second), second)
            path.write_bytes(b'step\taccuracy\n' + b'5\t91\n'*18000)
            request.return_value = self.probe(path, second)
            self.assertEqual(source.sample('/run.tsv', 'lab', second)['data'], path.read_bytes()[-65536:])

    @patch.object(remote, 'validate_remote')
    def test_remote_table_without_csv_suffix(self, validate):
        path = self.base / 'train.out'
        path.write_bytes(b'epoch;score\n' + b'1;0.82\n' * 12000)
        with patch.object(remote, '_sample', return_value=self.probe(path)):
            result = source.sample('/train.out', 'lab')
        self.assertEqual(result['header'], 'epoch;score')
        self.assertEqual(result['data'], path.read_bytes()[-remote.WINDOW:])

    @patch.object(remote, 'validate_remote')
    def test_bad_packet(self, validate):
        with patch.object(remote, '_sample') as request:
            for packet in (b'X2 3 4 3 0 0 0\nabc', b'X2 3 2 0 0 0 3\n',
                           b'X2 3 1 0 0 9000 0\nx', b'X2 4 1000 0 0 0 999\nX'):
                request.return_value = packet
                self.assertIn('error', source.sample('/data.log', 'lab'))

    @patch.object(remote, 'validate_remote')
    def test_remote_rewrite_with_same_suffix(self, validate):
        path = self.base / 'run.log'
        repeated = b'2,0.4\n' * 100
        path.write_bytes(b'1,0.7\n' + repeated)
        with patch.object(remote, '_sample', return_value=self.probe(path)) as request:
            previous = source.sample('/run.log', 'lab')
            path.write_bytes(b'1,0.9\n' + repeated + b'3,0.3\n')
            request.return_value = self.probe(path, previous)
            result = source.sample('/run.log', 'lab', previous)
            self.assertEqual(result['data'], path.read_bytes())

    @patch.object(remote, 'validate_remote')
    def test_remote_only_returns_own_compute_memory(self, validate):
        path = self.base / 'train.log'
        path.write_bytes(b'epoch=9')
        setup = r"""
import os, subprocess, types
if os.name == 'nt':
    os.O_NONBLOCK = os.O_BINARY
os.getuid = lambda: 123
def owner(path):
    if path == b'/proc/15':
        raise PermissionError()
    assert path in (b'/proc/13', b'/proc/14')
    return types.SimpleNamespace(st_uid=123 if path == b'/proc/13' else 456)
os.stat = owner
def query(args, timeout, stderr):
    assert '--query-compute-apps=pid,used_memory' in args and timeout <= 3
    return b'13, 256\n14, 9182\n15, 832\n13, 512\n13, [N/A]\n'
subprocess.check_output = query
"""
        for extra, expected in (('', 'user,account,N/A,768,N/A,N/A'),
                                ('os.getuid = lambda: 789\n', ''),
                                ('def query(*a, **kw): raise PermissionError()\nsubprocess.check_output=query\n', '')):
            packet = subprocess.check_output([sys.executable, '-c', setup + extra + remote._PROBE,
                                              str(path)], timeout=5)
            with patch.object(remote, '_sample', return_value=packet.replace(b'\r\n', b'\n', 1)):
                result = source.sample('/train.log', 'lab')
            self.assertEqual(result['gpu'], expected)
            self.assertEqual(result['data'], b'epoch=9')
