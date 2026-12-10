# 四六级冲刺 · CET Sprint Desktop

一款 **完全离线** 的大学英语四、六级训练桌面软件。原生窗口、单机数据库、无需账号、无需联网；今日计划、词卡、听力、阅读、写作、翻译、错题复习与学习进度都在一个应用里完成。

技术栈：Python 3.11–3.13 · PySide6 6.9 · Py-FSRS 6.3.4（MIT） · SQLite · PyInstaller。**不是网页，也不依赖浏览器。**

![今日计划](docs/screenshots/today.png)

## 为什么是桌面软件

- **离线可用**：断网、无账号、无后端，所有练习与记录保存在本机。
- **原生交互**：听力倍速播放、阅读左右分栏、写作计时、快捷键与窗口缩放。
- **数据可控**：数据库是普通 SQLite 文件，可随时备份、导出、恢复。
- **可安装分发**：macOS 生成 `.app`，Windows 生成 `.exe`，Linux 生成可执行目录，均由 PyInstaller 打包。
- **旧数据可迁移**：保留旧版 `cards` / `reviews` 表，并在首次启动时增量迁移。

## 功能一览

### 今日计划
按每日可用分钟硬上限生成分段训练任务（仅作训练估时，非强制计时或 130 分钟全真模拟）：15–20 分钟优先保住听力（8 分钟）与写作（7 分钟），20 分钟补到期词卡（5 分钟）；25–59 分钟继续优先听写并按余量加入词卡/阅读；60 分钟涵盖词卡、听力、阅读与写作（合计 60 分钟），75 分钟及以上再纳入翻译；缺少核心材料时自动回退至可用专项或导入提示。任务完成状态写入数据库，第二天重新计算；支持“继续上次未完成的练习”；计划行存在未完成草稿时显示「有草稿」与「继续草稿」（即使当日已完成也保留独立「已完成」徽章与计数）并按该行草稿会话 ID 与原模式恢复，无草稿时保留「已完成 / 再做一次」或「开始」；计划行将状态徽章独立成行并对长标题按需省略（悬停与读屏保留全文），避免窄窗或放大字号时出现横向溢出。

### 词卡与间隔复习
- 四级 / 六级独立词库，正面回忆、翻面揭晓。
- 保持“先回忆、再揭晓”与 4 档评分快捷键（`1` 忘了 / `2` 困难 / `3` 记得 / `4` 熟练），离线接入官方 **Py-FSRS 6.3.4**（MIT 许可，仅依赖 `typing-extensions`，不引入 `torch`/`numpy`/`pandas`，不含优化器；仅作离线间隔调度，不宣称提高四六级成绩）。
- 升级旧库时**不批量改写已有 `due` 或篡改 `reviews`**；仅在单张词卡首次新评分时按 UTC 与 `(reviewed, id)` 稳定顺序惰性回放可核实历史；若旧历史不完整或含无效评分，保留原记录不伪造，显式提示并从新 FSRS 状态开始。SQLite 到期以 UTC 秒存储（`due <= now` 判为到期）；提前错词复盘会保留原有长期到期时间并以独立 `mode='vocab_early'` 写入日志（保留练习、错词与日志展示，但在首次正式评分惰性回放时自动排除，不重写旧历史 `mode` 也不排除普通历史）。
- 复习页集中处理到期词卡，统计连续练习天数与到期数量。

