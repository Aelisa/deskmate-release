---
name: deskmate-todo
description: This skill should be used when a user wants to turn meeting notes, task lists, checkbox markdown, task tables or ad-hoc reminders into todos, notes or calendar events inside the DeskMate Windows desktop widget. It locates the app, checks its version against the official manifest, and bootstraps or upgrades it only when missing, outdated or not self-update-capable, after verifying a checksum. It generates the standard import JSON, invokes the CLI and verifies the result through last-import.json.
allowed-tools: Bash
version: 1.2.8
min_app_version: 1.1.21
agent_created: true
---

# DeskMate 待办助手

> **安装形态**：本技能为目录型技能，解压后把 `deskmate-todo` 文件夹放到
> `~/.claude/skills/`（Claude Code）或 `%USERPROFILE%\.workbuddy\skills\`（WorkBuddy）即可，
> 不依赖第三方同步器或软链。版本以本文件 frontmatter 的 `version` 与下方「版本记录」为准，
> 不读取任何外部市场元数据。

把对话中的待办、便签、日程写进 DeskMate，不用打开界面。
程序缺失时先把它恢复到可用，再导入。**安装只在"本机确实没有可用程序"或"版本落后且程序无法自己更新"时发生**，
且只接受官方双源清单里校验通过的安装包；程序 ≥1.1.28 时只触发它自带的更新检查，下载与安装仍由程序自己完成。

## 运行前提

**脚本路径（必读）**：本文所有 `python "<启动器>" ...` 中的 `<启动器>` 指**本技能目录内**的
`scripts/ensure_app.py`。客户端的工作目录不固定，执行前先解析绝对路径再调用：

```bash
# 先找到本技能目录（二选一，命中即用）
# 方式一：环境告知了技能目录
SKILL_DIR="<本技能目录的绝对路径>"
# 方式二：未知时搜索（Windows Git Bash，两个宿主的技能目录都查）
SKILL_DIR="$(dirname "$(find ~/.claude/skills ~/.workbuddy/skills -name ensure_app.py -path '*deskmate-todo*' 2>/dev/null | head -1)")/.."
SKILL_DIR="$(cd "$SKILL_DIR" && pwd)"
```

后续命令统一用 `"$SKILL_DIR/scripts/ensure_app.py"`。**不要假设当前目录就是技能目录**，
也不要依赖相对路径 `python scripts/ensure_app.py`——那会在项目目录下执行时找不到脚本。

| 项 | 要求 |
|---|---|
| 程序 | 本机有可用 DeskMate，或能从官方源引导安装（Windows，64 位） |
| 权限 | 每次写入前取得用户确认；数据写入 `%APPDATA%\DeskMate`，与程序目录分离 |
| 执行位置 | 必须在本机客户端运行（免费技能）；云端执行无法调用本机程序与 CLI，此类部署不要设为付费资产 |
| 网络 | 仅"发现程序缺失、或版本落后需要技能兜底"时联网；其余全程离线 |
| 版本门槛 | `min_app_version: 1.1.21`；低于此版本只有一次引导提示，不代升级 |
| 自更新分界 | 程序 ≥1.1.28 时只触发 `--check-update`；低于它才由技能下载安装（旧版 updater 下载有 bug） |
| 启动器 | `scripts/ensure_app.py`（随技能包附带，纯标准库，Python 3.10+） |

## 写入前判重（大模型侧完成，程序不做语义判断）

**判重与合并的决策由你在写入前完成，程序只提供机械动作。** 程序端的精确去重
（ref 幂等 + 正文压平比对）是最后一道保险，不要指望它识别"措辞相近"的重复。
一次"记待办"请求按这个顺序走：

1. **先读现状**：`"<exe>" --export "<临时文件>.json"`（只读快照，含每条的
   `id / content / detail / source_ref / list_id / due_date`）。
2. **语义判重**：把用户要记的每条与快照里**同清单**的未完成待办比对，分三类：
   - **完全相同**：正文就是同一件事 → 什么都不做（ref 幂等也会挡，但别浪费一次调用）。
   - **相似但字面不同**：同一件事的补充或改口径 → 走合并，不要新增。
   - **全新**：确实是新任务 → 走标准 JSON 导入，**务必带 `ref`**。
3. **执行动作**（见下表"写动作"）。
4. **校验回执**：每次动作后读退出码 + `last-import.json`，把 `added / skipped /
   updated / deleted` 如实报给用户。**一次请求里多条时，逐条执行、逐条校验**，
   不要攒一批再跑——某条失败要能定位到它。

判重口径（防止过度合并）：

- 只在**同一清单**内比对：程序按 `list_id` 去重，跨清单相同标题是两条独立任务。
- "相似"要有**实质重叠**：同一对象 + 同一动作，只是措辞不同才算；
  "整理口径"和"发邮件"是两件事，不合并。
- 合并方向是**补充而非覆盖**：用 `--update-ref` 追加 `detail`，保留原有正文与 ref；
  不要把用户没说过的判断写进已有条目。
- 拿不准是不是同一件事 → 问用户，不擅自合并或删除。

## 拆解粒度（一条待办 = 一个可交付物或一个决断点）

判重解决"重复"，本节解决"拆太碎"。**先决定有几条，再写内容**——这两步都必须在调用程序之前完成。

**硬规则**：一条待办只对应**一个可交付物**（一份邮件、一个表、一次上线）或**一个决断点**（等谁拍板、选哪个方案）。同一交付物的多个动作**进 `detail`，不另开条目**。

| 该合并 | 该分开 |
|---|---|
| 同一交付物的多个步骤（出 A 表 → 找 B 确认字段 → 改 C 邮件，最终都交同一份邮件） | 不同**交付物**（邮件 vs 上线 vs 评审材料） |
| 同一批次的多个子项（5 个接口缺口，同一天交同一份表） | 不同**责任人**且互不等待 |
| 同一决断的多个待问方（问 A 问 B 问 C，都为定同一个路线） | 不同**时间窗**（今天必交 vs 下月再说） |
| 主任务与其前置条件（前置没完成，主任务就交不出） | 一个动作确实能独立完成并独立验收 |

**合并的写法**：`content` 只写**最终要交出什么**（"接口梳理材料返工重出（12-10 交新版邮件）"），子项按编号进 `detail`（"必交五项子项：① … ② …"）。这样清单上看到的是"明天要交什么"，detail 里看到的是"怎么做"。

**反面实例（2026-12-09 实际踩过）**：一次接口会议产出 1 个可交付物（返工版邮件），里面含 5 个接口缺口 + 1 个待定路线。当时按"每项缺口一个待办"拆成 7 条，清单被碎片占满，看不到"明天交一份邮件"这个主干。用户当场指出"这本身就是一件事情，待办没必要写这么多"。**正确做法：1 条主待办 + detail 里 6 个子项。**

**判断自检三问**（提交前各问一遍，任一为否就合并）：

1. 这几条**能否在同一天、由同一人、一次交付**完成？能 → 合成一条。
2. 少交其中一条，另外几条**还成立吗**？不成立 → 合成一条（它们是同一交付物的组成部分）。
3. 清单上只有主干那一条，**明天该干什么还清楚吗**？清楚 → 子项不必单列。

**与"逐条执行、逐条校验"的关系**：那条说的是**已经决定有几条之后**的执行纪律（一条失败要能定位）；本节说的是**决定有几条**。两者不冲突——先按本节收敛到最少条数，再逐条执行。

## 接口契约表（程序提供的全部动作）

判重闭环只用得到前四行；其余是程序自带能力，列出供你判断"能做什么"。

| 类别 | 命令 | 作用 | 写回执 |
|---|---|---|---|
| 读 | `--export <文件>` | 只读导出全量快照（lists/todos/notes/events，含 detail 与 source_ref） | 否 |
| 写-新增 | `--import <文件>` / `--text "<文本>"` | 新增待办/便签/日程；ref 相同自动跳过 | 是 |
| 写-更新 | `--update-ref <ref> --set '<json>'` | **按 ref 改一条**：detail/start/due/tag/content/remind_at/done/pinned | 是 |
| 写-删除 | `--delete-ref <ref>` | **按 ref 删一条**（含其附件），同 ref 之后可重新导入 | 是 |
| 只读 | `--version` / `--update-status` | 版本号 / 更新状态 JSON | 否 |
| 触发 | `--check-update` / `--apply-update` / `--refresh-holidays` | 查更新 / 应用更新 / 刷节假日 | 否 |
| 界面 | `--help` | 看程序自带说明 | 否 |

启动器 `scripts/ensure_app.py` 的子命令：

| 命令 | 作用 | 是否联网/安装 |
|---|---|---|
| `probe` | 只探测本机程序 | 否 |
| `probe --online` | 额外读双源清单比对最新版本 | 只读联网 |
| `update --check-only` | 只输出版本判定与建议路径 | 只读联网 |
| `update` | 分层升级：程序能自更新就只触发；不能则下载校验后装 | 视判定 |
| `update-status` | 只读查 pending 包状态 | 否 |
| `ensure` | 缺失时恢复/安装（原流程） | 视判定 |

**更新/删除的关键约束**：

- `--set` 是 JSON 对象，**字段必须是白名单里的名字**，否则退出码 9：
  `content / detail / tag / start / due / remind_at / done / pinned`（`start` / `due`
  对应界面计划开始日与截止日，写 `YYYY-MM-DD`；`done` / `pinned` 用 `true|false` 或 `1|0`）。多余字段一律拒绝，
  这是防 SQL 注入的硬边界，不要试图绕过。
- detail 多行时用 `--set-file <json文件>`，比命令行里塞 JSON 稳。
- 插入图片用独立命令 `--attach-image <图片路径> --attach-ref <ref>`（程序 ≥ 1.1.34）：
  把本地图片落进本机 media/，并在该待办的 detail 末尾追加 `![](media/<uuid>)` 引用。
  这条命令**不在 `--set` 白名单里**，也不要把 `image` 当字段写进导入 JSON；
  图片是本机数据，不进导出快照。返回回执含 `filename` 与 `todo_id`。
- `--update-ref` / `--delete-ref` 需要程序 ≥ 1.1.25。低于此版本会报 ref 未找到
  （退出码 8）或命令不识别；此时**只提示一次**升级，不代用户升级。
- 合并时**先 update 再判断要不要 delete**：把新信息补进已有条目的 detail 就够了，
  只有确认是彻底重复的条目才删。

**退出码（全部动作通用）**：

| 码 | 含义 | 码 | 含义 |
|---|---|---|---|
| 0 | 成功 | 5 | 导出写文件失败 |
| 2 | 读不到输入文件 | 6 | 更新检查失败 |
| 3 | 解析失败 / 补丁参数缺失或非 JSON | 7 | ref 格式非法或缺必填参数 |
| 4 | 导入/更新/删除执行失败 | 8 | 按 ref 没找到待办 |
| 9 | 更新字段不在白名单或类型不对 | 10–15 | 启动器 `ensure_app.py` 专用（见第 1 步） |

**回执文件** `%APPDATA%\DeskMate\last-import.json`，两类格式：

- 导入：`{"ok":true,"added":3,"skipped":0,"list":"...","format":"..."}`
- 更新/删除：`{"ok":true,"action":"update|delete","ref":"...","updated":["detail"],"deleted":true,"list":"...","format":"ref-action-v1"}`

失败时 `ok:false` 且带 `error` 字段。**stdout 不可靠（程序无控制台），一律以退出码 + 回执为准。**

## 工作流

### 1. 定位或恢复程序（必做第一步）

调用启动器，先看它返回什么，再决定下一步：

```bash
python "$SKILL_DIR/scripts/ensure_app.py" probe --json
```

`verdict` 的四种取值决定分支：

| verdict | 含义 | 动作 |
|---|---|---|
| `ok` | 主目录有达标 exe | **继续做版本检测**（下方"版本升级分支"） |
| `portable` | 用户提供的便携版可用 | 用 `usable_exe`，跳到第 2 步 |
| `missing_primary` | 主目录缺 exe，但有备份 | **不要直接拿备份导入**——先按下面"恢复/安装"处理 |
| `no_program` | 本机完全无程序 | 按"恢复/安装"处理 |

**版本升级分支**（仅 `ok` 时做；每次调用技能都做一次，这就是老用户升级的入口）：

```bash
python "$SKILL_DIR/scripts/ensure_app.py" update --check-only --json   # 只看判定，不下载
```

返回里的关键字段：

| 字段 | 含义 |
|---|---|
| `outdated` | 本机版本是否落后于官方清单 |
| `latest_version` / `local_version` | 最新 / 本机版本（三段整数比较） |
| `update_route` | `program`＝程序 ≥1.1.28 能自更新；`skill`＝老版本需技能兜底；空＝未落后 |
| `version_check_error` | 双源清单取不到或校验失败（此时不升级，不影响导入） |

按 `outdated` 与 `update_route` 分流：

- **未落后 / 取清单失败**：直接用 `usable_exe` 进入第 2 步。取清单失败只说明网络问题，**不阻断导入**。
- **`program`**：只触发程序自更新，技能不下载、不执行安装包：
  ```bash
  "<exe>" --check-update    # 程序自己下载、校验、等空闲时装
  ```
  触发完立即用当前版本继续导入，不等待升级完成。
- **`skill`**：老版本 updater 有 bug（1.1.27 及之前下不了包），由技能兜底。
  **先向用户说明并取得确认**：检测到新版本 `<latest_version>`、来源为官方双源清单、
  约 34 MB、exe 未签名可能被 SmartScreen 拦截。确认后执行：
  ```bash
  python "$SKILL_DIR/scripts/ensure_app.py" update --dry-run --json   # 先看计划
  python "$SKILL_DIR/scripts/ensure_app.py" update --json             # 确认后执行
  ```
  - 程序正在运行时，启动器**只下载不安装**，返回 `action: pending_install`；
    如实告诉用户"安装包已备好，关掉 DeskMate 后再说一声我就装"，然后**用当前版本继续导入**。
  - 想当场等程序关闭再装：加 `--wait 120`（最多等 120 秒）。
  - 用户拒绝下载：只给官方发布页链接，不强行安装。
  - **下次技能被调用时**，启动器会先检查 pending 包（版本一致 + 哈希对 + 未超过 7 天），
    程序已关闭就自动装好再导入；包过期或版本已变则丢弃重下。可用 `update-status` 查看状态。

**为什么要单独处理 `missing_primary`**：自动更新中断会在主目录留下 `is-*.tmp` 残留，
同时在旁边留下 `DeskMate.bak_*` 备份。这些备份不是"已安装"的正式入口，直接拿来导入
会跳过修复、掩盖问题，下次更新还会失败。启动器会把备份当**恢复源**，不当"已安装"。

**恢复/安装分支**：

```bash
python "$SKILL_DIR/scripts/ensure_app.py" ensure --dry-run --json    # 先看它打算做什么
python "$SKILL_DIR/scripts/ensure_app.py" ensure --json              # 确认后执行
```

`ensure` 的顺序：有备份 → 整目录拷回主目录（快、不联网）；无备份 → 双源取官方清单、
校验字节一致与安装包 SHA256/size → 静默安装 → 复验。任一步失败停在明确阶段，
`--from <stage>` 可续跑（阶段见 `--help`）。退出码：`0` 成功 / `10` 探测失败 /
`11` 清单失败 / `12` 下载校验失败 / `13` 安装失败 / `14` 复验失败。

- 用户只给了便携版路径：`--exe "<path>"` 传入，命中 `portable` 即可，不用安装。
- 想跳过备份、强制装最新版：`--force-download`。
- 装完是否启动程序：默认启动；用 `--no-launch` 可关闭（如只导入数据不想弹界面）。
- **下载安装前必须向用户说明并取得确认**：来源、版本、约 34 MB、exe 未签名可能被 SmartScreen 拦截。
  用户拒绝则停在提示，不强行安装——此时可给官方发布页链接让用户自行处理。

### 2. 判断导入方式

| 场景 | 方式 |
|---|---|
| 需要精确控制标签、清单、到期日、完成状态 | 标准 JSON（推荐） |
| 有明确起止时间的会议或安排 | JSON 的 `events` |
| 内容本身是 Markdown 勾选清单或任务表格 | 直接把文件交给 `--import` |
| 只有一两句话 | `--text` |

判断原则：有具体时刻用 `events`；只是"某天要做的事"用 `items` 带 `due`；
提前计划、有明确开始和结束日期（无具体时刻）用 `items` 同时带 `start` 与 `due`。

### 3. 生成内容并导入

字段表、示例 JSON 与参数说明见 `references/import-format.md`。命令模板（`<exe>` 来自第 1 步）：

```bash
"<exe>" --import "<导入文件.json>"
"<exe>" --import "会议记录.md" --list 工作 --tables
"<exe>" --text "- [ ] 写周报 #工作 @11-05" --list 工作
"<exe>" --import "会议记录.md" --kind event --tables
```

生成 JSON 时遵守：日期一律 `YYYY-MM-DD`；没有明确日期就留空，**不要编日期**；
`content` 只写"要做什么"，背景与判断依据放进 `detail`；`events[].date` 不能为空；
来源系统有稳定编号时给 `items[].ref` / `events[].ref`（`<ns>:<key>`），它是跨系统状态对齐的唯一依据，
用户之后改文案也不会断；没有编号就留空。

### 4. 校验结果（必做）

程序无控制台输出，以这两项为准：

- 退出码：`0` 成功 / `2` 读不到文件 / `3` 解析失败 / `4` 导入失败 / `5` 只读导出写文件失败 / `6` 更新检查失败
- 报告文件：`%APPDATA%\DeskMate\last-import.json`，形如
  `{"ok": true, "added": 3, "skipped": 0, "list": "项目沟通", "format": "deskmate-import-v1"}`

把 `added` / `skipped` 如实报给用户。`added: 0, skipped: 3` 表示去重生效、内容已存在，不是失败，不要只说"导入成功"。

## 官方安装源（仅安装分支用，需用户确认）

- GitHub：`https://github.com/Aelisa/deskmate-release/releases/latest`
- Gitee：`https://gitee.com/LZTZT/deskmate-release/releases`（国内更稳）

