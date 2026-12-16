# -*- coding: utf-8 -*-
"""Z8 固件功能打包工具(整合版,版本锁定 04.51)

上游 @XinmiaoZhao/NikonFirmwarePatch v0.5.1 的四组功能(视频录制 / Log 色彩 / 照片工具 / RAW 预拍)
+ 卡内 WAV 快门声(South-Bridge,含 20fps 高速连拍修复)。
一键构建 + 独立验证 + 打包 zip。
"""
import os
import re
import subprocess
import sys
import tempfile
import threading
import zipfile
from datetime import datetime
from pathlib import Path

os.environ.setdefault('PYTHONUTF8', '1')

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox
except Exception as e:  # pragma: no cover
    print('缺少 tkinter:', e)
    sys.exit(1)

try:
    import winsound
except ImportError:  # 非 Windows 环境无 winsound
    winsound = None

VERSION = '04.52'
TOOL_LABEL = '4.52V6'
BASE = Path(__file__).resolve().parent
TOOLKIT = BASE / 'toolkit'
FW_DIR = BASE / '输入固件'
OUT_DIR = BASE / '输出'
BUILD_PY = TOOLKIT / 'build_combined.py'

sys.path.insert(0, str(TOOLKIT))
from wav_shutter import (load_wav as _load_wav, clip_encode as _clip_encode,  # noqa: E402
                         write_wav as _write_wav, validate_wav as _validate_wav,
                         max_start_ms as _max_start_ms, max_length_ms as _max_length_ms,
                         MS as _MS, MAX_MS as _MAX_MS)

FEATURES = [
    ('video-recording', '① 视频录制：N-RAW 3:2 + 反挤压 + ProRes/H.265'),
    ('log-colour', '② Log 色彩：N-Log / S-Log3 / Log3G10'),
    ('still-photo-tools', '③ 照片工具：SDR HEIF + 裁切 + RAW 不裁切 + 像素位移'),
    ('raw-precapture', '④ RAW 预拍：C15/C30/C60/C120'),
]
AF_LABEL = '⑥ Z8 单点 AF 拍摄对象侦测（South-Bridge v36-lite）'
CARD_WAV_LABEL = '⑤ 卡内 WAV 快门声（South-Bridge，含 20fps 连拍修复）'

FEATURE_DESC = {
    'video-recording': 'N-RAW 12 位 3:2（8.3K 30/25/24p、4.1K 120p 至 24p）+ N-RAW 四档；'
                       '反挤压 desqueeze 取景/回放（关闭 + 1.25×–2.00× 共七档，AF 框/触控联动）；'
                       'ProRes 422 HQ/422/422 LT/422 Proxy + HQ 星标；H.265 五档码率 100/60/45/30/20%。',
    'log-colour': '录像菜单可选 N-Log/BT.2020、S-Log3/S-Gamut3.Cine、Log3G10/REDWideGamutRGB；'
                  '含对应标签、图标与 View Assist（显示辅助）。',
    'still-photo-tools': 'SDR HEIF（10 位 .HIF）；4:3 / 2.39:1 / 65:24 照片裁切；'
                         'RAW 不裁切（构图用裁切、NEF 保留 FX 全幅）；像素位移机内合成 NEFX。',
    'raw-precapture': 'C15/C30（FX/DX）、C60（DX/L）、C120（FX 视角、S）RAW 预拍，'
                      'HE/HE★；压缩照片用 JPEG，画质沿用普通菜单。',
}
AF_DESC = ('单点 AF 下叠加拍摄对象识别框，与 AF 小框共存；菜单「a 活动拍摄对象侦测选项」'
            '可逐模式勾选、立即刷新、断电保留。动态区域 S/M/L 三模式暂不可用，HUD 侦测图标暂缺。')

CARD_WAV_DESC = ('从存储卡根目录 CUSTOM_SOUND 文件夹加载 WAV 作快门声；菜单「Load WAV from card」；'
                 '选中后外层显示 CUS；原厂 A–E 不受影响。要求 48 kHz 立体声 16-bit PCM，最长 1.5 秒，'
                 '最多 20 个文件。')