### 英语听力助学
- 返回听力列表时，键盘焦点回到同一材料的「开始 / 继续」按钮；列表为空时回到「导入听力包」；多份听力材料并存时，每行「继续」严格按该行草稿会话 ID 与原严格/助学模式恢复。
- 听力和阅读的长标题随应用字号设置缩放，窄窗单行省略；悬停或使用读屏可获取全文，窗口足够宽时恢复完整显示。
- 退出听力或阅读练习时清除旧题名、悬停提示与无障碍名称，重新打开时显示新题名。
- 阅读练习关窗时先保存作答与滚动位置，再停止自动保存计时器，避免回调访问已关闭的数据库。
- 切换听力材料会清除上一套的当前句字幕；正常续听仍按保存的进度恢复。
- 0.75× / 1.00× / 1.25× 倍速，进度拖动，断点续听。聚焦进度条后，方向键跳 5 秒，PageUp/PageDown 跳 15 秒，Home/End 跳首尾；严格练习期间不可跳转。
- **原词提示**：音频说到题干关键词时，在对应选项上高亮原词。
- **同义转述提示**：音频用另一种说法表达时，提示该说法对应哪个选项。
- “这里没听清”书签；交卷后逐题显示正确答案、错因、原文片段，并可回听证据句。
- 严格模式关闭倍速、拖动和全部提示，模拟一次成型；助学模式记录提示使用情况。
- 未交卷听力支持点击「重做本题」显式清空当前草稿并从 `00:00` 重新开始（不自动播放、保持原有严格/助学模式，保留已完成历史、错题与其他题组草稿；取消或按 `Esc` 保持不变，数据库异常时事务回滚并保留原草稿）。

### 阅读：左文右题
- 默认 55:45 左右分栏，左侧原文、右侧题目；窗口窄于 780px 时自动切成单栏，“显示原文 / 显示题目”随时切换，宽窗口恢复分栏与上次偏好。
- 重新打开文章会恢复上次滚动位置；快速切换、退出或关窗不会触发旧文章的滚动回调。
- 题目定位到段落，作答后高亮证据句；支持逐题前进 / 后退；键盘选答后保留选项焦点，可用方向键换选项；底部题号在分栏和放大字号时保持单行显示。
- 交卷后显示每题正确率、答案与解析，并保留段落证据。

### 写作
- 题目、提纲、建议字数与计时器。
- 草稿自动保存在本地，列表点击「继续草稿」严格沿用原模式与会话；交卷前不写入默认自评分，未评记录记为「未自评」（不计作 0 分）。
- 严格模式交卷前隐藏提纲、范文与量表，保留字数与计时；交卷后展开范文与三维量表（需选满 3 项后显式点击「保存自评」，区分真实 `0` 分与未自评，明确标示“练习自评，不折算 CET 报道分”）。

### 翻译
- 中文原文、参考译文、信息点清单。
- 逐句对照自查，按信息点覆盖率给出完成度反馈。

### 错题复习
按材料、题型、错因聚合错题；点击单道错题的「回看这道题」会按对应作答记录与题号直达：阅读直接落到所点题号的原作答与解析，听力定位并滚动到该题卡片与右侧复盘锚点（不自动播放、不自动跳转音频时间），且不污染普通查看或未完成草稿进度。错因选项包括“没听到 / 听错 / 词不认识 / 定位错 / 时间不够”等，便于形成弱项画像。

### 资料导入
内置 8 份原创示范材料（CET4 / CET6 各 4 类），同时支持导入本地 JSON 材料包。导入前会校验字段、音频路径、题目答案、段落引用与听力时间区间（已知声明时长时对 `segments` / `hints` / `evidence` 统一按路径校验，拒绝起点越界并允许末尾 250ms 偏差；无声明时长的 schema 1/2 老题包保持可导入与可练习，复盘时按实际 Qt 解码时长隐藏或拒绝越界回听入口）；材料复制进应用数据目录，源文件移动不会破坏历史记录。格式见 [docs/CONTENT_FORMAT.md](docs/CONTENT_FORMAT.md)。

### 进度与设置
- 四项核心指标：连续练习、累计时长、平均正确率、到期词卡。
- 14 天活动柱状图、分项正确率、最近练习记录。
- 字号缩放、阅读分栏偏好、考试日期、每日分钟预算。
- 数据目录一键打开；SQLite 在线备份与恢复。

| 阅读分栏 | 听力提示 |
| --- | --- |
| ![阅读](docs/screenshots/reading.png) | ![听力](docs/screenshots/listening.png) |

