<div align="center">

# Crashlands 修改器

**《崩溃大陆 1》（Steam 版）中文单机修改器**

无敌（不受伤害） · 移速 · 冷却加速 · 资源倍率 · 资源不减反增 · 物品编辑器

![version](https://img.shields.io/badge/version-v1.6.5-2f6fed?style=flat-square)
![platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078D4?style=flat-square)
![python](https://img.shields.io/badge/Python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![license](https://img.shields.io/badge/license-免费分享%20禁止倒卖-c0392b?style=flat-square)

**[⬇ 下载最新版](../../releases/latest)** &nbsp;·&nbsp; [使用说明](trainer/使用说明.txt) &nbsp;·&nbsp; [问题反馈](../../issues)

</div>

> [!WARNING]
> **本软件免费分享，禁止倒卖。** 如果你是在闲鱼、淘宝、付费群等渠道花钱买到的，说明有人拿免费作品在倒卖，请立即申请退款并向平台举报卖家。
>
> 作者：**莫吸哥鸡肉卷** &nbsp;·&nbsp; 小黑盒 ID：**43794195** &nbsp;·&nbsp; 更新交流群：**1042115039**

---

## 这是什么？

网上能找到的《崩溃大陆 1》修改器要么失效、要么要装全家桶，风灵月影又只有 2 代。这个工具是专门为 **Steam 版《崩溃大陆 1》** 写的本地单机修改器：

- 直接读写正在运行的游戏进程内存，**不改动游戏文件**，不联网、不上传任何数据
- 中文界面 + 全局热键（游戏全屏时同样有效），开箱即用，**无需安装 Python**
- 绿色单文件 `CrashlandsTrainer.exe`，关闭时自动把改过的数值恢复原值

## 功能演示

<table>
<tr>
<td align="center"><b>无敌（F1）</b><br><img src="docs/demos/lock-hp.gif" width="420" alt="无敌"></td>
<td align="center"><b>冷却加速（F10）· 攻击/采集挥击</b><br><img src="docs/demos/attack-speed.gif" width="420" alt="冷却加速"></td>
</tr>
<tr>
<td align="center"><b>移动速度倍率（F3）</b><br><img src="docs/demos/move-speed.gif" width="420" alt="移速"></td>
<td align="center"><b>冷却加速（F10）· 物品/武器/装备</b><br><img src="docs/demos/equip-cooldown.gif" width="420" alt="冷却加速"></td>
</tr>
<tr>
<td align="center"><b>资源获取倍率（F9）</b><br><img src="docs/demos/gather-rate.gif" width="420" alt="资源倍率"></td>
<td align="center"><b>物品数量锁定（F6）</b><br><img src="docs/demos/resource-no-decrease.gif" width="420" alt="物品不减"></td>
</tr>
</table>

## 界面预览

<div align="center">
<img src="docs/images/ui.png" width="640" alt="主界面">
<br><br>
<img src="docs/images/welcome.png" width="360" alt="启动弹窗">
</div>

## 功能一览

| 功能 | 默认热键 | 说明 |
| --- | :---: | --- |
| 无敌（不受任何伤害） | `F1` | 开启后生命值维持在最大生命的 1000 倍并一直补满、冻结回血倒计时（不会再被夹回上限），并置位无敌标志：被打只扣巨大生命池里的一点点，**不掉血、不会死**。关闭恢复真实生命值。v1.6.1 起只有一个无敌开关，原来的"锁血数值"和 F2 已移除 |
| 移动速度倍率 | `F3` | 默认 2.0 倍，可调 |
| 昼夜循环 | `F5` | 正常 → 永昼 → 永夜 循环切换 |
| 物品数量锁定 | `F6` | 开启后消耗品数量不减，合成/制作消耗时工作台的"拥有数"也会一起恢复 |
| 资源不减反增 | `F7` | 游戏消耗多少资源，背包里反而多多少；工作台"拥有数"同步增加，可反复合成 |
| 资源获取倍率 | `F9` | 默认 2.0 倍：任何来源的物品获得都按倍率补足（采集植物/树木/石头、击败怪物掉落、任务奖励等）；每 0.05 秒按物品 ID 的总数对比判断，不依赖"正在采集"标志，稳定不漏。v1.6.3 起：游戏重新定位玩家实例（过场/切场景/读档）后自动重置相关缓存与基线。**v1.6.4 修复了修改 INT32 堆叠时写坏相邻条目的 bug**——新存档里堆叠全是 INT32，此前会出现"本局不生效、重进才显示数量变多/物品变成 0"的情况；现在 2 倍、5 倍、10 倍等所有倍率对新旧存档都立即生效 |
| 冷却加速（物品/武器/装备） | `F10` | 默认 10 倍，统一加速所有冷却：物品（食物/药品）与武器/装备使用后的倒计时、以及攻击/采集挥击的动作时长与间隔。**v1.6.4 起把原来的"快速攻击/采集"（F4）合并进这个开关**，不再分两个；旧配置里的 F4 会自动去掉 |
| 全部关闭 | `F8` | 一键关闭所有功能并恢复原值 |
| 其他开关 | — | 禁止生物刷新 / 禁止资源刷新 / 禁止物品掉落 |
| 等级设置 | — | 直接设置角色等级 |
| 物品编辑器 | — | 浏览游戏内物品（中/英文名、ID 搜索），修改已有物品数量、添加未拥有的物品；背包格子满了也能添加（自动在背包末尾新增一格） |

> 所有热键都可以用记事本打开 exe 旁边的 `config.json` 修改（`hotkeys` 字段），保存后重启修改器生效。

## 下载与使用

1. 打开 [Releases](../../releases/latest)，下载最新的 `CrashlandsTrainer_v1.6.5.zip`（压缩包里带 exe、使用说明、更新说明）
2. 解压到任意目录（建议不要放在 `Program Files` 等需要管理员权限的目录）
3. **先启动游戏并读取存档**（进入地图）
4. 双击 `CrashlandsTrainer.exe`。启动时会弹出欢迎/声明窗口，点击「开始使用」后进入主界面
5. 左上角显示「● 已连接 Crashlands.exe — 运行中」即连接成功；随后勾选功能或按热键即可

<details>
<summary>常见问题</summary>

**Q：第一次运行被 Windows 拦住了 / 杀毒软件报毒？**
A：exe 没有数字签名，Windows SmartScreen 会提示「Windows 已保护你的电脑」，点「更多信息」→「仍要运行」即可；PyInstaller 打包的程序偶尔被误报，请添加信任。

**Q：显示「未连接」怎么办？**
A：确认游戏已经启动并进入存档（在地图里，而不是标题画面），修改器会自动连接，也可以点右侧「重新连接」。

**Q：显示「已连接」但物品列表是空的，开了 F9 也没反应？**
A：这是 v1.6.4 及更早版本的一个问题：如果修改器是在游戏还停在标题画面 / 读档过程中打开的，它连上的是读档前的旧数据，读档完成后不会自动换到新的。**v1.6.5 已修复**（会自动发现并重新接管，日志里出现「全局变量表已更新（读档完成）」）；仍建议读完档再开修改器。旧版可以先「重新连接」或重启修改器。

**Q：游戏更新后功能失效？**
A：修改器依赖游戏当前版本的内存结构，游戏更新后可能需要适配更新，属正常现象。

**Q：资源倍率为什么提示数字慢半拍？**
A：左侧的「+物品 (N)」提示在每一刀命中时就取好了数，加上去的数量会滞后一刀显示，实际背包数量是立刻增加的。F9 现在对所有物品获得生效（采集和怪物掉落都算）。

**Q：开了无敌后左上角血量变成几千万？**
A：这是正常的：无敌会把生命池设成最大生命的 1000 倍并冻结回血计时，所以受到攻击只扣掉一点点然后立刻补满——不掉血、不会死。关掉无敌（或关闭修改器）后恢复真实血量。老版本里的"锁血数值"和 F2 锁血已合并进这一个 F1 无敌开关。

**Q：修改的物品会不会保存？**
A：物品改动直接写入游戏内存，游戏保存存档时会一并保存。**修改前建议先备份存档**（`%LOCALAPPDATA%\Crashlands\Game\Saves`）。

**Q：会封号吗？**
A：这是纯单机修改器，不修改游戏文件、不改 Steam 数据、不联网。请自行判断使用风险，详见下方免责声明。

</details>

## 从源码运行

需要 Python 3.9+（64 位）与 Windows 10/11：

```powershell
# 直接运行源码版（无需第三方依赖）
cd trainer
python cl_trainer.py

# 重新打包成 exe（需要 pyinstaller）
pip install pyinstaller
powershell -ExecutionPolicy Bypass -File tools\build_exe.ps1
```

自检脚本（需要游戏正在运行并已进入存档）：

```powershell
cd trainer
python smoke_test.py      # 内存读写与变量定位自检
python test_gather.py     # 获取倍率机制自检（含掉落/未采集时获得、倍率取整）
python test_god.py        # 无敌机制自检（巨大生命池 / 回血倒计时冻结 / 受击补满 / 关闭恢复 / 旧配置迁移）
python test_god_gui.py    # 界面自检（确认只剩一个 F1 无敌开关、状态栏显示正确）
python test_refind.py     # 玩家实例重新定位自检（移速/攻速基线重学、快照重建、累计表缓存重建）
python test_fix.py        # 物品编辑器/数量锁定/资源不减反增回归（新存档无累计表时只校验背包栈）
python test_v164.py       # v1.6.4 回归：INT32 堆叠写入不再越界 20 字节（不损坏相邻条目）、冷却加速合并挥击、旧配置 rapid 自动丢弃
python test_stale.py      # v1.6.5 回归：模拟"读档前就连上"——旧的玩家变量表被识别为失效，全局变量表移动后重建全部缓存，F9 恢复生效
python gui_test.py        # 界面回归测试（会短暂改动数值并恢复）
```

## 目录结构

```
.
├─ trainer/                # 修改器源码
│  ├─ cl_trainer.py        # 界面与逻辑（tkinter）
│  ├─ clmem.py             # 进程内存 / 数据结构读取
│  ├─ item_names.json      # 物品中英文名对照
│  ├─ icon.ico             # 图标
│  ├─ 使用说明.txt          # 随 exe 分发的说明
│  └─ *_test.py            # 自检 / 回归脚本
├─ tools/                  # 打包与测试辅助脚本
├─ docs/                   # README 图与演示 GIF
└─ LICENSE
```

## 声明与许可

- 本软件**免费分享，禁止倒卖**。允许个人免费使用、原样分享；禁止任何形式的付费销售、打包收费或冒充原创。
- 本工具仅供个人单机娱乐与学习交流，**不修改游戏文件、不联网**；因使用本工具造成的任何存档损坏、数据丢失或账号问题，由使用者自行承担，作者不承担责任。
- 本工具与 Butterscotch Shenanigans 无关；《Crashlands》及其全部内容的版权归其开发商 / 发行商所有。
- 详细条款见 [LICENSE](LICENSE)。

---

<div align="center">

作者：**莫吸哥鸡肉卷** &nbsp;·&nbsp; 小黑盒 ID：**43794195** &nbsp;·&nbsp; 更新交流群：**1042115039**

如果这个工具帮到了你，欢迎点个 ⭐ Star 支持一下

</div>
