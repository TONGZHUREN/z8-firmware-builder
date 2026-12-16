# -*- coding: utf-8 -*-
"""快门声 WAV 生成器:把任意 PCM WAV 转码为相机可识别的标准快门声,并提供剪辑与校验。

标准(与固件 mark2_import.c 的解析器逐项一致):
  - RIFF/WAVE,little-endian,无尾随字节(RIFF 大小字段必须与文件实际大小一致)
  - fmt 块: PCM(1)、2 声道、48000 Hz、字节率 192000、块对齐 4、16-bit
  - data 块: 长度 > 0 且为 4 的倍数,<= 288000 字节(<= 1.5 秒)
  - 容器 <= 524288 字节,块数量 <= 512
"""
import struct
import wave
import numpy as np

TARGET_RATE = 48000
MS = TARGET_RATE // 1000            # 48 帧/毫秒
MAX_MS = 1500                        # 1.5 秒
MAX_PCM_BYTES = 288000               # 1500ms * 48kHz * 2ch * 2B
MAX_FILE_BYTES = 524288
MAX_CHUNKS = 512


def load_wav(path):
    """加载 PCM WAV(16/24/32-bit、1/2 声道、任意采样率)。

    返回 (float32 48kHz 立体声数组 (n,2), 源采样率)。
    """
    with wave.open(str(path), 'rb') as w:
        ch = w.getnchannels()
        sw = w.getsampwidth()
        rate = w.getframerate()
        raw = w.readframes(w.getnframes())
    if sw == 2:
        x = np.frombuffer(raw, dtype='<i2').astype(np.float32)
    elif sw == 3:
        a = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        x = (a[:, 0].astype(np.int32) | (a[:, 1].astype(np.int32) << 8)
             | (a[:, 2].astype(np.int32) << 16))
        x = ((x & 0x800000).astype(np.int32) * -2 + x).astype(np.float32)
    elif sw == 4:
        x = np.frombuffer(raw, dtype='<i4').astype(np.float32)
    else:
        raise ValueError('不支持的位深 %d(仅 16/24/32-bit PCM)' % sw)
    x = x.reshape(-1, ch)
    if ch == 1:
        x = np.repeat(x, 2, axis=1)
    elif ch != 2:
        raise ValueError('不支持的声道数 %d(仅 1/2)' % ch)
    if rate != TARGET_RATE:
        n = int(round(len(x) * TARGET_RATE / rate))
        idx = np.linspace(0.0, len(x) - 1.0, n)
        x = np.stack([np.interp(idx, np.arange(len(x)), x[:, c]) for c in range(2)], axis=1)
    return x, rate


def clip_encode(data, start_ms, length_ms, fade_ms=0.0, normalize=True):
    """取 [start_ms, start_ms+length_ms] 窗口,可选渐出/归一化,返回 int16 立体声 pcm bytes。"""
    start = int(round(start_ms * MS))
    length = int(round(length_ms * MS))
    seg = data[start:start + length].copy()
    if len(seg) < length:
        seg = np.vstack([seg, np.zeros((length - len(seg), 2), dtype=np.float32)])
    if fade_ms > 0:
        fo = min(int(round(fade_ms * MS)), len(seg))
        for i in range(fo):
            seg[len(seg) - 1 - i] *= i / fo
    if normalize:
        peak = np.abs(seg).max()
        if peak > 0:
            seg *= (32768 * 0.84) / peak   # -1.5 dBFS
    return np.clip(seg, -32768, 32767).astype('<i2').tobytes()


def write_wav(path, pcm):
    """写最小标准 RIFF WAV(48kHz 立体声 16-bit)。"""
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(TARGET_RATE)
        w.writeframes(pcm)


def validate_wav(path):
    """按固件解析器规则逐项检查,返回 dict(ok, checks)。"""
    checks = []
    try:
        raw = open(str(path), 'rb').read()
    except OSError as e:
        return dict(ok=False, error=str(e), checks=checks)

    def add(name, ok, detail=''):
        checks.append(dict(name=name, ok=bool(ok), detail=str(detail)))

    add('容器大小 <= 524288', len(raw) <= MAX_FILE_BYTES, '%d 字节' % len(raw))
    add('RIFF/WAVE 头', len(raw) >= 12 and raw[:4] == b'RIFF' and raw[8:12] == b'WAVE')
    if len(raw) >= 12:
        end = struct.unpack('<I', raw[4:8])[0] + 8
        add('RIFF 大小无尾随字节', end == len(raw), '声明 %d,实际 %d' % (end, len(raw)))

    pos, seen, chunks = 12, set(), 0
    while pos + 8 <= len(raw):
        chunks += 1
        cid = raw[pos:pos + 4]
        n = struct.unpack('<I', raw[pos + 4:pos + 8])[0]
        body = pos + 8
        padded = n + (n & 1)
        if body + n > len(raw):
            add('块未截断', False, cid.decode('latin1', 'replace'))
            break
        if cid == b'fmt ':
            seen.add('fmt')
            if body + 16 <= len(raw):
                tag, ch, rate, byte_rate, align, bits = struct.unpack('<HHIIHH', raw[body:body + 16])
                add('fmt: PCM 格式', tag == 1, 'tag=%d' % tag)
                add('fmt: 2 声道', ch == 2, 'ch=%d' % ch)
                add('fmt: 48000 Hz', rate == 48000, 'rate=%d' % rate)
                add('fmt: 字节率 192000', byte_rate == 192000, 'byte_rate=%d' % byte_rate)
                add('fmt: 块对齐 4', align == 4, 'align=%d' % align)
                add('fmt: 16-bit', bits == 16, 'bits=%d' % bits)
        elif cid == b'data':
            seen.add('data')
            add('data 长度 >0 且为 4 的倍数', n > 0 and n % 4 == 0, '%d 字节' % n)
            add('data <= 288000(<=1.5 秒)', n <= MAX_PCM_BYTES, '%d 字节(%.3f 秒)' % (n, n / 192000.0))
        pos = body + padded
    add('块数量 <= 512', chunks <= MAX_CHUNKS, '%d 块' % chunks)
    add('含 fmt + data', 'fmt' in seen and 'data' in seen, 'seen=%s' % sorted(seen))
    return dict(ok=all(c['ok'] for c in checks), checks=checks)


def max_start_ms(total_frames):
    """给定总帧数,返回起点滑块的最大值(至少留 1 帧)。"""
    return max(0.0, total_frames / MS - 0.02)


def max_length_ms(total_frames, start_ms):
    """给定总帧数与起点,返回可选最大时长(受 1.5 秒上限约束)。"""
    remaining = total_frames / MS - start_ms
    return max(0.02, min(MAX_MS, remaining))
