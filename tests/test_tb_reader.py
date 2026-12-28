"""Small, independent TFRecord fixtures for the optional TensorBoard adapter."""
import json
import struct
import unittest

from desktop_pet.services.tb_reader import read_events


def _int(n):
    return bytes([n]) if n < 128 else bytes([128 | (n & 127)]) + _int(n >> 7)


def _msg(key, value):
    return _int(key * 8 + 2) + _int(len(value)) + value


def _crc(data):
    value = 0xffffffff
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = value >> 1 ^ ((value & 1) * 0x82f63b78)
    crc = value ^ 0xffffffff
    return struct.pack('<I', ((crc >> 15) + ((crc & 32767) << 17) + 0xa282ead8) % 2**32)


def _frame(event):
    length = struct.pack('<Q', len(event))
    return length + _crc(length) + event + _crc(event)


def _event(step, *values):
    summary = b''.join(_msg(1, value) for value in values)
    return _frame(b'\x09' + struct.pack('<d', 123.5) +
                  (b'\x10' + _int(step) if step else b'') + _msg(5, summary))


def _simple(value):
    return _msg(1, b'train/loss') + b'\x15' + struct.pack('<f', value)


def _tensor(tag, dtype, content):
    return _msg(1, tag.encode()) + _msg(8, b'\x08' + _int(dtype) + content)


class TensorBoardTests(unittest.TestCase):
    def test_sparse_zero_step_simple_and_mixed_tensor_summaries(self):
        buf = _frame(_msg(3, b'brain.Event:2')) + _event(0, _simple(0)) + _event(140,
            _simple(.5), _tensor('val/Accuracy', 1, _msg(5, struct.pack('<f', .75))),
            _tensor('误差/RMSE', 2, _msg(4, struct.pack('<d', .025))),
            _tensor('iter', 9, _msg(10, _int(12000))))
        rows = read_events(buf)
        self.assertEqual([r['step'] for r in rows], [0, 140, 140, 140, 140])
        self.assertEqual([r['fields'] for r in rows], [{'train/loss': 0.}, {'train/loss': .5},
            {'val/Accuracy': .75}, {'误差/RMSE': .025}, {'iter': 12000}])
        self.assertEqual(rows[2]['phase'], 'val')
        self.assertEqual(json.loads(rows[0]['raw'])['wall_time'], 123.5)

    def test_half_integer_unpacked_and_nan(self):
        buf = _event(8, _tensor('half', 19, _msg(13, _int(0x3c00))),
            _tensor('bf16', 14, _msg(4, b'\x80\x3f')), _tensor('int', 3, b'\x38'+_int(2**64-4)),
            _tensor('val/avg', 2, b'\x31' + struct.pack('<d', .75)), _simple(float('nan')))
        rows = read_events(buf)
        self.assertEqual([next(iter(r['fields'].values())) for r in rows], [1., 1., -4, .75, 'nan'])
        json.dumps(rows, allow_nan=False)

    def test_partial_tail_crc_and_resync(self):
        record = _event(123, _simple(.125))
        for split in range(1, len(record)):
            self.assertEqual(read_events(record[:split]), [])
            self.assertEqual(len(read_events(record[split:] + record, truncated=True)), 1)
        for offset in (0, 9, 16, -2):
            buf = bytearray(record)
            buf[offset] ^= 8
            self.assertEqual(read_events(bytes(buf)), [])
            self.assertEqual(len(read_events(bytes(buf) + record)), 1)

    def test_ignore_binary_images_malformed_and_vectors(self):
        shape = _msg(2, _msg(2, b'\x08\x02'))
        buf = _frame(b'\x80'*40) + _frame(_msg(4, b'graph')) + _event(9,
            b'\x01', _msg(1, b'\xff'), _msg(1, b'image') + _msg(4, b'img'),
            _tensor('vector', 1, shape + _msg(5, struct.pack('<f', .1))),
            _tensor('unknown_rank', 1, _msg(2, b'\x18\x01') + _msg(4, struct.pack('<f', .1))),
            _tensor('multi', 1, _msg(5, b'\0'*8)), _tensor('tag', 1, b'\x2a\x09'),
            _tensor('text', 7, _msg(8, b'some data')), _simple(.03125))
        self.assertEqual([r['fields'] for r in read_events(buf)], [{'train/loss': .03125}])

    def test_bounded_tail(self):
        rows = read_events(b'\x1f' * 560000 + _event(8, _simple(1.)) * 600 + _event(21, _simple(2.)))
        self.assertEqual(len(rows), 512)
        self.assertEqual(rows[-1]['step'], 21)