# ⑦ 主体识别模型（优化权重，作者 YCX81）
MODELS = [
    ('700', '⑦-1 人 People（PCNNP700，低光/小目标/误报控制）'),
    ('740', '⑦-2 动物 Animal（PCNNP740，小目标 9.2×、误报 2.1× 降）'),
    ('750', '⑦-4 车辆 Vehicle（PCNNP750_CAL，大框尺寸 + 校准）'),
    ('754', '⑦-5 飞机 Airplane（PCNNP754）'),
]
BIRD_MODELS = [
    ('V2', '⑦-3 鸟 V2 —— 高召回 / 开阔天空远距（<64px 起锁最强）'),
    ('V3', '⑦-3 鸟 V3 —— 极低误报（密林/芦苇/反光最干净）'),
    ('V3_CAL', '⑦-3 鸟 V3_CAL —— 极低误报 + 阈值校准（极限锁眼）'),
    ('V4', '⑦-3 鸟 V4 —— 姿态均衡（仓库默认推荐）'),
]
BIRD_DESC = {
    'V2': 'PCNNP744_V2.BIN：开阔天空飞版/远距 <64px 最佳（AF-ON 起锁 63.0%，原始眼 32.7%）；'
          '枯枝杂乱环境误报明显增多（AF-ON 零框净帧 74.5%）。',
    'V3': 'PCNNP744_V3.BIN：全场景最干净（待机 98.3% / AF-ON 起锁 96.2% / 全框 93.5%，FP 0.065，较原厂降 14.5×）；'
          '对远距 <64px（起锁 41.5%）与缩颈/正面难姿态最保守。',
    'V3_CAL': 'PCNNP744_V3_CAL.BIN：V3 权重 + 存在性偏置（眼 +0.75 / 头 +0.25 / 最小身体 +0.25，仅 3 个 fp16）；'
              '单帧 Eye30 最高（CUB 88.3%、暗光 69.6%、模糊 64.7%、正面 47.2%）；待机略易出眼部碎框（94.2% vs V4 96.9%）。',
    'V4': 'PCNNP744_V4.BIN：重训练姿态均衡档，总 Eye30 第一（0.5934）；正面 44.2%、缩颈头 58.6%、暗羽 80.7%；'
          '净帧 91.0%（+BIRDNP 92.5%），误报较原厂降 11.1×；远距 <64px 起锁 49.0%。',
}
MODEL_DESC = {
    '700': 'PCNNP700.BIN：低光、小目标与误报控制改进。',
    '740': 'PCNNP740.BIN：clean mAP +8.4 pp，小目标 9.2×，误报降低 2.1×。',
    '750': 'PCNNP750_CAL.BIN：车辆大框尺寸提升 + 阈值校准。',
    '754': 'PCNNP754.BIN：飞机优化权重。',
}
MODEL_CREDIT = '主体识别模型优化：YCX81（github.com/YCX81/expeed7-models）'
MODEL_NOTE = ('模型文件放在 toolkit/models/，打包时仅整段覆盖对应 PCNNP 记录的 body（等长），'
              '并校验记录头与文件 SHA-256；权重派生自厂方固件数据，仅限本地实验，请勿对外分发。')

VERSION_NOTES = """版本说明（4.52V6）

【4.52V6 相对 4.52V5】
1. 新增鸟类模型四选一（单选，互斥）：V2 / V3 / V3_CAL / V4；不选 = 原厂权重。
   - V2（高召回）：开阔天空远距最佳，<64px AF 起锁 63.0%；杂乱环境误报多
     （AF-ON 零框净帧 74.5%）。
   - V3（极低误报）：待机 98.3% / AF-ON 起锁 96.2% / 全框 93.5%，FP 0.065；
     对远距小目标与缩颈/正面难姿态最保守。
   - V3_CAL（极限锁眼）：V3 + 眼/+0.75、头/+0.25、最小身体/+0.25 偏置；
     单帧 Eye30 最高（CUB 88.3%、暗光 69.6%、模糊 64.7%），待机略易出眼部碎框。
   - V4（姿态均衡，默认推荐）：总 Eye30 0.5934；正面 44.2%、缩颈头 58.6%、
     暗羽 80.7%；净帧 91.0%（+BIRDNP 92.5%），误报较原厂降 11.1×。
   - 四者结构/长度相同（记录 body 1,543,726 B），只换权重；同一时刻只能装一个。
2. 工具默认 tag 改为 p2；四个鸟模型固件建议按 V2→p2、V3→p3、V3_CAL→p4、V4→p5
   分配，相机「关于NFP」的 Build 行可区分（版本号仍为 04.52）。
3. 人/动物/车辆/飞机四个模型仍为独立勾选（与旧版一致）。

【历史】
- V5：上游 NFP 升级到 v0.5.2（C60/C120 RAW 预拍、RAW 不裁切、「关于NFP」页、
      预拍 NEF 与润饰改进）；AF 菜单页钩子迁到 0x40BA0050；verify.py 支持 extra_spans。
- V4：修复「扩展拍摄菜单库」重启被重置（跳过 4 个遗留 carrier 数据字）；
      新增 ⑦ 主体模型可选替换（YCX81，expeed7-models）。
- V3：AF 消息 ID 0x0C41→0x0CB2；修复不勾卡内 WAV 无法构建、界面滚动/缩放。
- V2：Q3 写值钩子迁到 0xDDD814，桩返回点改为 0x40F3D818。
- V1（已撤回）：Q3 钩子未随 AF 分派器重定位，实机 N-RAW 录制中断。

【模型文件与哈希】见 toolkit/models/README.md。

【风险】实验固件；模型权重来自第三方、未在相机上验证；
离线校验不等于实机安全；刷入其他固件前先把图像区域改回 FX。"""

NOTICE_TEXT = ('所有固件均为开源免费项目，请勿向任何人付费下载，请认准下列QQ群\n'
               '1群：1131108502（已满）\n'
               '2群：205743746\n'
               '整合作者：southbridge\n'
               '小红书：琴岛唯一指定哥布林\n'
               'B站：SouthBridge-南桥')

CREDITS = ('上游四组功能:小红书 @Astro(GitHub @XinmiaoZhao)· 单点 AF 拍摄对象侦测:South-Bridge'
           '· 卡内 WAV 快门声:South-Bridge· 主体识别模型优化:YCX81· 整合作者:South-Bridge'
           '(小红书:琴岛唯一指定哥布林 / B站:SouthBridge-南桥)')