| 窄窗单栏（900×620） |
| --- |
| ![窄窗阅读](docs/screenshots/reading-narrow.png) |

| 学习进度 |
| --- |
| ![进度](docs/screenshots/progress.png) |

## 快速开始

### 方式一：下载打包版（macOS）

本地 `dist/` 目录提供 `CET-Sprint-macOS-arm64.zip`（仓库不提交二进制）。解压后把 `CET Sprint.app` 拖入“应用程序”。

当前构建使用 ad-hoc 签名，未经过 Apple 公证。首次打开若提示“无法验证开发者”，请在 Finder 中右键应用选择“打开”，或执行：

```bash
xattr -dr com.apple.quarantine "/Applications/CET Sprint.app"
```

Windows 与 Linux 包由 CI 在对应系统上构建，产物名称分别为 `CET-Sprint-Windows-x86_64.zip` 和 `CET-Sprint-Linux-x86_64.tar.gz`。

### 方式二：从源码运行

```bash
python3.12 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m cet_sprint
```

无显示器环境（CI / 远程调试）使用 Qt 的 offscreen 平台：

```bash
QT_QPA_PLATFORM=offscreen python -m cet_sprint --smoke-test
```

### 数据目录

默认使用系统单层应用数据目录（与旧版一致；若仅在旧 0.2.0 双层 `CET Sprint/CET Sprint` 目录已有数据，会自动沿用而不隐藏；若单层与双层目录同时存在，应用**不会自动合并或覆写任意数据库**——启动时明确询问，关闭/按 `Esc`/取消将直接退出且不写入选择标记也不打开任一库；仅在明确选择且目标库成功打开后以原子替换写入 `.active_data_root`（若打开目标库或写标记失败则明确提示并干净退出，不启用错误库）。在「设置 → 数据」切库时会先校验目标库可打开且可写、再保存当前全部活跃练习草稿并原子写入选择标记，任一步失败均中止切换并保留原库、原标记与活跃会话；切库成功后清空听力/阅读/写作/翻译旧会话与计时器并退回列表，防止旧草稿串写新库；也可随时通过 `CET_SPRINT_DATA_DIR` 显式指定）：

- macOS：`~/Library/Application Support/CET Sprint`
- Windows：`%APPDATA%\CET Sprint`
- Linux：`~/.local/share/CET Sprint`

可在“设置 → 数据”中查看并打开真实路径。也可以用环境变量覆盖，适合便携使用或测试：

```bash
CET_SPRINT_DATA_DIR=/path/to/data python -m cet_sprint
```

目录结构：

```text
study.sqlite3     # 学习记录、材料索引、设置
content/          # 导入材料与音频副本
backups/          # 备份文件
logs/             # 运行日志
```

## 测试

```bash
pip install -r requirements-dev.txt
QT_QPA_PLATFORM=offscreen python -m pytest -q
```