启动器内置这两个源的 `latest.json` 地址，会做字节级交叉校验；校验不通过宁可中止，不取先到的那个。
发布页的 `SHA256SUMS.txt` 可与启动器日志的人工核对。exe 未签名，SmartScreen 或杀软提示属正常，
由用户自行确认信任。安装只写程序目录与开始菜单/卸载入口，不碰 `%APPDATA%\DeskMate` 里的数据。

### 引导版 1.1.21（唯一一次需要手动升级）

低于 `1.1.21` 的程序没有自更新能力，也不在技能兜底范围内。此时**只给一次提示**：
"新版本已支持自动更新，装好这一次以后就不用管了"，并给官方发布页链接。
提示后不重复，也不代老版本升级。

`1.1.21 ≤ 本机版本 < 1.1.28` 属于技能兜底范围（`update_route: skill`），
按上节"版本升级分支"处理——这与低于 1.1.21 的"只提示"是两回事，不要混淆。

## 边界与免责

- 安装/升级分支必须用户确认；用户拒绝时不强行下载/执行任何 exe，只给链接。
- 清单双源字节不一致、SHA256/size 不符、安装非零退出：一律中止并如实报告阶段，不绕过校验。
- 程序 ≥1.1.28 时技能只触发 `--check-update`，**绝不代下载或执行安装包**；只有老版本才走技能兜底。
- 程序正在运行时绝不执行静默安装（安装器会强杀进程、丢未保存输入）；只留 pending 包，等程序关闭。
- 技能只写自己的 `ensure-update.json` / `ensure-state.json`，**绝不碰程序侧 `update-state.json`**。
- pending 包超过 7 天或版本与最新清单不一致即作废重下，不装过时包。
- 版本检查失败（双源清单取不到）不阻断导入，如实说明即可。
- 一次导入控制在几十条以内；超过 100 条先与用户确认清单名和条数。
- 表格转日程时该行必须带时间段（如 `09:30-10:30`）；只有日期的表格行会被当作待办表忽略。
- 命令行参数中的清单名、标签、日期由用户提供或确认，不臆测。
- 本技能依赖用户本机程序与文件路径，云端执行环境下不适用。