class ShutterGenerator(tk.Toplevel):
    """快门声生成器:转码 + 可视化剪辑 + 校验,生成符合相机标准的 WAV。"""

    def __init__(self, master):
        super().__init__(master)
        self.title('快门声生成器 · 转码 / 剪辑')
        self.geometry('820x680')
        self.resizable(False, False)
        self.transient(master)
        self.protocol('WM_DELETE_WINDOW', self._on_close)

        self.data = None
        self.src_info = ''
        self.total_ms = 0.0
        self._envelope = []
        self._temp_wav = None

        pad = dict(padx=10, pady=3)

        top = tk.Frame(self)
        top.pack(fill='x', **pad)
        tk.Button(top, text='选择音频文件(WAV)', command=self._choose).pack(side='left')
        self.file_label = tk.Label(top, text='尚未选择文件。支持 16/24/32-bit、1/2 声道的 PCM WAV。',
                                   fg='#888', anchor='w')
        self.file_label.pack(side='left', padx=10)

        tk.Label(self, text='(MP3/M4A/FLAC 等请先用 ffmpeg 转 WAV;此处负责转采样率/位深/声道 + 剪辑)',
                 fg='#999', anchor='w').pack(fill='x', padx=10)

        self.canvas = tk.Canvas(self, width=800, height=220, bg='white',
                                highlightthickness=1, highlightbackground='#ccc')
        self.canvas.pack(fill='x', padx=10, pady=6)

        self.start_var = tk.DoubleVar(value=0.0)
        self.start_scale = tk.Scale(self, from_=0.0, to=1.0, resolution=1.0, orient='horizontal',
                                    variable=self.start_var, length=800, label='起点(ms)',
                                    command=lambda v: self._on_start())
        self.start_scale.pack(fill='x', padx=10)

        self.length_var = tk.DoubleVar(value=340.0)
        self.length_scale = tk.Scale(self, from_=1.0, to=float(_MAX_MS), resolution=1.0,
                                     orient='horizontal', variable=self.length_var, length=800,
                                     label='时长(ms,最长 %d)' % _MAX_MS,
                                     command=lambda v: self._redraw())
        self.length_scale.pack(fill='x', padx=10)

        opt = tk.Frame(self)
        opt.pack(fill='x', padx=10, pady=3)
        self.fade_var = tk.DoubleVar(value=0.0)
        tk.Label(opt, text='渐出(ms):').pack(side='left')
        tk.Scale(opt, from_=0, to=500, resolution=10, orient='horizontal',
                 variable=self.fade_var, length=220).pack(side='left')
        self.norm_var = tk.BooleanVar(value=True)
        tk.Checkbutton(opt, text='归一化(-1.5 dBFS)', variable=self.norm_var).pack(side='left', padx=16)

        act = tk.Frame(self)
        act.pack(fill='x', padx=10, pady=4)
        self.play_btn = tk.Button(act, text='▶ 播放选中范围', font=('Segoe UI', 10, 'bold'),
                                  bg='#1f5c99', fg='white', command=self._play, state='disabled')
        self.play_btn.pack(side='left')
        self.stop_btn = tk.Button(act, text='■ 停止', command=self._stop, state='disabled')
        self.stop_btn.pack(side='left', padx=4)
        self.gen_btn = tk.Button(act, text='生成并保存 WAV', font=('Segoe UI', 11, 'bold'),
                                 bg='#2d7d46', fg='white', command=self._generate, state='disabled')
        self.gen_btn.pack(side='left', padx=(12, 0))
        self.status_label = tk.Label(act, text='', fg='#333')
        self.status_label.pack(side='left', padx=12)

        self.verify_text = tk.Text(self, height=9, state='disabled', font=('Consolas', 9), wrap='word')
        self.verify_text.pack(fill='both', expand=True, padx=10, pady=(4, 10))

    def _choose(self):
        p = filedialog.askopenfilename(title='选择音频文件', filetypes=[('WAV', '*.wav'), ('所有', '*.*')])
        if not p:
            return
        try:
            self.data, rate = _load_wav(p)
        except Exception as e:
            messagebox.showerror('无法加载', '%s\n\n请确认是 16/24/32-bit、1/2 声道的 PCM WAV。\n(%r)' % (p, e))
            return
        self.total_ms = len(self.data) / _MS
        self.src_info = '%s · 源 %d Hz · %.0f ms' % (Path(p).name, rate, self.total_ms)
        self.file_label.config(text=self.src_info, fg='#2d7d46')
        self._envelope = self._downsample()
        mx = _max_start_ms(len(self.data))
        self.start_scale.configure(from_=0.0, to=max(mx, 1.0))
        self.start_var.set(0.0)
        self._update_length_range()
        self.length_var.set(min(340.0, _max_length_ms(len(self.data), 0.0)))
        self.gen_btn.configure(state='normal')
        self.play_btn.configure(state='normal')
        self.stop_btn.configure(state='normal')
        self.verify_text.configure(state='normal')
        self.verify_text.delete('1.0', 'end')
        self.verify_text.configure(state='disabled')
        self._redraw()

    def _downsample(self):
        w = 800
        n = len(self.data)
        step = max(1, n // w)
        env = []
        for x in range(w):
            seg = self.data[x * step:(x + 1) * step]
            if len(seg) == 0:
                seg = self.data[-1:]
            env.append((float(seg.min()), float(seg.max())))
        return env

    def _update_length_range(self):
        start = self.start_var.get()
        mx = _max_length_ms(len(self.data), start)
        self.length_scale.configure(to=max(mx, 1.0))
        if self.length_var.get() > mx:
            self.length_var.set(mx)

    def _on_start(self):
        self._update_length_range()
        self._redraw()

    def _redraw(self):
        c = self.canvas
        c.delete('all')
        if self.data is None:
            return
        w, h = 800, 220
        mid = h / 2
        c.create_line(0, mid, w, mid, fill='#ddd')
        scale = 32768 * 1.15
        total = max(self.total_ms, 1e-9)
        for x, (lo, hi) in enumerate(self._envelope):
            y0 = mid - hi / scale * (h / 2)
            y1 = mid - lo / scale * (h / 2)
            c.create_line(x, y0, x, y1, fill='#4070b0')
        start = self.start_var.get()
        length = self.length_var.get()
        x0 = int(start / total * w)
        x1 = int(min(start + length, total) / total * w)
        r = c.create_rectangle(x0, 2, x1, h - 2, fill='#ffd94d', stipple='gray25',
                               outline='#e0a800', width=2)
        c.tag_lower(r)
        self.status_label.config(text='窗口 [%.0f, %.0f] ms · 时长 %.0f ms' % (start, start + length, length))

    def _generate(self):
        if self.data is None:
            return
        start = self.start_var.get()
        length = self.length_var.get()
        fade = self.fade_var.get()
        norm = self.norm_var.get()
        out = filedialog.asksaveasfilename(title='保存快门声 WAV', defaultextension='.wav',
                                           filetypes=[('WAV', '*.wav')])
        if not out:
            return
        try:
            pcm = _clip_encode(self.data, start, length, fade_ms=fade, normalize=norm)
            _write_wav(out, pcm)
        except Exception as e:
            messagebox.showerror('生成失败', '%r' % e)
            return
        v = _validate_wav(out)
        self.verify_text.configure(state='normal')
        self.verify_text.delete('1.0', 'end')
        if v.get('error'):
            self.verify_text.insert('end', '校验失败: ' + v['error'] + '\n')
        for c in v['checks']:
            self.verify_text.insert('end', '[%s] %s (%s)\n' % ('✓' if c['ok'] else '✗', c['name'], c['detail']))
        self.verify_text.configure(state='disabled')
        if v['ok']:
            messagebox.showinfo('完成', '已生成符合标准的快门声:\n%s\n\n把它放入卡根目录 CUSTOM_SOUND 文件夹即可。' % out)
        else:
            messagebox.showwarning('注意', '生成的文件未通过标准校验,请查看下方列表。')

    def _play(self):
        """播放当前选中窗口(含渐出/归一化),便于试听剪辑结果。"""
        if self.data is None:
            return
        if winsound is None:
            messagebox.showinfo('提示', '当前环境不支持音频播放(仅 Windows)。')
            return
        self._stop_playback()
        try:
            pcm = _clip_encode(self.data, self.start_var.get(), self.length_var.get(),
                               fade_ms=self.fade_var.get(), normalize=self.norm_var.get())
        except Exception as e:
            messagebox.showerror('播放失败', '%r' % e)
            return
        try:
            fd, path = tempfile.mkstemp(suffix='.wav', prefix='z8_shutter_')
            os.close(fd)
            _write_wav(path, pcm)
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            self._temp_wav = path
            self.status_label.config(text='▶ 播放中 [%.0f, %.0f] ms' % (
                self.start_var.get(), self.start_var.get() + self.length_var.get()), fg='#2d7d46')
        except Exception as e:
            messagebox.showerror('播放失败', '%r' % e)

    def _stop(self):
        self._stop_playback()
        if self.data is not None:
            self.status_label.config(text='窗口 [%.0f, %.0f] ms · 时长 %.0f ms' % (
                self.start_var.get(), self.start_var.get() + self.length_var.get(),
                self.length_var.get()), fg='#333')

    def _stop_playback(self):
        if winsound is not None:
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass
        if getattr(self, '_temp_wav', None):
            try:
                os.remove(self._temp_wav)
            except OSError:
                pass
            self._temp_wav = None

    def _on_close(self):
        self._stop_playback()
        self.destroy()


class App:
    def __init__(self, root):
        self.root = root
        root.title('Z8 固件功能打包工具 · 整合版 %s' % TOOL_LABEL)
        root.geometry('820x880')
        root.minsize(760, 720)

        self.fw_path = tk.StringVar(value=str(self._default_firmware()))
        self.out_base = tk.StringVar(value=str(OUT_DIR))
        self.tag = tk.StringVar(value='p2')
        self.feat_vars = {key: tk.BooleanVar(value=True) for key, _ in FEATURES}
        self.af_detect = tk.BooleanVar(value=True)
        self.card_wav = tk.BooleanVar(value=True)
        self.model_vars = {key: tk.BooleanVar(value=False) for key, _ in MODELS}
        self.bird = tk.StringVar(value='')
        # 鸟类模型互斥勾选：同一时刻只能有一个为 True（Tk 原生单选在部分 Windows 主题下
        # 未选中项也显示实心点，容易误判，因此用 Checkbutton + 手动互斥）。
        self.bird_vars = {k: tk.BooleanVar(value=(k == ''))
                          for k in [''] + [k for k, _ in BIRD_MODELS]}
        self.process = None

        self._build_ui()

    def _default_firmware(self):
        p = FW_DIR / 'Z_8_0311.bin'
        return p if p.exists() else ''

    def _open_generator(self):
        ShutterGenerator(self.root)

    def _build_ui(self):
        """整页放进可滚动的 Canvas：窗口可缩放，内容超高时出现竖向滚动条。"""
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry('%dx%d' % (min(1000, max(760, sw - 120)),
                                      min(760, max(480, sh - 140))))
        self.root.minsize(720, 420)
        self.root.resizable(True, True)

        shell = tk.Frame(self.root)
        shell.pack(fill='both', expand=True)

        self.canvas = tk.Canvas(shell, highlightthickness=0)
        vbar = tk.Scrollbar(shell, orient='vertical', command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=vbar.set)
        vbar.pack(side='right', fill='y')
        self.canvas.pack(side='left', fill='both', expand=True)

        body = tk.Frame(self.canvas)
        win = self.canvas.create_window((0, 0), window=body, anchor='nw')

        def _sync_inner(_event=None):
            self.canvas.configure(scrollregion=self.canvas.bbox('all'))
        def _sync_width(event):
            self.canvas.itemconfigure(win, width=event.width)
        body.bind('<Configure>', _sync_inner)
        self.canvas.bind('<Configure>', _sync_width)

        def _wheel(event):
            if self.canvas.bbox('all') and \
                    self.canvas.bbox('all')[3] > self.canvas.winfo_height():
                self.canvas.yview_scroll(-1 if event.delta > 0 else 1, 'units')
        for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            self.canvas.bind_all(seq, _wheel)

        pad = dict(padx=12, pady=3)
        tk.Label(body, text='Z8 固件功能打包工具（整合版）', font=('Segoe UI', 15, 'bold')).pack(anchor='w', **pad)
        tk.Label(body, text='版本号固定 04.52 · 从官方 C 3.11 生成 · 实验固件风险自负',
                 fg='#666').pack(anchor='w', padx=12)

        tk.Button(body, text='🎵 快门声生成器（转码 / 剪辑）',
                  font=('Segoe UI', 11, 'bold'), bg='#1f5c99', fg='white', padx=10, pady=4,
                  command=self._open_generator).pack(anchor='w', padx=12, pady=(6, 2))

        box = tk.LabelFrame(body, text=' 功能选择（至少选一项）')
        box.pack(fill='x', **pad)

        tk.Label(box, text='上游四组功能 —— 小红书 @Astro(GitHub @XinmiaoZhao)',
                 fg='#2d7d46', font=('Segoe UI', 9, 'bold'), anchor='w').pack(anchor='w', padx=8, pady=(4, 0))
        for key, label in FEATURES:
            tk.Checkbutton(box, text=label, variable=self.feat_vars[key], anchor='w',
                           command=self._update_preview).pack(anchor='w', padx=16)

        tk.Label(box, text='⑤ 快门声 —— South-Bridge(卡内 WAV)',
                 fg='#2d7d46', font=('Segoe UI', 9, 'bold'), anchor='w').pack(anchor='w', padx=8, pady=(6, 0))
        tk.Checkbutton(box, text=CARD_WAV_LABEL, variable=self.card_wav, anchor='w',
                       command=self._update_preview).pack(anchor='w', padx=16)

        tk.Label(box, text='⑥ 单点 AF 拍摄对象侦测 —— South-Bridge(v36-lite)',
                 fg='#2d7d46', font=('Segoe UI', 9, 'bold'), anchor='w').pack(anchor='w', padx=8, pady=(6, 0))
        tk.Checkbutton(box, text=AF_LABEL, variable=self.af_detect, anchor='w',
                       command=self._update_preview).pack(anchor='w', padx=16)

        tk.Label(box, text='⑦ 主体识别模型优化(可选) —— 权重作者 YCX81(expeed7-models)',
                 fg='#2d7d46', font=('Segoe UI', 9, 'bold'), anchor='w').pack(anchor='w', padx=8, pady=(6, 0))
        for key, label in MODELS:
            tk.Checkbutton(box, text=label, variable=self.model_vars[key], anchor='w',
                           command=self._update_preview).pack(anchor='w', padx=16)
        tk.Label(box, text='    └ 鸟类模型（四选一，只能装一个；不选 = 原厂权重）：',
                 fg='#555', anchor='w', justify='left').pack(anchor='w', padx=16, pady=(2, 0))
        tk.Checkbutton(box, text='原厂（不替换鸟类模型）', variable=self.bird_vars[''],
                       anchor='w', command=lambda: self._on_bird('')).pack(anchor='w', padx=36)
        for key, label in BIRD_MODELS:
            tk.Checkbutton(box, text=label, variable=self.bird_vars[key],
                           anchor='w', command=lambda k=key: self._on_bird(k)).pack(anchor='w', padx=36)
        tk.Label(box, text='    鸟类四项互斥，只能勾一个；勾选「原厂」时其余四项自动取消。人/动物/车辆/飞机可独立勾选。',
                 fg='#888', anchor='w', justify='left', wraplength=820).pack(anchor='w', padx=8)

        self.hint = tk.Label(box, text='', fg='#888', anchor='w', wraplength=820, justify='left')
        self.hint.pack(anchor='w', padx=8, pady=(4, 4))
        self._update_preview()

        desc = tk.LabelFrame(body, text=' 功能说明')
        desc.pack(fill='x', **pad)
        txt = []
        for key, label in FEATURES:
            txt.append('%s\n    %s' % (label, FEATURE_DESC[key]))
        txt.append('%s\n    %s' % (CARD_WAV_LABEL, CARD_WAV_DESC))
        txt.append('%s\n    %s' % (AF_LABEL, AF_DESC))
        txt.append('⑦-3 鸟类模型（单选，权重作者 YCX81）：')
        for key, label in BIRD_MODELS:
            txt.append('    %s\n        %s' % (label, BIRD_DESC[key]))
        self.desc_text = tk.Text(desc, height=8, wrap='word', fg='#333', relief='flat',
                                 bg=self.root.cget('bg'), font=('Microsoft YaHei UI', 9))
        self.desc_text.insert('1.0', '\n\n'.join(txt))
        self.desc_text.configure(state='disabled')
        self.desc_text.pack(side='left', fill='both', expand=True, padx=(8, 0), pady=4)
        dbar = tk.Scrollbar(desc, orient='vertical', command=self.desc_text.yview)
        self.desc_text.configure(yscrollcommand=dbar.set)
        dbar.pack(side='right', fill='y', pady=4)

        notes = tk.LabelFrame(body, text=' 版本说明(4.52V6)')
        notes.pack(fill='x', **pad)
        self.notes_text = tk.Text(notes, height=7, wrap='word', fg='#333', relief='flat',
                                  bg=self.root.cget('bg'), font=('Microsoft YaHei UI', 9))
        self.notes_text.insert('1.0', VERSION_NOTES)
        self.notes_text.configure(state='disabled')
        self.notes_text.pack(side='left', fill='both', expand=True, padx=(8, 0), pady=4)
        nbar = tk.Scrollbar(notes, orient='vertical', command=self.notes_text.yview)
        self.notes_text.configure(yscrollcommand=nbar.set)
        nbar.pack(side='right', fill='y', pady=4)

        ver = tk.LabelFrame(body, text=' 版本与标签')
        ver.pack(fill='x', **pad)
        tk.Label(ver, text='版本号:04.52(固定)').grid(row=0, column=0, sticky='w', padx=8, pady=3)
        tk.Label(ver, text='标签:').grid(row=0, column=1, sticky='w', padx=(20, 0))
        tk.Entry(ver, textvariable=self.tag, width=6).grid(row=0, column=2, sticky='w')
        tk.Label(ver, text='(小写字母+数字,如 p0;不同组合请换标签区分)', fg='#666').grid(row=0, column=3, sticky='w', padx=6)

        io = tk.LabelFrame(body, text=' 输入 / 输出')
        io.pack(fill='x', **pad)
        tk.Label(io, text='输入固件:').grid(row=0, column=0, sticky='w', padx=8, pady=3)
        tk.Entry(io, textvariable=self.fw_path).grid(row=0, column=1, sticky='ew', pady=3)
        tk.Button(io, text='浏览…', command=self._browse_fw).grid(row=0, column=2, padx=4)
        tk.Label(io, text='输出目录:').grid(row=1, column=0, sticky='w', padx=8, pady=3)
        tk.Entry(io, textvariable=self.out_base).grid(row=1, column=1, sticky='ew', pady=3)
        tk.Button(io, text='浏览…', command=self._browse_out).grid(row=1, column=2, padx=4)
        io.columnconfigure(1, weight=1)

        btn = tk.Frame(body)
        btn.pack(fill='x', **pad)
        self.build_btn = tk.Button(btn, text='开始打包', font=('Segoe UI', 12, 'bold'),
                                   bg='#2d7d46', fg='white', command=self._start_build)
        self.build_btn.pack(side='left')
        self.status = tk.Label(btn, text='就绪', fg='#333')
        self.status.pack(side='left', padx=16)

        logf = tk.LabelFrame(body, text=' 日志')
        logf.pack(fill='both', expand=True, **pad)
        self.log = tk.Text(logf, height=8, wrap='word', state='disabled', font=('Consolas', 9))
        self.log.pack(fill='both', expand=True, padx=4, pady=4)
        sb = tk.Scrollbar(self.log, command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')

        tk.Label(body, text=CREDITS, fg='#999', font=('Segoe UI', 8),
                 anchor='w', justify='left').pack(fill='x', padx=12, pady=(4, 6))

    def _on_bird(self, key):
        # 互斥：点击哪一项就只保留该项为选中（原厂 key 为 ''）。
        self.bird.set(key)
        for k, var in self.bird_vars.items():
            var.set(k == key)
        self._update_preview()

    def _update_preview(self):
        sel = [k for k, _ in FEATURES if self.feat_vars[k].get()]
        if self.card_wav.get():
            sel.append('card-wav')
        if self.af_detect.get():
            sel.append('af-detect')
        models = [k for k, _ in MODELS if self.model_vars[k].get()]
        if models:
            sel.append('models:' + '+'.join(models))
        if self.bird.get():
            sel.append('bird:' + self.bird.get())
        self.hint.config(text=('已选：' + '、'.join(sel)) if sel
                         else '⚠ 请至少勾选一项功能、快门声、AF 或主体模型。')

    def _browse_fw(self):
        p = filedialog.askopenfilename(title='选择官方固件', filetypes=[('固件', '*.bin'), ('所有', '*.*')])
        if p:
            self.fw_path.set(p)

    def _browse_out(self):
        p = filedialog.askdirectory(title='选择输出目录')
        if p:
            self.out_base.set(p)

    def _log(self, text):
        self.log.configure(state='normal')
        self.log.insert('end', text + '\n')
        self.log.see('end')
        self.log.configure(state='disabled')

    def _start_build(self):
        if self.process and self.process.poll() is None:
            messagebox.showwarning('正在打包', '已有打包任务在运行。')
            return
        feats = [k for k, _ in FEATURES if self.feat_vars[k].get()]
        card_wav = self.card_wav.get()
        af_detect = self.af_detect.get()
        models = [k for k, _ in MODELS if self.model_vars[k].get()]
        bird = self.bird.get() or None
        tag = self.tag.get().strip()
        fw = self.fw_path.get().strip()
        out_base = self.out_base.get().strip()

        if not feats and not card_wav and not af_detect and not models and not bird:
            messagebox.showerror('错误', '请至少选择一项功能、快门声、AF 或主体模型。')
            return
        if not re.fullmatch(r'[a-z][0-9]', tag):
            messagebox.showerror('错误', '标签必须是小写字母+数字(如 p0)。')
            return
        if not fw or not Path(fw).is_file():
            messagebox.showerror('错误', '请选择有效的输入固件 Z_8_0311.bin。')
            return
        if not out_base:
            messagebox.showerror('错误', '请选择输出目录。')
            return
        if not BUILD_PY.is_file():
            messagebox.showerror('错误', '找不到 toolkit/build_combined.py,工具目录不完整。')
            return

        sel = '-'.join(feats)
        if af_detect:
            sel = (sel + '-afdetect') if sel else 'afdetect'
        if card_wav:
            sel = (sel + '-cardwav') if sel else 'cardwav'
        if models:
            sel = (sel + '-models' + ''.join(models)) if sel else ('models' + ''.join(models))
        if bird:
            sel = (sel + '-bird' + bird) if sel else ('bird' + bird)
        outdir = Path(out_base) / ('%s_%s_%s' % (VERSION, tag, sel))
        if outdir.exists():
            messagebox.showerror('错误', '输出目录已存在:\n' + str(outdir))
            return

        self.build_btn.configure(state='disabled')
        self.status.configure(text='打包中…', fg='#333')
        self._log('=' * 60)
        self._log('开始打包 · 版本 %s · 标签 %s' % (VERSION, tag))
        self._log('功能: %s' % ('、'.join(feats) if feats else '无(仅快门声)'))
        self._log('单点 AF 拍摄对象侦测: %s' % ('启用' if af_detect else '不启用'))
        self._log('卡内 WAV 快门声: %s' % ('启用' if card_wav else '不启用'))
        self._log('主体识别模型: %s' % ('、'.join(models) if models else '无'))
        self._log('鸟类模型: %s' % (bird if bird else '原厂权重'))
        self._log('输入: %s' % fw)
        self._log('输出: %s' % outdir)
        self._log('=' * 60)
        threading.Thread(target=self._run_build, args=(feats, card_wav, af_detect, models, bird, tag, fw, outdir), daemon=True).start()

    def _run_build(self, feats, card_wav, af_detect, models, bird, tag, fw, outdir):
        ok = False
        try:
            cmd = [sys.executable, str(BUILD_PY), fw]
            if feats:
                cmd += ['--features', *feats]
            if card_wav:
                cmd += ['--card-wav']
            if af_detect:
                cmd += ['--af-detect']
            if models:
                cmd += ['--models', *models]
            if bird:
                cmd += ['--bird', bird]
            cmd += ['--version', VERSION, '--tag', tag, '--output', str(outdir)]
            if self._stream(cmd):
                binfile = outdir / ('Z_8_%s.bin' % VERSION.replace('.', ''))
                self._write_summary(outdir, feats, card_wav, af_detect, models, bird, tag, binfile)
                self._make_zip(outdir)
                ok = True
        except Exception as e:
            self._log('异常: %r' % e)
        finally:
            def fin():
                self.build_btn.configure(state='normal')
                self.status.configure(text='完成 ✔' if ok else '失败 ✘', fg='#2d7d46' if ok else '#b33')
                if ok:
                    self._log('✅ 打包完成')
                    messagebox.showinfo('完成', '打包成功!\n输出目录:\n' + str(outdir))
                else:
                    self._log('❌ 打包失败,请查看日志。')
            self.root.after(0, fin)

    def _stream(self, cmd):
        self._log('> ' + ' '.join(cmd))
        try:
            p = subprocess.Popen(cmd, cwd=str(TOOLKIT), stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace')
        except Exception as e:
            self._log('启动失败: %r' % e)
            return False
        self.process = p
        for line in p.stdout:
            self.root.after(0, self._log, line.rstrip())
        p.wait()
        self.process = None
        return p.returncode == 0

    def _write_summary(self, outdir, feats, card_wav, af_detect, models, bird, tag, binfile):
        import hashlib
        h = hashlib.sha256(binfile.read_bytes()).hexdigest()
        lines = ['# Z8 固件 %s 功能摘要' % VERSION, '',
                 '- 版本:%s.%s' % (VERSION, tag),
                 '- 生成时间:%s' % datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                 '- 文件:%s' % binfile.name,
                 '- SHA-256:%s' % h, '',
                 '## 已选功能', '']
        for k in feats:
            lines.append('- **%s**:%s' % (k, FEATURE_DESC[k]))
        if af_detect:
            lines.append('- **af-detect**(Z8 单点 AF 拍摄对象侦测,South-Bridge v36-lite):%s' % AF_DESC)
        if card_wav:
            lines.append('- **card-wav**(卡内 WAV 快门声):%s' % CARD_WAV_DESC)
        if models or bird:
            labels = dict(MODELS)
            blabels = dict(BIRD_MODELS)
            lines.append('- **主体识别模型优化**(权重作者 YCX81,expeed7-models):')
            for k in models:
                lines.append('  - %s —— %s' % (labels[k], MODEL_DESC[k]))
            if bird:
                lines.append('  - %s —— %s' % (blabels[bird], BIRD_DESC[bird]))
            else:
                lines.append('  - 鸟类模型：原厂权重')
        if not feats and not card_wav and not af_detect and not models and not bird:
            lines.append('(无)')
        if af_detect:
            lines += ['', '## Z8 单点 AF 拍摄对象侦测 使用说明', '',
                      '1. 把相机切到**照片**或**视频**模式,对焦模式设为单点 AF;',
                      '2. 进入照片拍摄菜单 **A「对焦」→「a 活动拍摄对象侦测选项」**;',
                      '3. 在逐模式列表里把需要的模式**勾选**上(照片页可见单点与动态 S/M/L);',
                      '4. 勾选/取消**立即刷新**,无需关机;取出电池 10 秒再装回,勾选状态保留;',
                      '5. 回到取景画面,单点 AF 下会出现拍摄对象识别框,与 AF 小框共存;',
                      '6. 视频侧对应的是拍摄菜单里的侦测开关,路径同照片页。', '',
                      '### 当前限制', '',
                      '1. **动态区域 S / M / L 三模式暂不可用**——只有单点 AF 的侦测生效;',
                      '2. **单点 AF 拍摄对象侦测的 HUD 图标暂不可用**——取景画面缺少对应图标指示。', '']
        if card_wav:
            lines += ['', '## 卡内 WAV 快门声使用', '',
                      '1. 把 48kHz 立体声 16-bit PCM WAV(最长 1.5 秒)放入卡根目录 CUSTOM_SOUND 文件夹;',
                      '2. 设置菜单 → 照相机声音 → 快门音类型 → 选 Load WAV from card;',
                      '3. 从列表选择文件,外层类型显示 CUS;选 A–E 恢复原厂声音。', '',
                      '> 单段播放,连拍中下一张可打断上一张;C15 用最多 50ms 开头,其他 Cxx 最多 40ms。', '']
        lines += ['', '## 版本说明（4.52V6）', '',
                  '- **鸟类模型四选一**（V2 / V3 / V3_CAL / V4，单选互斥；不选=原厂）：',
                  '  V2 高召回/开阔远距；V3 极低误报；V3_CAL 极限锁眼；V4 姿态均衡（默认推荐）。',
                  '  四者结构相同、body 等长（1,543,726 B），仅权重不同；相机「关于NFP」的 Build 行区分身份。',
                  '- **V5 起继承**：上游 NFP v0.5.2（C60/C120 RAW 预拍、RAW 不裁切、设定菜单「关于NFP」页、',
                  '  AF 钩子迁到 `0x40BA0050`）。',
                  '- **V4 起继承**：修复「扩展拍摄菜单库」无法保存（跳过 4 个遗留 carrier 数据字）；',
                  '  主体模型替换（YCX81，expeed7-models）；人/动物/车辆/飞机仍独立勾选。',
                  '- 模型文件与哈希见 `toolkit/models/README.md`；权重派生自厂方固件数据，仅限本地实验。', '']
        lines += ['', '## 安装', '',
                  '1. 将 %s 拷到卡根目录,插入卡槽 1;' % binfile.name,
                  '2. 设置菜单 → 固件版本 → 确认更新;',
                  '3. 更新期间不要断电、不拔卡。', '',
                  '> 实验固件,风险自负。', '',
                  '## 作者与致谢', '',
                  '- 上游四组功能(画幅/视频画质/Log 色彩/照片工具):小红书 @Astro(GitHub @XinmiaoZhao)',
                  '- Z8 单点 AF 拍摄对象侦测:South-Bridge(v36-lite)',
                  '- 卡内 WAV 快门声:South-Bridge',
                  '- 主体识别模型优化:YCX81(github.com/YCX81/expeed7-models)',
                  '- 整合工具:South-Bridge']
        (outdir / '功能摘要.md').write_text('\n'.join(lines), encoding='utf-8')

    def _make_zip(self, outdir):
        zpath = Path(str(outdir) + '.zip')
        with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for p in sorted(outdir.iterdir()):
                if p.is_file():
                    z.write(p, p.name)
        self._log('已打包: %s' % zpath)


def main():
    root = tk.Tk()
    App(root)
    root.after(300, lambda: messagebox.showinfo('提示', NOTICE_TEXT, parent=root))
    root.mainloop()


if __name__ == '__main__':
    main()