测试覆盖内容校验与幂等导入、单层/双层数据目录保护与显式切换（保护原句 `sentence`/`material_id` 与阅读进度、不自动合并覆写）、旧库（含 `listening_drafts` 与旧版 `cards`/`reviews`）只读无损迁移、备份恢复、会话恢复、同 URL 严格/助学切换续播与晚到 `0` 防护、坏音频切回正常包恢复与迟到错误隔离、未交卷听力原子重做与外层事务 `SAVEPOINT` 回滚、听力区间边界校验与复盘实际时长安全定位、写作严格模式续写/未自评与真 `0` 分区分/跨题量表隔离/文本重复提交幂等性/显式会话 ID 同材同型校验、Py-FSRS 6.3.4 四档官方输出一致性、旧库惰性回放与无效历史回退、旧卡未初始化前提前错词复盘成对回归（`mode='vocab_early'` 排除回放但保留错词/日志展示）、学习/复习/重学状态不退化、原子回滚与重复按键防护、重复交卷、计划生成（预算硬上限、短时听写优先与缺材回退）、今日页重复刷新子布局清理、今日计划行草稿状态与原模式透传、窄视口大字号计划行防横向溢出、统计口径、主导航、听力和阅读错题回看（验证材料、原作答记录与所点题号一致，阅读直达目标题且不污染草稿/阅读进度，听力滚动并锚定目标复盘区块且不自动播放或 seek，覆盖听力回看时关闭窗口的媒体回调）、阅读分栏与窄窗单栏、阅读键盘选答焦点、阅读滚动恢复与关窗清理、听力提示、切换材料字幕隔离、多听力行「继续」按行绑定草稿模式、返回列表焦点恢复与键盘进度定位、写作侧栏滚动、翻译信息点勾选与设置持久化。当前为 **92 项通过**（路径测试通过局部 mock `QStandardPaths.writableLocation` 跨平台覆盖单层/双层目录与环境覆盖，模拟只读 `OSError`/`sqlite3.Error` 验证切库失败回退，并覆盖 PyInstaller 依赖许可原文随包与 Linux 打包产物的 `readelf` 导入 `GLIBC` 版本校验）。

macOS 上如果 Qt 平台插件被云同步工具标记为隐藏文件，可能导致 `Could not find the Qt platform plugin "cocoa"`。测试夹具会自动复制插件规避；手动运行时执行：

```bash
chflags -R nohidden .venv/lib/python*/site-packages/PySide6/Qt/plugins
```

## 打包

```bash
pip install -r requirements-dev.txt
python packaging/build.py
```

脚本会：在临时目录构建（避免云同步目录的扩展属性破坏 macOS 签名）→ Linux 下用 `readelf -W --dyn-syms` 检查包内所有 ELF 的导入（`UND`）`GLIBC` 符号版本不高于 `2.39`（对应 Ubuntu 24.04 LTS 基线）→ macOS 下清理 xattr 并 ad-hoc 签名 → 在非源码目录运行 `--smoke-test` → 生成压缩包到 `dist/`。

| 平台 | 产物 |
| --- | --- |
| macOS | `dist/CET-Sprint-macOS-arm64.zip`（内含 `.app`） |
| Windows | `dist/CET-Sprint-Windows-x86_64.zip`（内含 exe 目录） |
| Linux | `dist/CET-Sprint-Linux-x86_64.tar.gz` |

PyInstaller 使用 **onedir** 模式：启动比 onefile 快，内置示范材料可以直接查看和替换；并随包附带 `fsrs`（MIT）与 `typing-extensions`（PSF-2.0）的许可原文（位于包内 `licenses/fsrs/` 与 `licenses/typing_extensions/`）。打包配置在 [packaging/cet_sprint.spec](packaging/cet_sprint.spec)，入口为 [packaging/entry.py](packaging/entry.py)。

## 持续集成

[.github/workflows/ci.yml](.github/workflows/ci.yml) 将 Linux 测试与打包运行器固定为 `ubuntu-24.04`（不跟随已迁移至 Ubuntu 26.04 / glibc 2.43 的 `ubuntu-latest`，避免随包系统库引入高于 2.39 的 `GLIBC` 依赖），同时保留 `windows-latest`：

1. Linux 安装 Qt 与多媒体运行库（`libegl1`、`libgl1`、`libxkbcommon-x11-0`、`libdbus-1-3`、`libpulse0`、`libva-drm2`）；
2. Python 3.12 安装依赖并在 `QT_QPA_PLATFORM=offscreen` 下执行完整单测；
3. 运行 `python packaging/build.py` 完成打包、Linux ELF 导入 `GLIBC <= 2.39` 校验与非源码目录 `--smoke-test`；
4. 上传 Artifacts（`CET-Sprint-ubuntu-24.04`、`CET-Sprint-windows-latest`）。

