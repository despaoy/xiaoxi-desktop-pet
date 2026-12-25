import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from desktop_pet.services import remote_sample as remote


class RemoteTests(unittest.TestCase):
    def setUp(self):
        home = patch.object(Path, 'home', return_value=Path('dummy'))
        home.start()
        self.addCleanup(home.stop)
        config = patch.object(Path, 'read_text', return_value='Host *\nHost lab lab2 # private\n')
        config.start()
        self.addCleanup(config.stop)

    @patch.object(remote, '_sample')
    def test_only_explicit_alias_and_log(self, sample):
        for alias in ['127.0.0.1', '-oProxyCommand=echo', 'root@lab', 'private', 'unlisted', None]:
            self.assertIn('error', remote.read_remote(alias, '/job/run.log'))
        for path in ['x.log', '/a/../x.log', '/a;x.log', '/a/$(date).log', '/x.log\n', '/a.exe', None]:
            self.assertIn('error', remote.read_remote('lab', path))
        sample.assert_not_called()

    @patch.object(subprocess, 'Popen')
    def test_ssh_options_and_packet(self, popen):
        proc = popen.return_value.__enter__.return_value
        proc.stdout.read.return_value = b'X1 45 6 101 4\nGPU\nloss=1'
        proc.wait.return_value = 0
        self.assertEqual(remote.read_remote('lab2', '/job/test.log'),
                         dict(inode=45, size=6, mtime=101, data=b'loss=1', gpu='GPU\n'))
        args = popen.call_args.args[0]
        self.assertIn('-oStrictHostKeyChecking=yes', args)
        self.assertIn('-oBatchMode=yes', args)
        self.assertEqual(args[-2], 'lab2')
        proc.stdout.read.return_value = b'X1 45 6 101 0\nshort'
        self.assertIn('error', remote.read_remote('lab', '/job/test.log'))
        proc.stdout.read.return_value = b'a' * 75000
        self.assertIn('error', remote.read_remote('lab', '/job/test.log'))
        proc.kill.assert_called_once()
        popen.side_effect = OSError('private')
        self.assertNotIn('private', remote.read_remote('lab', '/job/test.log')['error'])


    def test_probe_bounded_without_gpu(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'test.log'
            log.write_bytes(b'x' * 70000)
            # Simulate Linux file flags on Windows and avoid invoking host driver utilities.
            setup = "import subprocess; subprocess.check_output = lambda *a, **kw: b''\n"
            if os.name == 'nt':
                setup += 'import os; os.O_NONBLOCK = os.O_BINARY\n'
            result = subprocess.check_output([sys.executable, '-c', setup + remote._PROBE, str(log)],
                                             timeout=5)
            self.assertEqual(result.split(b'\n', 1)[1], b'x' * 65536)
