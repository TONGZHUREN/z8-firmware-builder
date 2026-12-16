# 快门声「20fps 高速连拍变慢」修复完整文档（fix2）

> 面向下游移植到 Z9 的开发者。本文完整记录 Z8 上这次快门声 bug 的
> 现象 → 音频实测 → 固件逆向 → 根因 → 修复 → 验证 全链路，并给出
> 移植到 Z9 时「要找什么、怎么找」的方法论。

---

## 0. TL;DR

- **现象**：卡内 WAV 自定义快门声，在 **20fps 高速连拍（20 张/秒）** 下被拉长变慢；10/15 张高速连拍、低速连拍、C15/C30 预拍摄都正常。
- **根因**：固件把「循环连拍」的音源按 `kind` 分派，循环连拍用的 kind 集合是位掩码 `0x2222040` = **{6, 13, 17, 21, 25}**；卡内 WAV 的 `m2_api` 只接了 **kind 6**，漏掉了 **13/17/21/25**（这四种是 B/C/D/E 型的「终段 40ms」）。
- **修复**：把 kind 判断扩展为全集 `{6,13,17,21,25}`。只改条件判断，不动任何内存写与时序。
- **关键验证**：编译器把我们的 5 个相等判断优化成 `(1<<kind) & 0x2222040`，**与固件原生分派用的位掩码逐位一致**——方向完全对齐。

---

## 1. 固件基底与工具

| 项 | 值 |
|---|---|
| 机型 | Nikon Z8 |
| 官方基底 | `Z_8_0311.bin`（C 3.11） |
| EG 模块基址 | `0x40160000` |
| 卡内 WAV 模块 | `toolkit/z8cardwav/`（fork 自 `s3lemming/z9-firmware-patch`） |
| 核心改动文件 | `z8cardwav/firmware/adapter.c` |
| 音频服务代码区 | `0x40f9xxxx`（AudApMu3 模块） |

> 所有下文地址都是 **EG 模块内的虚拟地址**，文件偏移 = VA − `0x40160000`。
> 这些地址绑定 Z8 C 3.11；Z9 上地址不同，方法论见第 9 节。

---

## 2. 问题现象与音频实测

### 2.1 现象

用户报告：快门速度超过 1/200 时，自定义快门声「播放变慢」。

后经用户澄清，**真正触发条件是「20 张高速连拍」**：

> 这个问题只在 20 张高速连拍下出现；10/15 张高速连拍、低速连拍、
> C15/C30 预拍摄下都正常。

（最初的「>1/200」是粗略描述，实际锁定到 20fps 连拍这一档。）

### 2.2 录音对比

两份手机录音（48kHz 立体声 AAC）解包后做 1ms 包络检测：

| 录音 | 单次咔哒时长 | 相邻间隔 |
|---|---|---|
| 200.m4a（1/200） | ≈ 60 ms | ≈ 65 ms |
| 500.m4a（1/500） | ≈ 90–106 ms | ≈ 130 ms |

**结论**：单次声音被拉长约 **1.5–1.7 倍**，是时间被拉伸，不是音量问题。

### 2.3 自定义 WAV

用户提供的 `ciallo.wav`：48kHz 立体声 16-bit，**469 ms（90,048 字节）**。
相机实际只播了前 60ms（1/200）或前 100ms（1/500），后面部分没播出来——
说明播放长度被原生的「分段长度 / cap」截断。

---

## 3. 逆向分析：官方快门音分派链路

> 分析用 capstone 反汇编 EG，入口从卡内 WAV `m2_api` 已知的三个
> caller（返回地址）反推回去。

### 3.1 play 函数与三个 wrapper

真正的播放函数是 `0x40e3133c`（分配节点 + 投递消息 `0x4100030`）。
全固件扫描，**它只有 3 个 `bl` 调用点**：

| wrapper 入口 | 返回地址（= 卡内 WAV 眼里的 `caller`） | 读的标志表 | 语义 |
|---|---|---|---|
| `0x40e312d8` | `0x40e31308` | `0x43fb7920` | 单张播放 |
| `0x40e31494` | `0x40e314a8` | —（`w2=0`） | 循环播放（repeat） |
| `0x40e314e0` | `0x40e31514` | `0x43fb7990` | 另一条循环播放 |

