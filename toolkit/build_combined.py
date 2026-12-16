# -*- coding: utf-8 -*-
"""Z8 组合构建：上游四组功能 + 卡内 WAV 快门声 + Z8 单点 AF 侦测 + 主体识别模型。

基于上游 NFP v0.5.1 的 features.build() 生成功能层；在其产出的 EG 之上，
用卡内 WAV 模块（源自 s3lemming/z9-firmware-patch 的 Z8 移植，作者 South-Bridge）
分层叠加「卡内 WAV 快门声」，再叠加 Z8 单点 AF 拍摄对象侦测（South-Bridge v36-lite），
最后（可选）替换主体识别模型权重体：人/动物/车辆/飞机（可勾选）与鸟类模型（V2 / V3 / V3_CAL / V4 单选）；权重作者 YCX81（expeed7-models）。

预编译模式无需任何编译器：四组功能读取 resources/*.bin（上游已审阅的预编译单元），
卡内 WAV 读取 resources/cardwav-<版本>.bin（原厂指令槽清零、构建时从输入填回）。
仅选卡内 WAV 时，在官方 EG 上做纯身份重打（版本/标签）后叠加。
"""
import argparse
import binascii
import json
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
sys.path.insert(0, str(Path(__file__).resolve().parent))

from patches.z8prores.package import Package, require, require_official_input, sha
from patches.z8prores.patcher import public_words
from patches.z8prores.menu import Image
from features import build as feature_build, FEATURES
from z8cardwav import stack
import z8af.apply as af_layer
import z8models


