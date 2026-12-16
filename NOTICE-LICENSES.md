# 许可与第三方组件说明

本工具的**原创部分**（`build_tool.pyw`、`build_combined.py`、`z8models/`、`使用说明.md`、`版本说明.md` 等）采用
**CC BY-NC-SA 4.0（署名-非商业性使用-相同方式共享 4.0，禁止商用）**，完整条款见根目录 `LICENSE`。
你可以免费使用、复制、修改、分发，但**不得用于商业用途**，且须保留署名并以相同许可分享。

## 随附的第三方组件（保留各自原许可）

| 组件 | 位置 | 作者 / 来源 | 许可 |
|---|---|---|---|
| NFP v0.5.2 工具包（四组功能、patch/verify 等） | `toolkit/`（`features.py`、`patches/`、`resources/` 等） | Xinmiao Zhao（GitHub [@XinmiaoZhao](https://github.com/XinmiaoZhao/NikonFirmwarePatch)），小红书 @Astro | GPL-3.0-only（见 `toolkit/LICENSE`、`toolkit/NOTICE.md`） |
| Z8 单点 AF 拍摄对象侦测层 v36-lite | `toolkit/z8af/` | South-Bridge（[z8-single-point-subject-detection](https://github.com/South-Bridge/z8-single-point-subject-detection)） | GPL-3.0（见 `toolkit/z8af/LICENSE-v36lite-GPL3.txt`、`NOTICE-v36lite.txt`） |
| 卡内 WAV 快门声模块 | `toolkit/z8cardwav/` | South-Bridge，源自 s3lemming/z9-firmware-patch | GPL 署名见 `toolkit/z8cardwav/NOTICE` |
| 主体识别模型权重 | `toolkit/models/PCNNP*.BIN` | YCX81（[expeed7-models](https://github.com/YCX81/expeed7-models)） | 上游仓库未单独声明许可；权重派生自厂方固件数据，仅限本地学习研究 |
| 便携 Python 运行时 | `python/` | Python Software Foundation 及所带库 | PSF License 及各库自身许可 |

## 合规提示

NFP 与 AF 层等上游组件为 **GPL-3.0**。GPL-3.0 本身不限制商业使用，也不允许在其之上附加非商业限制；
本工具原创部分声明的"禁止商用"仅针对原创部分。若你需要将本工具整体用于商业目的，请同时遵守随附 GPL-3.0 组件的许可，
或去掉这些组件后仅使用原创部分。Nikon 固件（`Z_8_0311.bin`）不在本仓库内，须自行从尼康取得并遵守其许可。
本项目与尼康无隶属关系。