**目标基线与实测区分**：
- **目标兼容基线**：Linux x86_64 以 Ubuntu 24.04 LTS（`glibc 2.39`）为最低构建基线，面向 `glibc >= 2.39` 的桌面发行版（如 Ubuntu 24.04+、Debian 13 等）；Windows 面向 x86_64。
- **实际测试范围**：CI 仅代表 `ubuntu-24.04` 与 `windows-latest` 在 `QT_QPA_PLATFORM=offscreen` 下的自动化单测、ELF 符号校验与打包冒烟结果；macOS arm64 实机验证仅对应早期预览版本，本次改动尚未重测（托管运行器暂不纳入自动矩阵）。不承诺未实测的发行版、ARM Linux 或未完成真机桌面验收的环境；正式发布前仍需取同一提交的 CI 产物在目标 Linux / Windows 主机做断网独立目录验收。

## 设计取舍

- **为什么不用 Web**：断网稳定性、原生音频控制、单文件数据库和离线分发是这款产品的核心，Web 方案会重新引入服务器、账号与浏览器兼容成本。
- **为什么 onedir**：onefile 每次启动都要解压 Qt 与音频，首屏明显更慢；onedir 结构也更利于排查资源问题。
- **为什么自评而非自动评分**：写作与翻译不接大模型、不上传作文，评分只能作为形成性反馈；界面明确标注“自评”，不伪装成权威分数。
- **为什么首次启动导入示范内容**：内容注册是幂等的，同一份材料不会重复写入；用户删除后不会被强制复活。

## 项目结构

```text
cet_sprint/
  app.py            # 应用入口与 smoke test
  paths.py          # 资源 / 数据目录
  db.py             # SQLite、迁移、备份、恢复
  content.py        # 材料校验、导入、示范内容注册
  session.py        # 练习会话状态机、判分、断点恢复
  scheduler.py      # 今日计划
  stats.py          # 进度统计
  ui/               # 今日、练习、复习、资料、进度、设置
  resources/        # 图标、8 份示范 JSON、2 段合成音频
tests/              # 单元测试 + Qt offscreen 测试
packaging/          # PyInstaller spec、构建脚本、图标
docs/               # 实施计划、内容格式、技术笔记、截图
```

## 已知限制

- 内置听力是 TTS 合成示范，不是真人录音或考试真题；题目、解析与时间轴欢迎继续扩充和复核。
- 跨平台打包与基线限制：Linux CI 固定在 `ubuntu-24.04`（glibc 2.39 基线）构建，不支持 `glibc < 2.39` 的更旧发行版；Windows 由 `windows-latest` CI 覆盖；macOS arm64 仅早期预览版本有本地验证（本次尚未重测）。非实测发行版与真机桌面音频输出以目标主机实测为准。
- macOS 包未使用 Developer ID 签名与公证，分发时会有 Gatekeeper 提示。
- 写作 / 翻译为规则化自评与自查，不提供自动语言评分。
- 不包含云同步、账号体系、在线题库或 AI 批改；这些能力需要网络与后端，和“离线优先”的定位冲突。

## 从旧版升级

旧版根目录的 `cet_sprint.py` / `cet_listening.py` 单文件原型已由 `cet_sprint/` 包取代。首次启动新版本会：

1. 打开原单层目录下的 `study.sqlite3`（若同时存在双层 `CET Sprint/CET Sprint/study.sqlite3`，不自动合并或删移原库，启动时提示并在「设置 → 数据」支持无损切换）；
2. 保留 `cards`、`reviews` 表并迁移词卡与复习记录；
3. 只读无损迁移同目录旧版 `listening.sqlite3` 中的 `listening_attempts` 与 `listening_drafts`（不删移原库，保留更新的现有草稿）；
4. 增量创建材料、题目、作答、事件、计划等新表，并注册 8 份内置示范材料。

升级前建议在“资料 → 数据备份”中先导出一份备份。

## 许可

仓库当前未附开源许可证。内置示范文本、题目和合成音频为原创演示内容；在补充明确许可证前，请勿将代码或内容直接再分发。