def stamp_identity(eg, version, tag):
    """仅重打版本/标签身份，不加入任何功能。用于「仅卡内 WAV」组合。"""
    public_words(version)
    require(re.fullmatch(r'[a-z][0-9]', tag), 'Tag must be a lowercase letter and digit')
    img = Image(eg)
    text = f'{version}.{tag}'.encode()
    for at, raw in [(0xEB29FC, public_words(version)), (0x14EAA90, text), (len(eg) - 11, text)]:
        img.put(at, raw, 'identity')
    img.put(len(eg) - 2, binascii.crc_hqx(img.new[:-2], 0).to_bytes(2, 'big'), 'EG CRC16')
    result = bytes(img.new)
    require(binascii.crc_hqx(result, 0) == 0, 'Invalid final payload CRC')
    report = dict(features=[], input_identity=eg[0x14EAA90:0x14EAA98].decode(),
                  output_identity=text.decode(), profiles={}, edits=[],
                  preserved_ranges=[], all_bytes_outside_edits_preserved=True, details={})
    return result, report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('firmware', type=Path, help='官方 Z_8_0311.bin（99,051,117 字节）')
    ap.add_argument('--features', nargs='*', choices=FEATURES, default=[],
                    help='上游四组功能；仅选卡内 WAV 时可留空')
    ap.add_argument('--card-wav', action='store_true', help='叠加卡内 WAV 快门声（South-Bridge）')
    ap.add_argument('--af-detect', action='store_true',
                    help='叠加 Z8 单点 AF 拍摄对象侦测（v36-lite，功能作者 South-Bridge）')
    ap.add_argument('--models', nargs='*', choices=sorted(z8models.MODELS), default=[],
                    help='替换人/动物/车辆/飞机模型权重（可选：%s；权重作者 YCX81）' % ' '.join(sorted(z8models.MODELS)))
    ap.add_argument('--bird', choices=sorted(z8models.BIRD_MODELS), default=None,
                    help='选择鸟类模型（四选一：%s；不选 = 原厂权重）' % ' / '.join(sorted(z8models.BIRD_MODELS)))
    ap.add_argument('--models-dir', type=Path, default=z8models.DEFAULT_DIR,
                    help='模型文件目录（默认 toolkit/models）')
    ap.add_argument('--version', required=True, help='输出版本 NN.NN，如 04.52')
    ap.add_argument('--tag', default='p0', help='内部修订后缀：小写字母+数字')
    ap.add_argument('--output', type=Path, required=True, help='新输出目录（必须不存在）')
    a = ap.parse_args()

    require(a.features or a.card_wav or a.af_detect or a.models or a.bird,
            'Select at least one feature group, --card-wav, --af-detect, --models or --bird')
    require(len(a.features) == len(set(a.features)), 'Duplicate feature groups')
    require(len(a.models) == len(set(a.models)), 'Duplicate model selections')

    data = a.firmware.read_bytes()
    require_official_input(data)
    package = Package(data)

    # 1) 上游四组功能（预编译单元，免编译器）；无功能时仅重打身份
    if a.features:
        eg, report = feature_build(package.eg, a.version, a.tag, a.features, 'clang', 'prebuilt')
    else:
        eg, report = stamp_identity(package.eg, a.version, a.tag)

    # 2) Z8 单点 AF 拍摄对象侦测（v36-lite）原地叠加
    if a.af_detect:
        # opengate 的 Q3 写值钩子（视频录制组）落在 AF 缓存搬迁区间内：
        # 必须在写 AF 层之前从基底测出桩与返回点，再随 AF 分派器重定位。
        q3 = af_layer.detect_nfp_q3(eg)
        eg, af_report = af_layer.apply(package.eg, eg, revert_text_slot=a.card_wav, q3=q3)
        report['af_detect_report'] = af_report
        if not a.features:
            # 无上游功能时，AF 层之后重新落身份（含 CRC）
            eg, _ = stamp_identity(eg, a.version, a.tag)

    # 3) 卡内 WAV 快门声（South-Bridge）分层叠加；与 AF 同选时用链式文本钩子单元
    cw_report = None
    if a.card_wav:
        if a.af_detect:
            unit = Path(__file__).resolve().parent/'resources'/('cardwav-'+a.version.replace('.', '')+'af.json')
            require(unit.is_file(), 'Missing chained card WAV unit: ' + unit.name)
            os.environ['Z8CARDWAV_UNIT'] = str(unit)
        else:
            os.environ.pop('Z8CARDWAV_UNIT', None)
        eg, cw_report = stack.stack(package.eg, eg, keep=None, code_source='prebuilt')
        report['card_wav_report'] = cw_report

    # 4) 主体识别模型权重（可选，作者 YCX81）：等长整段覆盖 + EG CRC
    model_spans = []
    if a.models or a.bird:
        eg, model_report, model_spans = z8models.apply(eg, a.models, a.models_dir, bird=a.bird)
        report['model_report'] = model_report
        report['models'] = list(a.models)
        report['bird_model'] = a.bird

    module_name = 'eg2070_' + a.version.replace('.', '') + a.tag + '.bi'

    # 5) 封装与独立核验
    if a.card_wav:
        packet = stack.pack(package, eg, module_name)
        readback = stack.unpack(package, packet, module_name)
        require(readback == eg, 'Card WAV package readback differs from the built EG')
        independent = dict(status='PASS',
                           features_verified_by_build=True,
                           card_wav_module_sha256=cw_report['module_sha256'],
                           card_wav_confirmed_import=cw_report['confirmed_import'],
                           card_wav_confirmation_retry=cw_report['confirmation_retry'],
                           card_wav_staged_confirmation=cw_report['staged_confirmation'],
                           package_readback='PASS',
                           note='卡内 WAV 改动不在四组配方内，改用逐字节回读 + 包校验独立核验')
        if a.models or a.bird:
            independent['models_applied'] = list(a.models)
            independent['bird_model_applied'] = a.bird
            independent['model_eg_spans'] = ['0x%X-0x%X' % s for s in model_spans]
    else:
        packet, checked = package.replace_eg(eg, module_name)
        if a.features:
            from verify import verify_pair
            extra = list((report.get('af_detect_report') or {}).get('ranges') or []) + list(model_spans)
            independent = verify_pair(data, packet, a.features,
                                      expected_version=a.version, expected_tag=a.tag,
                                      extra_spans=extra)
        else:
            require(stack.unpack(package, packet, module_name) == eg,
                    'Package readback differs from the built EG')
            independent = dict(status='PASS', package_readback='PASS',
                               note='仅 AF 层（未选上游四组）：按逐字节回读与 CRC 核验')
            if a.models or a.bird:
                independent['models_applied'] = list(a.models)
                independent['bird_model_applied'] = a.bird

    name = 'Z_8_' + a.version.replace('.', '') + '.bin'
    report.update(status='BUILT_AND_LOCALLY_VERIFIED',
                  input_sha256=package.sha256,
                  input_filename=a.firmware.name,
                  output_sha256=sha(packet),
                  output_filename=name,
                  card_wav=a.card_wav,
                  af_detect=a.af_detect,
                  models=list(a.models),
                  bird_model=a.bird,
                  independent_verification=independent,
                  scope='Selected upstream groups plus Z8 single-point AF subject detection (v36-lite, South-Bridge), '
                        'card WAV shutter sound (South-Bridge), optional subject-detection model weights '
                        '(optimized models by YCX81, github.com/YCX81/expeed7-models) and identity/checksums only; '
                        'this newly generated combination requires camera testing')

    if a.output.exists():
        raise SystemExit('ERROR: 输出目录已存在: ' + str(a.output))
    a.output.mkdir(parents=True)
    with (a.output / name).open('xb') as f:
        f.write(packet)
        f.flush()
        os.fsync(f.fileno())
    require(sha((a.output / name).read_bytes()) == report['output_sha256'], 'Output readback mismatch')
    with (a.output / 'SHA256SUMS.txt').open('x') as f:
        f.write(report['output_sha256'] + '  ' + name + '\n')
    with (a.output / 'manifest.json').open('x', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write('\n')
    summary = json.dumps(dict(status=report['status'],
                              output=str(a.output / name),
                              sha256=report['output_sha256'],
                              features=a.features,
                              card_wav=a.card_wav,
                              af_detect=a.af_detect,
                              models=a.models,
                              bird_model=a.bird,
                              output_identity=report['output_identity']), ensure_ascii=False, indent=2)
    # Console code pages vary; write UTF-8 bytes so a non-GBK character can never abort a finished build.
    try:
        sys.stdout.buffer.write((summary + '\n').encode('utf-8'))
        sys.stdout.buffer.flush()
    except (AttributeError, OSError):
        print(summary.encode('ascii', 'backslashreplace').decode('ascii'))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, ImportError, AssertionError) as e:
        raise SystemExit('ERROR: ' + str(e))
