"""Z8 单点 AF 拍摄对象侦测层（v36-lite 配方）。

功能作者：South-Bridge <https://github.com/South-Bridge/z8-single-point-subject-detection>
配方版本：v36-lite（resident core 1,552 B，无 Fenestra 运行时）

在**官方 C3.11 派生的 EG** 上原地写入 39 个 spans、26 条定点补丁、33 个钩子字，
再放置 1,552 B core（VA 0x401A0000）与 7,600 B arena（VA 0x401E4000）。

与 NFP 叠加时的取舍（均为已核实项）：
  * 身份/版本（0xEB29FC、0x14EAA90、0x4E04954）与语言目录 35（0x311C6B8）一律保留基底值，
    两份语言表内容逐字节相同，指向谁都不改变字符串；
  * 0xDD911C 起的 AF 缓存搬迁区间内保留 NFP 的 opengate Q3 钩子（0xDDE78C 4 字节）；
  * 文本解析槽 0x4032E130：若其后还要叠卡内 WAV，先还原为官方 4 字节，交由卡内 WAV 挂钩，
    再由其链式跳转到本层的 0x401A0040。
"""
import binascii
import json
from pathlib import Path

BASE = 0x40160000
DATA = Path(__file__).resolve().parent / 'data'

CORE_VA = 0x401A0000
ARENA_VA = 0x401E4000
TEXT_HOOK_VA = 0x4032E130     # fx_z8_menu_text：卡内 WAV 的链式跳转目标在本层为 0x401A0040
TEXT_STUB_VA = 0x401A0040

IDENTITY = [(0xEB29FC, 0xEB2A08), (0x14EAA90, 0x14EAA98),
            (0x4E04954, 0x4E0495C), (0x311C6B8, 0x311C6C0)]
# NFP opengate Q3 写值钩子:原址 / AF 分派器内的同位点 / 被替换的原厂指令
Q3_ORIGIN_SITE = 0xDDE78C
Q3_RELOC_SITE = 0xDDD814
Q3_STORE_WORD = 0xB9037A60          # str w0,[x19,#0x378]
# AF 的扩展标题 message ID:上游用 0x0CB2,避开 NFP 的 3137
MSGID_OLD = 0x0C41
MSGID_NEW = 0x0CB2
MENU_ONLY_SKIP_SPAN = {0xDD911C}      # AF 缓存搬迁(producer/dispatcher),与外部 producer 冲突
MENU_ONLY_SKIP_PATCH = {'entry_S1_producer', 'entry_S2_dualbox_E'}

MSGID_SITES = [0x311A15C, 0x311A60C, 0x393A0C4, 0x393A0CC, 0x393AE2C, 0x393AE34]
SKIP_PATCH = {'public_version', 'identity_runtime', 'identity_trailer'}
SKIP_SPAN_OFF = {0xEB29FC, 0x14EAA90, 0x4E04954}


def _inside(value, spans):
    return any(a <= value < b for a, b in spans)


def load():
    spans = json.loads((DATA / 'af0447-spans-lite.json').read_text(encoding='utf-8'))['spans']
    patches = json.loads((DATA / 'patches-lite.json').read_text(encoding='utf-8'))['patches']
    hooks = json.loads((DATA / 'core-lite-hooks.json').read_text(encoding='utf-8'))['hooks']
    core = (DATA / 'core_lite.bin').read_bytes()
    arena = (DATA / 'arena_v35.bin').read_bytes()
    return spans, patches, hooks, core, arena


def detect_nfp_q3(base_eg):
    """在 NFP 基底上找 opengate 的 Q3 写值钩子(0xDDE78C 处的 b 到桩)。

    返回 dict(site, stub, ret_word_va) 或 None。这些地址都从基底**实测**得到,
    不写死版本相关的常量。
    """
    site = Q3_ORIGIN_SITE
    word = int.from_bytes(base_eg[site:site + 4], 'little')
    if (word >> 26) != 0b000101:            # 不是 b,说明该组未启用
        return None
    stub = _branch_target(site + BASE, word)
    return_site = site + 4
    expected = return_site + BASE
    body = base_eg[stub - BASE: stub - BASE + 0x40]
    for i in range(0, len(body) - 3, 4):
        w = int.from_bytes(body[i:i + 4], 'little')
        if (w >> 26) == 0b000101 and _branch_target(stub + i, w) == expected:
            return dict(site=site, stub=stub, ret_va=stub + i,
                        ret_target=expected)
    return None


