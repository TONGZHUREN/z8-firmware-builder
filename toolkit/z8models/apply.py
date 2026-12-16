# -*- coding: utf-8 -*-
"""IPU subject-detection model bodies (optimized weights by YCX81).

The Z8 EG holds one PCNNP container per subject type. Each optimized file in
``models/`` is a 64-byte ``Z8M1`` wrapper plus a body that is byte-length equal
to the stock body, so swapping is a whole-body overwrite: no length field, no
record header, no index table changes. Only the EG CRC16 is recomputed.

The bird record has four mutually exclusive weight variants (V2 / V3 / V3_CAL /
V4); they share the same record layout, so only one may be selected at a time.

Source of the weights: https://github.com/YCX81/expeed7-models
(``optimized_models/ipu/``). The record offsets/lengths below are fixed
properties of the Z8 C 3.11 EG layout, cross-checked against the stock record
headers before anything is written.
"""
import binascii
import hashlib
import struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_DIR = HERE.parent / 'models'

AUTHOR = 'YCX81'
SOURCE = 'https://github.com/YCX81/expeed7-models'

BIRD_RECORD = dict(offset=0x21B0000, header=0xB0, body=1543726, total=1543904,
                   header_sha256='5f380e8579fa7c36bf962ad3c6ab1666aaaea5a7dd4f3f935e14754a8607eb07')

# Non-bird subject models (each independent checkbox).
# key -> (label, file, EG record offset, header bytes, body bytes, total bytes,
#         stock header SHA-256, optimized file SHA-256)
MODELS = {
    '700': dict(label='人 People', file='PCNNP700.BIN', offset=0x1ED0000,
                header=0xF0, body=1300972, total=1301216,
                header_sha256='448b99b1d227bad73e07b46685d3df30282aec9a1c189587de15c78dbb9ada1b',
                file_sha256='f5b0800857bbe9aacd9e4ae0ff8da704c2f79c941d11779a7a06bc94450df556'),
    '740': dict(label='动物 Animal', file='PCNNP740.BIN', offset=0x2090000,
                header=0xB0, body=1165636, total=1165824,
                header_sha256='389c45dbc25b2bb129dbf40afde74b7a39916e9883daed6f0a54a892aeee89f2',
                file_sha256='7601c2aa6877a81c729c79a21ca12973ab5905f1f440818b9fd9cb29e3d15d1b'),
    '750': dict(label='车辆 Vehicle (CAL)', file='PCNNP750_CAL.BIN', offset=0x2330000,
                header=0xB0, body=1130110, total=1130288,
                header_sha256='2ca1da3d55754cb28b5834d352f336b0a3ab28fe1023d43263d8fbb6be39b4e6',
                file_sha256='a5f1bb540d83d3dc44338e595feca75d4634e9330ff0986d0fc70d9d7f150d0c'),
    '754': dict(label='飞机 Airplane', file='PCNNP754.BIN', offset=0x2450000,
                header=0xB0, body=1540550, total=1540736,
                header_sha256='d22684025b36eb43626b2cce08b8cb07e34c19cafb792575d5a398fd4b4dcfae',
                file_sha256='ebfdf5c2a568799c7ecc74f3bfd0fadc8c0f325c96d1368c0e90c8034b332682'),
}