两张标志表（`0x43fb7920` / `0x43fb7990`）里存的是 **0/1 标志**，
不是长度；这个标志就是 `m2_api` 的 `args[1]`。

### 3.2 kind/cap 计算 `0x40f9cda0`

```c
type = 读属性 0x02006101          // 快门音类型 A–E（菜单设置）
mode = 读属性 0x00002126          // 第二个设置（值==6 时走 66ms cap）
if (mode == 6)  cap = 0x42;       // 66 ms
else            cap = 0;
kind = type表[type];              // 按类型查表；type>=5 时 kind=0x3c(60)
```

> 两个 type→kind 表是 RAM 里的 `0xa029cac40`（cap=66 分支）与
> `0xa029cac20`（cap=0 分支），开机时初始化。本次修复**不需要动这两张表**。

### 3.3 分派 `0x40f9ce60`

```c
if (cap != 0)                          -> table_play (kind 0)      // 66ms cap 路径
else if (kind ∈ {6,13,17,21,25})       -> w2zero_play (kind)       // 循环连拍
else if (kind == 0)                    -> w2zero_play (0)
else                                   -> single_shot (kind)       // 单张/低速
```

循环连拍那个判断，原生代码就是：

```asm
44f6c418: mov  w9, #1
44f6c41c: lsl  x8, x9, x8        ; 1 << kind
44f6c420: mov  w9, #0x2040
44f6c424: movk w9, #0x222, lsl #16   ; w9 = 0x2222040
44f6c428: tst  x8, x9            ; (1<<kind) & 0x2222040
```

### 3.4 循环连拍 kind 位掩码

`0x2222040` 解码出的 set bit 是 **{6, 13, 17, 21, 25}**。

对照 `Z8-Custom-Shutter-Sound` 项目的分段表（192 字节/ms，48kHz×2ch×2B）：

| kind | 分段 | 字节 | 时长 |
|---|---|---|---|
| 6 | （C15 专用） | — | — |
| 13 | B 型**终段** | 7680 | 40 ms |
| 17 | C 型**终段** | 7680 | 40 ms |
| 21 | D 型**终段** | 7680 | 40 ms |
| 25 | E 型**终段** | 7680 | 40 ms |

（完整 kind 分段表见附录 A。）

### 3.5 卡内 WAV 的缺陷

`z8cardwav/firmware/adapter.c` 的 `m2_api()` 里，`cxx_pending` 触发和
`bootstrap` 判定两处都只写死了：

```c
caller==0x40e314a8u && args[0]==6
```

也就是循环连拍路径**只认 kind 6**；kind 13/17/21/25 全部落到 `return 0`，
卡内 WAV 不接管 → 原生按自己的 40ms 终段长度播放 → 用户听到「变慢」。

---

## 4. 根因（一句话）

**循环连拍用的「终段」kind（13/17/21/25）没被卡内 WAV 的 `m2_api` 接住，**
导致 20fps 高速连拍（走终段）回退到原生声音，被拉长变慢。

---

## 5. 修复

`adapter.c` 增加一个宏，并把两处 `args[0]==6` 换成宏：

```c
/* 循环连拍(高速连拍 CH / Cxx)的 repeat kind 集合:
 * kind 6 = C15; 13/17/21/25 = B/C/D/E 型"终段"40ms(20fps 高速连拍走这里)。 */
#define CXX_REPEAT(k) ((k)==6u||(k)==13u||(k)==17u||(k)==21u||(k)==25u)
```

改动一（`cxx_pending` 触发，约 adapter.c:82）：

```diff
- if(p->selected && !p->used && !p->cxx_enabled && ((caller==0x40e314a8u && args[0]==6)||(caller==0x40e31514u && args[0]==0)))p->cxx_pending=1;
+ if(p->selected && !p->used && !p->cxx_enabled && ((caller==0x40e314a8u && CXX_REPEAT(args[0]))||(caller==0x40e31514u && args[0]==0)))p->cxx_pending=1;
```

