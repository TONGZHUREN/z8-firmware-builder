# Nikon Z8 C 3.11 固件功能打包工具（整合版 4.52V6）

基于 [XinmiaoZhao/NikonFirmwarePatch](https://github.com/XinmiaoZhao/NikonFirmwarePatch) **v0.5.2** 的可视化固件构建工具：四组功能 + Z8 单点 AF 拍摄对象侦测 + 卡内 WAV 快门声 + 五大主体识别模型优化（鸟类四选一），从官方 **Z8 C 3.11** 固件一键构建、独立验证、打包。

> **免费声明**：所有固件均为开源免费项目，请勿向任何人付费下载，请认准下列 QQ 群
> **1 群：1131108502（已满）**　**2 群：205743746**
> 整合作者：**southbridge**（小红书：**琴岛唯一指定哥布林**；B 站：**SouthBridge-南桥**）

## 功能

| 勾选项 | 内容 |
|---|---|
| ① 视频录制 | N-RAW 12 位 3:2（8.3K 30/25/24p、4.1K 120p 至 24p）、N-RAW 四档、反挤压显示、ProRes 四档 + HQ 星标、H.265 五档码率 |
| ② Log 色彩 | N-Log / BT.2020、S-Log3 / S-Gamut3.Cine、Log3G10 / REDWideGamutRGB |
| ③ 照片工具 | SDR HEIF、4:3 / 2.39:1 / 65:24 裁切、RAW 不裁切、像素位移合成 |
| ④ RAW 预拍 | C15 / C30（FX/DX）、C60（DX/L）、C120（FX 视角 S），HE / HE★ |
| ⑤ 卡内 WAV 快门声 | 从卡 `CUSTOM_SOUND` 加载 WAV，含 20fps 高速连拍与 H20 尾段时序修复（South-Bridge） |
| ⑥ 单点 AF 拍摄对象侦测 | 单点 AF 识别框 + AF 小框共存，菜单逐模式勾选、立即刷新、断电保留（South-Bridge v36-lite） |
| ⑦ 主体识别模型优化 | 人 `PCNNP700`、动物 `PCNNP740`、车辆 `PCNNP750_CAL`、飞机 `PCNNP754` 独立勾选；**鸟类 `V2` / `V3` / `V3_CAL` / `V4` 四选一**（互斥，作者 YCX81） |

4.52V5 起上游同步到 NFP v0.5.2（C60/C120 RAW 预拍、RAW 不裁切、设定菜单「关于NFP」页、NEF 写入/润饰改进）；4.52V4 修复了「扩展拍摄菜单库」重启被重置的问题。详见 [版本说明.md](版本说明.md)。

## 目录

```
build_tool.pyw        可视化主程序（tkinter）
启动打包工具.bat      双击启动（自动使用 python\ 便携运行时）
python\               便携 Python 3.12（numpy / capstone / tkinter）
输入固件\             需自行放入官方 Z_8_0311.bin（见该目录 README）
输出\                 构建产物
toolkit\              构建/验证/补丁模块（NFP v0.5.2 + AF + 卡内 WAV + 模型层）
使用说明.md           详细使用说明
版本说明.md           版本变更与验证记录
LICENSE               CC BY-NC-SA 4.0（原创部分，禁止商用）
NOTICE-LICENSES.md    第三方组件许可与署名
```

## 快速开始

1. 取得官方 **Z8 C 3.11** 固件 `Z_8_0311.bin`（99,051,117 字节，SHA-256 `d67413c2…d80d96`），放入 `输入固件\`。
2. 双击 `启动打包工具.bat`，在弹窗点「确定」，勾选需要的功能。
3. 选择标签（默认 `p2`；不同组合/鸟模型换 tag 便于在相机「关于NFP」页识别），点「开始打包」。
4. 把生成的 `Z_8_0452.bin` 拷到卡根目录，插入相机卡槽 1，`设定菜单 → 固件版本` 更新。

命令行等价用法（在工具目录）：

```bash
# 全配置 + 鸟模型 V4（示例）
python toolkit/build_combined.py 输入固件/Z_8_0311.bin \
  --features video-recording log-colour still-photo-tools raw-precapture \
  --af-detect --card-wav --models 700 740 750 754 --bird V4 \
  --version 04.52 --tag p5 --output 输出/v4
```

`--bird` 可选 `V2` / `V3` / `V3_CAL` / `V4`；不选即原厂鸟类权重。要求 Python 3.10+、`numpy`、`capstone==5.0.7`（工具自带便携 Python 已包含）。详见 [使用说明.md](使用说明.md)。

## 参考哈希（全配置，四组+AF+WAV+人/动物/车辆/飞机优化，仅鸟模型不同）

| 鸟模型 | tag / 身份 | 固件 SHA-256 |
|---|---|---|
| V2 | p2 / `04.52.p2` | `ff71f9f5eb1cf663b0615ba84b360c57c6bddb6d7e7bf2e5857337c8cd67023e` |
| V3 | p3 / `04.52.p3` | `87d960665bb48d2f42997b203c5e29485841759e2cc4458a13359bc3bb6d560f` |
| V3_CAL | p4 / `04.52.p4` | `cfe058c05539570be896d993044fde6a1e8bc897be53c1d37d33926bda936097` |
| V4 | p5 / `04.52.p5` | `ff650761fba280cabb4bb057bcc745afdceb27a72160781d3661829f675cee63` |

仅四组、无附加、`04.52.p2` 的参考哈希为 `e7da0692…fa20ea`，与官方 NFP v0.5.2 `patch.py` 同参数产物逐字节一致。

## 许可

- **原创部分**（GUI、整合脚本、`z8models`、文档）采用 **CC BY-NC-SA 4.0（署名-非商业性使用-相同方式共享 4.0，禁止商用）**，见 [LICENSE](LICENSE)。
- 随附上游组件保留各自许可：NFP v0.5.2（GPL-3.0）、Z8 单点 AF 层（GPL-3.0）、卡内 WAV 模块（GPL 署名），模型权重来自 YCX81/expeed7-models。详见 [NOTICE-LICENSES.md](NOTICE-LICENSES.md)。

## 致谢

- NFP 四组功能：小红书 **@Astro** / GitHub [@XinmiaoZhao](https://github.com/XinmiaoZhao/NikonFirmwarePatch)（v0.5.2；C60/C120 预拍等由 @Born2Ski 在 PR #61 贡献）
- Z8 单点 AF 拍摄对象侦测、卡内 WAV 快门声、整合工具：**South-Bridge**（小红书：琴岛唯一指定哥布林；B 站：SouthBridge-南桥）
- 五大主体识别模型：**YCX81**（[expeed7-models](https://github.com/YCX81/expeed7-models)）
- 卡内 WAV 模块上游：s3lemming/z9-firmware-patch

## 风险与免责

实验性第三方固件，可能造成数据丢失、卡损坏或相机故障，风险自负。离线校验与 QEMU 冒烟不等于实机安全保证。
本仓库**不包含任何固件**（原厂或已打补丁的固件），也不包含相机素材；请自行从尼康取得原厂固件。本项目与 Nikon 无隶属关系。
刷入其他固件前请先把照片图像区域改回 FX。
