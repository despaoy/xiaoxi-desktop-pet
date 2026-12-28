"""Bounded TensorBoard scalar reader. No TensorFlow runtime or protobuf dependency.

Reads TFRecord-framed tensorflow.Event summaries only. Unknown protobuf fields are
skipped; graph data, histograms and non-scalar tensors never enter the UI.
"""
from collections import deque
import json
import math
import re
import struct


def _entry(value):
    for _ in range(8):
        value = (value >> 1) ^ (0x82F63B78 if value & 1 else 0)
    return value


_CRC32C = tuple(map(_entry, range(256)))
_WINDOW = 512 * 1024
# Nonzero little-endian size below 2**24. Avoid byte-by-byte Python scanning
# through long blocks of zeroes inside image, histogram or graph payloads.
_HEADER = re.compile(rb'(?=[\x01-\xff]..\0{5}|\0[\x01-\xff].\0{5}|\0\0[\x01-\xff]\0{5})', re.S)


def _masked_crc(data):
    crc = 0xffffffff
    for byte in data:
        crc = _CRC32C[(crc ^ byte) & 255] ^ (crc >> 8)
    crc ^= 0xffffffff
    return (((crc >> 15) | (crc << 17)) + 0xa282ead8) & 0xffffffff


def _records(data):
    # The window may start inside a previous record. Scan for plausible
    # little-endian lengths, then verify both TFRecord checksums before decoding.
    buf = memoryview(data)
    pos = 0
    while pos + 16 <= len(data):
        match = _HEADER.search(data, pos)
        if match is None:
            return
        start = match.start()
        pos = start + 1
        size = struct.unpack_from('<Q', buf, start)[0]
        end = start + 12 + size
        if end + 4 > len(data):
            continue
        if _masked_crc(buf[start:start+8]) != struct.unpack_from('<I', buf, start+8)[0]:
            continue
        payload = buf[start+12:end]
        if _masked_crc(payload) == struct.unpack_from('<I', buf, end)[0]:
            yield payload
            pos = end + 4


def _varint(buf, pos):
    value = 0
    for shift in range(0, 64, 7):
        if pos >= len(buf) or (shift == 63 and buf[pos] > 1):
            raise ValueError
        byte = buf[pos]
        pos += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
    raise ValueError


def _fields(buf):
    """Yield (field number, protobuf wire type) with an int or a borrowed slice."""
    pos = 0
    while pos < len(buf):
        key, pos = _varint(buf, pos)
        number, wire = key >> 3, key & 7
        if not 0 < number < 2**29:
            raise ValueError
        if wire == 0:
            value, pos = _varint(buf, pos)
        else:
            if wire == 2:
                size, pos = _varint(buf, pos)
            elif wire in (1, 5):
                size = 8 if wire == 1 else 4
            else:
                raise ValueError
            if pos + size > len(buf):
                raise ValueError
            value = buf[pos:pos+size]
            pos += size
        yield (number, wire), value


# TensorFlow DataType -> scalar storage format and TensorProto field.
_TYPES = {1: ('f', 5), 2: ('d', 6), 3: ('i', 7), 4: ('B', 7), 5: ('h', 7),
          6: ('b', 7), 9: ('q', 10), 14: ('H', 13), 17: ('H', 7),
          19: ('e', 13), 22: ('I', 16), 23: ('Q', 17)}


def _tensor(buf):
    fields = dict(_fields(buf))
    dtype = fields.get((1, 0))
    if dtype not in _TYPES:
        return None
    for key, dim in _fields(fields.get((2, 2), b'')):
        if key == (3, 0) and dim:  # unknown rank
            return None
        if key == (2, 2) and dict(_fields(dim)).get((1, 0)) != 1:
            return None
    fmt, field = _TYPES[dtype]
    # Scalars can be tensor_content, or a single packed/unpacked typed value.
    raw = fields.get((4, 2))
    if not raw:
        if dtype in (1, 2):
            raw = fields.get((field, 2), fields.get((field, 5 if dtype == 1 else 1)))
        else:
            value = fields.get((field, 0))
            if value is None:
                packed = fields.get((field, 2), b'')
                value, end = _varint(packed, 0)
                if end != len(packed):
                    return None
            size = struct.calcsize('<' + fmt)
            raw = (value & ((1 << (size * 8)) - 1)).to_bytes(size, 'little')
    if raw is None or len(raw) != struct.calcsize('<' + fmt):
        return None
    if dtype == 14:  # bfloat16 stores the high half of a float32
        return struct.unpack('<f', b'\0\0' + bytes(raw))[0]
    return struct.unpack('<' + fmt, raw)[0]


def _scalar(buf, step, timestamp):
    fields = dict(_fields(buf))
    tag = fields.get((1, 2))
    if not tag or len(tag) > 256:
        return None
    tag = bytes(tag).decode('utf8')
    if not tag.isprintable() or not tag.strip():
        return None
    if (2, 5) in fields:
        value = struct.unpack('<f', fields[2, 5])[0]
    elif (8, 2) in fields:
        value = _tensor(fields[8, 2])
    else:
        return None
    if value is None:
        return None
    if not math.isfinite(value):
        value = str(value)
    prefix = tag.partition('/')[0].lower()
    phase = prefix if prefix in ('train', 'val', 'test', 'eval') else 'scalar'
    raw = json.dumps(dict(step=step, wall_time=timestamp, tag=tag, value=value), ensure_ascii=False)
    return dict(epoch=None, step=step, fields={tag: value}, raw=raw, phase=phase, run='')


def read_events(data: bytes, truncated=False) -> list[dict]:
    """Return at most 512 recent scalars. Resynchronization also handles truncated tails."""
    result = deque(maxlen=512)
    for payload in _records(data[-_WINDOW:]):
        try:
            event = dict(_fields(payload))
            step = event.get((2, 0), 0)  # Proto3 omits zero.
            if step >= 2**63 or (5, 2) not in event:
                continue
            stamp = struct.unpack('<d', event[1, 1])[0] if (1, 1) in event else None
            if stamp is not None and not math.isfinite(stamp):
                continue
            for key, buf in _fields(event[5, 2]):
                if key == (1, 2):
                    try:
                        item = _scalar(buf, step, stamp)
                    except ValueError:
                        continue
                    if item:
                        result.append(item)
        except ValueError:
            continue
    return list(result)