改动二（`bootstrap` 判定，约 adapter.c:86）：

```diff
-  ((caller==0x40e314a8u && args[0]==6) || (caller==0x40e31514u && args[0]==0));
+  ((caller==0x40e314a8u && CXX_REPEAT(args[0])) || (caller==0x40e31514u && args[0]==0));
```

要点：

- **只改条件，不碰任何内存写、时序、循环/尾段逻辑**；
- 前缀长度沿用该 caller 现成的 `7680`（40ms），正好等于「终段」长度；
- `caller==0x40e31514 && args[0]==0` 那条（table_play，kind 0）保持不变。

---

## 6. 验证

| 检查 | 结果 |
|---|---|
| 反汇编确认 | `CXX_REPEAT` 被 clang 优化成 `(1<<kind) & 0x2222040`，**与原生分派位掩码逐位一致** ✅ |
| 卡内 WAV ARM 集成测试 | `verify_integration.py` → **ALL_PASS 27** ✅ |
| 完整构建 | `BUILT_AND_LOCALLY_VERIFIED`，字节回读 PASS ✅ |
| 产物固件 | `Z_8_0440.bin`，SHA256 `80337788a8143cbe0cc1e16ef9b36ca2a121951428cb0a8789bc1d38cb9b3730` |
| 真机 | 用户确认 20fps 高速连拍恢复正常 ✅ |

> 说明：重编译卡内 WAV 用 WSL 的 LLVM 18（`clang 18.1.3`）。
> 改 `adapter.c` 后要同步更新 `z8cardwav/source-provenance.json` 里
> `adapter.c` 的 `adapted_sha256`，再用 source 模式重编 `cardwav-0440.bin/.json`。

---

## 7. 交付物

| 项 | 说明 |
|---|---|
| 固件 | `输出/04.40_p0_...cardwav/Z_8_0440.bin`（`80337788…`） |
| 工具包 | `Z8_4.40功能打包工具-fix2.zip` |

---

## 8. 已知 / 未完全钉死之处（诚实清单）

- **「20fps = 终段 kind、15fps = kind 6」这个对应**是从位掩码 + 分段表推出来的，
  没有参数级实证（QEMU 无全按快门键、无音频输出，拿不到运行参数）；
  但**修复已在真机验证有效**，方向是对的。
- 属性 `0x00002126`（值==6 时给 66ms cap）的语义没有完全确证，
  可能是拍摄模式或某种连拍档位；它**不影响本次修复**（20fps 走的是 cap=0 分支）。
- 「1/200 → 60ms、1/500 → 100ms」这一档内差异，和「20fps 走终段」之间
  的精确关系未单独展开（本次按用户确认的触发条件「20fps 连拍」修复）。

---

## 9. 移植到 Z9 的方法论（要找什么、怎么找）

卡内 WAV 本身就是 `s3lemming/z9-firmware-patch` 的 fork，Z9 侧已有同构代码。
移植时按下面顺序在 **Z9 固件**里重新定位，不要直接套 Z8 地址。

### 9.1 找 play 函数和它的 caller

1. 找到「分配节点 + 投递消息」的播放函数（Z8 是 `0x40e3133c`，特征是
   先 `alloc(0x18/0x28)`，再 `bl` 到消息入队，消息码 `0x4100030`）。
2. 全固件扫它的 `bl` 调用点，得到 3 个 wrapper（单张 / 循环 / 另一条循环）。
3. 卡内 WAV 的 `m2_api` 里那两个 `caller==...` 常量，对应 Z9 上
   「循环 wrapper」的返回地址，需要换成 Z9 的地址。

### 9.2 找「循环连拍」的 kind 集合（关键）

1. 找分派函数：读「快门音类型」属性（Z8 是 `0x02006101`）的附近，
   一般紧跟着一个 `cmp w0, #N` + `lsr/tst` 的位掩码判断。