## 资源

- `references/import-format.md`：完整字段表、示例 JSON、常用参数与高频踩坑。
- `scripts/ensure_app.py`：程序定位 / 恢复 / 安装启动器 + 版本检测与分层升级（只在本机运行，纯标准库无第三方依赖）。

## 版本记录

| 版本 | 日期 | 变更 |
|---|---|---|
| 1.2.8 | 2026-12-21 | 称呼统一：正文、安装说明与市场文案中旧称「小黄条」全部改为 DeskMate；导入字段与 CLI 契约无变化，兼容当前程序 v1.1.79（`min_app_version` 仍为 1.1.21）；补记本版并重打 `skill/dist/` 产物。 |
| 1.2.7 | 2026-12-09 | 打包收敛为「一份源 + 一个输出目录」：本文件同时服务 Claude Code 与 WorkBuddy，安装说明改为双宿主二选一，脚本搜路径同时查 `~/.claude/skills` 与 `~/.workbuddy/skills`；`tools/pack_skill.py` 一次产出 `skill/dist/deskmate-todo.zip`（市场）与 `deskmate-todo-claude.zip`（Claude），不再维护两份正文。 |
| 1.2.6 | 2026-12-09 | 新增「拆解粒度」一节：一条待办只对应一个可交付物或一个决断点，同一交付物的子项进 `detail`；给出该合并/该分开对照表、合并写法、反面实例与提交前自检三问，解决"把一件事拆成七条碎片"的问题。 |
| 1.2.5 | 2026-12-09 | 从 1.2.4 与 1.2.2 合并为 Claude Code 原生目录技能；补齐 `start` 字段与 `--attach-image` 能力，同时保留 1.2.2 的 `--import` payload 碎片坑、碎片清理、阶段型任务口径三条踩坑；移除市场元数据与软链依赖；版本记录落入正文，避免同步器忽略 frontmatter 字段造成版本漂移；脚本调用改为先解析技能目录绝对路径，规避 Claude Code 工作目录不固定导致的找不到脚本。 |
| 1.2.4 | 2026-12-07 | 增加 `start` 计划开始日字段与 `--attach-image` 插图命令；调整 events/items 判断原则。 |
| 1.2.2 | 2026-11-30 | 市场安装版本；补充 `--import` payload、碎片清理与阶段型任务三条踩坑。 |