# Bird variants (mutually exclusive radio selection; none = stock weights).
BIRD_MODELS = {
    'V2': dict(label='鸟 Bird V2（高召回 / 开阔远距）', file='PCNNP744_V2.BIN',
               offset=BIRD_RECORD['offset'], header=BIRD_RECORD['header'],
               body=BIRD_RECORD['body'], total=BIRD_RECORD['total'],
               header_sha256=BIRD_RECORD['header_sha256'],
               file_sha256='608ef3d22fa15d9b7522d21735b3a87d3e41c13ae103de785b6c32a41c6b2196'),
    'V3': dict(label='鸟 Bird V3（极低误报）', file='PCNNP744_V3.BIN',
               offset=BIRD_RECORD['offset'], header=BIRD_RECORD['header'],
               body=BIRD_RECORD['body'], total=BIRD_RECORD['total'],
               header_sha256=BIRD_RECORD['header_sha256'],
               file_sha256='76ac843ec014c259cb7078922aa7890ba89bbc3367da5d83ed853858c3ed2543'),
    'V3_CAL': dict(label='鸟 Bird V3_CAL（极限锁眼 / 阈值校准）', file='PCNNP744_V3_CAL.BIN',
                   offset=BIRD_RECORD['offset'], header=BIRD_RECORD['header'],
                   body=BIRD_RECORD['body'], total=BIRD_RECORD['total'],
                   header_sha256=BIRD_RECORD['header_sha256'],
                   file_sha256='8b1d904215e7e967e6b18e6097d199f826082a3f5f0309a88f6617147f927205'),
    'V4': dict(label='鸟 Bird V4（姿态均衡 / 默认推荐）', file='PCNNP744_V4.BIN',
               offset=BIRD_RECORD['offset'], header=BIRD_RECORD['header'],
               body=BIRD_RECORD['body'], total=BIRD_RECORD['total'],
               header_sha256=BIRD_RECORD['header_sha256'],
               file_sha256='e8bdffbbd230db63e8e8d451afa4377cdabfc5ac3d24ea759d97af158d12694a'),
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def available(models_dir=None):
    """Return the non-bird keys whose model file is present and hash-correct."""
    d = Path(models_dir) if models_dir else DEFAULT_DIR
    out = []
    for key, spec in MODELS.items():
        p = d / spec['file']
        try:
            ok = p.is_file() and p.stat().st_size == spec['body'] + 0x40 and sha(p.read_bytes()) == spec['file_sha256']
        except OSError:
            ok = False
        if ok:
            out.append(key)
    return out


def available_bird(models_dir=None):
    """Return the bird variant names whose model file is present and hash-correct."""
    d = Path(models_dir) if models_dir else DEFAULT_DIR
    out = []
    for key, spec in BIRD_MODELS.items():
        p = d / spec['file']
        try:
            ok = p.is_file() and p.stat().st_size == spec['body'] + 0x40 and sha(p.read_bytes()) == spec['file_sha256']
        except OSError:
            ok = False
        if ok:
            out.append(key)
    return out


def _swap(eg, key, spec, d, kind):
    path = d / spec['file']
    if not path.is_file():
        raise ValueError('Missing model file: %s (see models/README.md)' % path)
    raw = path.read_bytes()
    if len(raw) != spec['body'] + 0x40:
        raise ValueError('%s is %d bytes, expected %d (Z8M1 header + body)'
                         % (path.name, len(raw), spec['body'] + 0x40))
    if sha(raw) != spec['file_sha256']:
        raise ValueError('%s fails its SHA-256 check; re-download it from %s' % (path.name, SOURCE))

    off = spec['offset']
    header = bytes(eg[off:off + spec['header']])
    if header[:5] != b'PCNNP':
        raise ValueError('%s: no PCNNP record at EG 0x%x' % (path.name, off))
    got = (struct.unpack_from('<I', header, 0x18)[0],
           struct.unpack_from('<I', header, 0x20)[0],
           struct.unpack_from('<I', header, 0x28)[0])
    if got != (spec['header'], spec['body'], spec['total']):
        raise ValueError('%s: record header %r does not match %r'
                         % (path.name, got, (spec['header'], spec['body'], spec['total'])))
    if sha(header) != spec['header_sha256']:
        raise ValueError('%s: record header differs from the stock C 3.11 layout; '
                         'this image was already modified there' % path.name)

    new_body = raw[0x40:]
    start = off + spec['header']
    cur = bytes(eg[start:start + spec['body']])
    diff = sum(1 for a, b in zip(cur, new_body) if a != b)
    eg[start:start + spec['body']] = new_body
    entry = dict(key=key, kind=kind, label=spec['label'], file=path.name,
                 record_offset='0x%X' % off, body_offset='0x%X' % spec['header'],
                 body_bytes=spec['body'], diff_bytes=diff,
                 file_sha256=spec['file_sha256'], body_sha256=sha(new_body))
    return entry, (start, start + spec['body'])


def apply(eg, keys, models_dir=None, bird=None):
    """Overwrite the selected model bodies in ``eg`` and fix the EG CRC.

    ``keys`` selects non-bird models; ``bird`` selects at most one bird variant
    (V2 / V3 / V3_CAL / V4). Returns (new_eg, report, spans). ``spans`` are
    EG-relative (start, end) windows for the independent verifier.
    """
    d = Path(models_dir) if models_dir else DEFAULT_DIR
    eg = bytearray(eg)
    spans = []
    entries = []
    for key in keys:
        if key not in MODELS:
            raise ValueError('Unknown model key %r (choose from %s)' % (key, ', '.join(MODELS)))
        entry, span = _swap(eg, key, MODELS[key], d, 'subject')
        entries.append(entry)
        spans.append(span)

    if bird:
        if bird not in BIRD_MODELS:
            raise ValueError('Unknown bird model %r (choose from %s)' % (bird, ', '.join(BIRD_MODELS)))
        entry, span = _swap(eg, bird, BIRD_MODELS[bird], d, 'bird')
        entries.append(entry)
        spans.append(span)

    eg[-2:] = binascii.crc_hqx(bytes(eg[:-2]), 0).to_bytes(2, 'big')
    if binascii.crc_hqx(bytes(eg), 0) != 0:
        raise ValueError('EG CRC does not verify after the model swap')

    report = dict(author=AUTHOR, source=SOURCE, models=entries, bird_model=bird,
                  eg_sha256_after=sha(bytes(eg)), eg_bytes=len(eg))
    return bytes(eg), report, sorted(spans)