2. 那个位掩码（Z8 是 `0x2222040`）就是循环连拍的 kind 集合。
3. 解码 set bit，交叉对照 Z9 的 kind→分段表（合成/前段/中段/终段），
   **确认哪些 bit 是「终段」**（Z8 是 13/17/21/25）。

### 9.3 修改点

Z9 的 `adapter.c`（或等价文件）里，把循环连拍的 kind 判断扩展成
「C15 那个 kind ∪ 全部终段 kind」，即：

```c
#define CXX_REPEAT(k) ((k)==C15_KIND || (k)==TERM_B || (k)==TERM_C || (k)==TERM_D || (k)==TERM_E)
```

前缀长度沿用该 caller 的 40ms（7680 字节，和「终段」长度一致）。

### 9.4 验证

1. 重编后反汇编确认宏被优化成 `(1<<kind) & <掩码>`，且和原生分派位掩码一致；
2. 跑 ARM 集成测试（如 `verify_integration.py`）；
3. 真机：20fps 高速连拍下录一段，量单次咔哒时长，应回落、不再拉长到 ~100ms。

---

## 附录 A：Z8 kind → 分段表（来自 Z8-Custom-Shutter-Sound）

192 字节/ms（48 kHz × 2 声道 × 2 字节）。

| kind 组 | 分段 | 字节 | 时长 |
|---|---|---|---|
| 10 / 14 / 18 / 22 | 合成（composite） | 28800 | 150 ms |
| 11 / 15 / 19 / 23 | 前段（front） | 9600 | 50 ms |
| 12 / 16 / 20 / 24 | 中段（middle） | 19200 | 100 ms |
| 13 / 17 / 21 / 25 | **终段（terminal）** | 7680 | 40 ms |

（10–13 = B 型，14–17 = C 型，18–21 = D 型，22–25 = E 型。）

---

## 附录 B：关键地址速查（Z8 C 3.11）

| 符号 | 地址 |
|---|---|
| EG 基址 | `0x40160000` |
| play 函数 | `0x40e3133c` |
| 单张 wrapper（caller 0x40e31308） | `0x40e312d8` |
| 循环 wrapper（caller 0x40e314a8） | `0x40e31494` |
| 另一循环 wrapper（caller 0x40e31514） | `0x40e314e0` |
| 标志表（单张用） | `0x43fb7920` |
| 标志表（另一循环用） | `0x43fb7990` |
| kind/cap 计算 | `0x40f9cda0` |
| 分派 | `0x40f9ce60` |
| 循环连拍 kind 位掩码 | `0x2222040`（{6,13,17,21,25}） |
| 属性：快门音类型 | `0x02006101` |
| 属性：第二设置（==6 → 66ms cap） | `0x00002126` |

---

## 附录 C：本次改动的完整 diff

```diff
--- a/z8cardwav/firmware/adapter.c
+++ b/z8cardwav/firmware/adapter.c
@@
 #define NATIVE_U8(a) (*(volatile uint8_t *)(uintptr_t)(a))
 #define NATIVE_U32(a) (*(volatile uint32_t *)(uintptr_t)(a))
+/* 循环连拍(高速连拍 CH / Cxx)的 repeat kind 集合:
+ * kind 6 = C15; 13/17/21/25 = B/C/D/E 型"终段"40ms(20fps 高速连拍走这里)。 */
+#define CXX_REPEAT(k) ((k)==6u||(k)==13u||(k)==17u||(k)==21u||(k)==25u)
 /* Custom PCM is published only after native card read, RIFF validation and close. */
@@
- if(p->selected && !p->used && !p->cxx_enabled && ((caller==0x40e314a8u && args[0]==6)||(caller==0x40e31514u && args[0]==0)))p->cxx_pending=1;
+ if(p->selected && !p->used && !p->cxx_enabled && ((caller==0x40e314a8u && CXX_REPEAT(args[0]))||(caller==0x40e31514u && args[0]==0)))p->cxx_pending=1;
@@
-  ((caller==0x40e314a8u && args[0]==6) || (caller==0x40e31514u && args[0]==0));
+  ((caller==0x40e314a8u && CXX_REPEAT(args[0])) || (caller==0x40e31514u && args[0]==0));
```