def _branch_target(va, word):
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return va + (imm << 2)


def _encode_b(va, target):
    delta = (target - va) >> 2
    return ((0b000101 << 26) | (delta & 0x03FFFFFF)).to_bytes(4, 'little')


def relocate_nfp_q3(eg, q3):
    """把 Q3 钩子从原址迁到 AF 分派器里的同位点,并把桩的返回点一起迁。

    上游(v36-lite 配方)的做法:0xDDE78C 让给 AF 的 `mov w2,#0x8D7`,
    钩子改挂到 0xDDD814(同样是把 w0 存进 [x19,#0x378]),桩内返回改到 0xDDD818。
    """
    site = Q3_RELOC_SITE
    store = int.from_bytes(eg[site:site + 4], 'little')
    if store != Q3_STORE_WORD:
        raise ValueError('Q3 重定位点 0x%X 不是 str w0,[x19,#0x378](%08x)' % (site, store))
    eg[site:site + 4] = _encode_b(site + BASE, q3['stub'])
    eg[q3['ret_va'] - BASE: q3['ret_va'] - BASE + 4] = _encode_b(q3['ret_va'], site + 4 + BASE)
    return dict(site=site, stub=q3['stub'], ret_va=q3['ret_va'],
                ret_target='0x%X' % (site + 4 + BASE),
                ranges=[(site, site + 4), (q3['ret_va'] - BASE, q3['ret_va'] - BASE + 4)])


def _encode_cmp_w1(imm):
    """subs wzr, w1, #imm  (= cmp w1,#imm)"""
    return (0x71000000 | (imm << 10) | (1 << 5) | 31).to_bytes(4, 'little')


def remap_message_id(eg):
    """把 AF 的 message ID 从 0x0C41(3137) 挪到 0x0CB2。

    NFP 的 N-RAW 3:2 帧尺寸也用 message 3137 做扩展标题;AF 后挂会把 NFP 的行
    显示成「活动拍摄对象侦测选项」。上游改法:AF 改用 0x0CB2,互不抢占。
    """
    for site in MSGID_SITES:
        cur = int.from_bytes(eg[site:site + 2], 'little')
        if cur != MSGID_OLD:
            raise ValueError('message ID 字段 0x%X 原值 %#x 与预期 %#x 不符' % (site, cur, MSGID_OLD))
        eg[site:site + 2] = MSGID_NEW.to_bytes(2, 'little')
    old_cmp = _encode_cmp_w1(MSGID_OLD)
    new_cmp = _encode_cmp_w1(MSGID_NEW)
    hits = [off for off in range(CORE_VA - BASE, CORE_VA - BASE + 1552, 4)
            if bytes(eg[off:off + 4]) == old_cmp]
    if len(hits) != 1:
        raise ValueError('AF core 里 cmp w1,#%#x 命中 %d 处(预期 1)' % (MSGID_OLD, len(hits)))
    eg[hits[0]:hits[0] + 4] = new_cmp
    # core 里的 ID 列表(0x401A05C8 起 0x0C40/0x0C41/0x0C42)同步
    table = CORE_VA - BASE + 0x5C8
    list_hits = 0
    for i in range(3):
        off = table + i * 4
        if int.from_bytes(eg[off:off + 4], 'little') == MSGID_OLD:
            eg[off:off + 4] = MSGID_NEW.to_bytes(4, 'little')
            list_hits += 1
    written = [(s, s + 2) for s in MSGID_SITES] + [(hits[0], hits[0] + 4)]
    written += [(table + i * 4, table + i * 4 + 4) for i in range(3)]
    return dict(old='0x%X' % MSGID_OLD, new='0x%X' % MSGID_NEW,
                data_sites=len(MSGID_SITES), core_cmp_va='0x%X' % (hits[0] + BASE),
                core_list_entries=list_hits, ranges=written)


def apply(stock_eg, base_eg, revert_text_slot=False, q3=None, menu_only=False):
    """把 AF 层写到 base_eg 上，返回新的 EG（含合法 CRC）。

    q3 = detect_nfp_q3(基底) 的结果；给出时做 Q3 钩子重定位。
    menu_only=True 时只写菜单/UI 层：跳过 AF 缓存搬迁 span 与 S1/S2 两个
    producer 入口钩子，供「菜单层 + 外部 producer(如 v21c/dynmode)」的组合使用。
    """
    spans, patches, hooks, core, arena = load()
    eg = bytearray(base_eg[:-2])
    ops = []
    ranges = []

    for span in spans:
        off = int(span['file_offset'], 16)
        if off in SKIP_SPAN_OFF:
            continue
        if menu_only and off in MENU_ONLY_SKIP_SPAN:
            continue
        new = bytes.fromhex(span['bytes'])
        for i, byte in enumerate(new):
            if _inside(off + i, IDENTITY):
                continue
            eg[off + i] = byte
        ops.append(dict(kind='span', offset=off, bytes=len(new)))
        ranges.append((off, off + len(new)))

    # 4 个 carrier 数据字是上游早期持久化尝试的残留:它们把一条真实设置描述符
    # 从 0xA03D702F4 指到 0xA02A6066C,而后者每次开机都被模板 0x44ECB668 覆盖,
    # 结果是「扩展拍摄菜单库」等设置每次重启被重置。默认跳过;Z8AF_KEEP_CARRIER=1 可复现旧行为。
    keep_carrier = __import__('os').environ.get('Z8AF_KEEP_CARRIER') == '1'
    for patch in patches:
        if patch['name'] in SKIP_PATCH:
            continue
        if menu_only and patch['name'] in MENU_ONLY_SKIP_PATCH:
            continue
        if not keep_carrier and patch['name'].startswith('carrier_'):
            continue
        off = int(patch['file_offset'], 16)
        if _inside(off, IDENTITY):
            continue
        new = bytes.fromhex(patch['new_hex'])
        eg[off:off + len(new)] = new
        ops.append(dict(kind='patch', name=patch['name'], offset=off, bytes=len(new)))
        ranges.append((off, off + len(new)))

    for hook in hooks:
        off = int(hook['va'], 16) - BASE
        eg[off:off + 4] = bytes.fromhex(hook['after'])
        ops.append(dict(kind='hook', symbol=hook['symbol'], va=int(hook['va'], 16)))
        ranges.append((off, off + 4))

    core_off = CORE_VA - BASE
    eg[core_off:core_off + len(core)] = core
    arena_off = ARENA_VA - BASE
    eg[arena_off:arena_off + len(arena)] = arena
    ops.append(dict(kind='core', va=CORE_VA, bytes=len(core)))
    ranges.append((core_off, core_off + len(core)))
    ops.append(dict(kind='arena', va=ARENA_VA, bytes=len(arena)))
    ranges.append((arena_off, arena_off + len(arena)))

    if revert_text_slot:
        slot = TEXT_HOOK_VA - BASE
        eg[slot:slot + 4] = stock_eg[slot:slot + 4]
        ranges.append((slot, slot + 4))
        ops.append(dict(kind='text-slot-revert', va=TEXT_HOOK_VA,
                        note='交由卡内 WAV 挂钩，再由其链式跳转 0x%X' % TEXT_STUB_VA))

    msgid_report = remap_message_id(eg)
    ranges += msgid_report.pop('ranges')
    ops.append(dict(kind='af-message-id-remap', **msgid_report))

    q3_report = None
    if q3:
        q3_report = relocate_nfp_q3(eg, q3)
        ranges += q3_report.pop('ranges')
        ops.append(dict(kind='nfp-q3-relocate', **q3_report))

    body = bytes(eg)
    module = body + binascii.crc_hqx(body, 0).to_bytes(2, 'big')
    if binascii.crc_hqx(module, 0) != 0:
        raise ValueError('AF 层写入后 CRC 不为 0')
    return module, dict(layer='v36-lite', author='South-Bridge',
                           core_bytes=len(core), arena_bytes=len(arena),
                           text_stub='0x%X' % TEXT_STUB_VA,
                           nfp_q3=q3_report,
                           message_id=msgid_report,
                           ranges=ranges,
                           ops=len(ops), edits=ops)
