# 程序定位、恢复安装与升级（`app-setup.md`）

> 按需加载：只在 `ensure_app.py probe --json` 的 verdict 不是 `ok`、或需要判断/执行版本升级、或要说明安装来源时读本文件。
> 日常任务只需 `probe --json` 拿 `usable_exe` 即可继续。

启动器 `<启动器>` 指本技能目录内 `scripts/ensure_app.py`（纯标准库，Python 3.10+，本机运行）。

## 运行前提

| 项 | 要求 |
|---|---|
| 程序 | 本机有可用 DeskMate，或能从官方源引导安装（Windows，64 位） |
| 权限 | 每次写入前取得用户确认；数据写入 `%APPDATA%\DeskMate`，与程序目录分离 |
| 执行位置 | 必须在本机客户端运行（免费技能）；云端执行无法调用本机程序与 CLI，此类部署不要设为付费资产 |
| 网络 | 仅"发现程序缺失、或版本落后需要技能兜底"时联网；其余全程离线 |
| 版本门槛 | `min_app_version: 2.1.2`（`--mail-api` / `--stock-api` / `--bookmark-api` 需要程序 ≥2.0.9，`--desk-api` 需要程序 ≥2.1.1，便签/日程按 ref 改删与 `--undo-import` 需要程序 ≥2.1.2；更老版本只能做待办导入与升级检查） |
| 降级写入 | 程序缺失且恢复/安装失败时，待办/便签/日程仍可用 `scripts/offline_import.py` 直接写本机 `data.db`，**不要让任务无产出中止**（见下「安装失败降级路径」） |
| 自更新分界 | 程序 ≥1.1.28 时只触发 `--check-update`；低于它才由技能下载安装（旧版 updater 下载有 bug） |
| 本地 API | 邮件走 `<exe> --mail-api <请求.json>`，行情走 `<exe> --stock-api <请求.json>`，书签走 `--bookmark-api`，桌面整理走 `--desk-api`；都不开窗口，结果写报告文件 |

## 启动器子命令

| 命令 | 作用 | 是否联网/安装 |
|---|---|---|
| `probe` | 只探测本机程序 | 否 |
| `probe --online` | 额外读双源清单比对最新版本 | 只读联网 |
| `update --check-only` | 只输出版本判定与建议路径 | 只读联网 |
| `update` | 分层升级：程序能自更新就只触发；不能则下载校验后装 | 视判定 |
| `update-status` | 只读查 pending 包状态 | 否 |
| `ensure` | 缺失时恢复/安装（原流程） | 视判定 |

所有子命令都支持 `--json`；`ensure` / `update` 先用 `--dry-run --json` 看计划。

## verdict 分流

```bash
python "$SKILL_DIR/scripts/ensure_app.py" probe --json
```

| verdict | 含义 | 动作 |
|---|---|---|
| `ok` | 主目录有达标 exe | **继续做版本检测**（下方"版本升级分支"） |
| `portable` | 用户提供的便携版可用 | 用 `usable_exe`，跳到任务本身 |
| `missing_primary` | 主目录缺 exe，但有备份 | **不要直接拿备份导入**——先按"恢复/安装"处理；装不上时走「安装失败降级路径」 |
| `no_program` | 本机完全无程序 | 按"恢复/安装"处理；装不上时走「安装失败降级路径」 |

**版本升级分支**（仅 `ok` 时做；每次调用技能都做一次，这是老用户升级入口）：

```bash
python "$SKILL_DIR/scripts/ensure_app.py" update --check-only --json   # 只看判定，不下载
```

| 字段 | 含义 |
|---|---|
| `outdated` | 本机版本是否落后于官方清单 |
| `latest_version` / `local_version` | 最新 / 本机版本（三段整数比较） |
| `update_route` | `program`＝程序 ≥1.1.28 能自更新；`skill`＝老版本需技能兜底；空＝未落后 |
| `version_check_error` | 双源清单取不到或校验失败（此时不升级，不影响导入） |

按 `outdated` 与 `update_route` 分流：

- **未落后 / 取清单失败**：直接用 `usable_exe` 进入任务。取清单失败只说明网络问题，**不阻断导入/查询**。
- **`program`**：只触发程序自更新，技能不下载、不执行安装包：

  ```bash
  "<exe>" --check-update    # 程序自己下载、校验、等空闲时装
  ```

  触发完立即用当前版本继续任务，不等待升级完成。
- **`skill`**：老版本 updater 有 bug（1.1.27 及之前下不了包），由技能兜底。**先向用户说明并取得确认**：检测到新版本 `<latest_version>`、来源为官方双源清单、约 34 MB、exe 未签名可能被 SmartScreen 拦截。确认后执行：

  ```bash
  python "$SKILL_DIR/scripts/ensure_app.py" update --dry-run --json   # 先看计划
  python "$SKILL_DIR/scripts/ensure_app.py" update --json             # 确认后执行
  ```

  - 程序正在运行时，启动器**只下载不安装**，返回 `action: pending_install`；如实告诉用户"安装包已备好，关掉 DeskMate 后再说一声我就装"，然后**用当前版本继续任务**。
  - 想当场等程序关闭再装：加 `--wait 120`（最多等 120 秒）。
  - 用户拒绝下载：只给官方发布页链接，不强行安装。
  - **下次技能被调用时**，启动器会先检查 pending 包（版本一致 + 哈希对 + 未超过 7 天），程序已关闭就自动装好再继续；包过期或版本已变则丢弃重下。可用 `update-status` 查看状态。

**为什么要单独处理 `missing_primary`**：自动更新中断会在主目录留下 `is-*.tmp` 残留，并在旁边留下 `DeskMate.bak_*` 备份。这些备份不是"已安装"的正式入口，直接拿来导入会跳过修复、掩盖问题，下次更新还会失败。启动器会把备份当**恢复源**，不当"已安装"。

## 恢复 / 安装分支

```bash
python "$SKILL_DIR/scripts/ensure_app.py" ensure --dry-run --json    # 先看它打算做什么
python "$SKILL_DIR/scripts/ensure_app.py" ensure --json              # 确认后执行
```

`ensure` 的顺序：有备份 → 整目录拷回主目录（快、不联网）；无备份 → 双源取官方清单、校验字节一致与安装包 SHA256/size → 静默安装 → 复验。任一步失败停在明确阶段，`--from <stage>` 可续跑（阶段见 `--help`）。

- 用户只给了便携版路径：`--exe "<path>"` 传入，命中 `portable` 即可，不用安装。
- 想跳过备份、强制装最新版：`--force-download`。
- 装完是否启动程序：默认启动；用 `--no-launch` 可关闭（如只导入数据不想弹界面）。
- **下载安装前必须向用户说明并取得确认**：来源、版本、约 34 MB、exe 未签名可能被 SmartScreen 拦截。用户拒绝则停在提示，不强行安装——可给官方发布页链接让用户自行处理。

## 官方安装源（仅安装分支用，需用户确认）

- GitHub：`https://github.com/Aelisa/deskmate-release/releases/latest`
- Gitee：`https://gitee.com/LZTZT/deskmate-release/releases`（国内更稳）

启动器内置这两个源的 `latest.json` 地址，会做字节级交叉校验；校验不通过宁可中止，不取先到的那个。发布页的 `SHA256SUMS.txt` 可与启动器日志人工核对。exe 未签名，SmartScreen 或杀软提示属正常，由用户自行确认信任。安装只写程序目录与开始菜单/卸载入口，不碰 `%APPDATA%\DeskMate` 里的数据。

### 引导版 1.1.21（唯一一次需要手动升级）

低于 `1.1.21` 的程序没有自更新能力，也不在技能兜底范围内。此时**只给一次提示**："新版本已支持自动更新，装好这一次以后就不用管了"，并给官方发布页链接。提示后不重复，也不代老版本升级。

`1.1.21 ≤ 本机版本 < 1.1.28` 属于技能兜底范围（`update_route: skill`），按上节"版本升级分支"处理——这与低于 `1.1.21` 的"只提示"是两回事，不要混淆。

## 安装失败降级路径（重要：不要中止写入任务）

触发条件（任一命中）：`ensure_app.py ensure` 或 `update` 退出码 `11`（清单）/ `12`（下载校验）/ `13`（安装）/ `14`（复验）；没有网络；用户拒绝下载或同意不装。

此时**待办 / 便签 / 日程任务仍必须完成**，走离线写入降级：

```bash
# 1) 照常生成标准导入 JSON（deskmate-import-v1；字段见 import-format.md）
# 2) 直接写本机 data.db（不下载/不安装任何程序，不用再确认安装）：
python "$SKILL_DIR/scripts/offline_import.py" --import "<已生成的导入.json>" --report "<结果.json>"
# 3) 看退出码 + 报告文件：0 成功 / 2 读不到文件 / 3 解析失败 / 4 导入失败 / 5 写报告失败
```

- 回执默认写 `%APPDATA%\DeskMate\last-import.json`，字段与 CLI 一致（`ok` / `added` / `skipped` / `list` / `kind` / `events_added` / `todos_added`），另带 `offline_fallback: true` / `db` / `note`。
- 支持：标准导入 JSON（`items` + `events`，含 `target` / `kind` / `ref` 幂等 / 去重；待办与便签都支持 `ref`）与整份备份 JSON（`lists` / `todos` / `notes` / `events`）；**不解析 Markdown / 纯文本，也不支持按 ref 改删 / 撤销导入 / 邮件 / 行情 / 书签**（这些必须程序在位）。
- 数据完全兼容：建表 DDL 与程序一致（含 `sync_id` / `sync_at`、`source_ref` 唯一索引、默认清单），之后装好/打开 DeskMate 或跨设备同步都能直接读到，**不要重复导入**。
- 汇报口径：明确告诉用户「DeskMate 程序未安装（安装包下载校验失败/无网络），已把 N 条待办 / M 个日程直接写入本机数据，装好或打开 DeskMate 后即可看到」，并把退出码与 `added` / `skipped` 如实报出。
- 首次 `probe --json` 的 `verdict` 为 `missing_primary` / `no_program` 时，快照里已带 `offline_fallback.script`；`ensure` 失败结果也带同一字段，直接用它。
- 底线不变：**离线降级只写数据文件，绝不绕过清单/size/SHA256 校验去安装或运行 exe**。

## 退出码（ensure_app.py）

`0` 成功 / `10` 探测失败 / `11` 清单失败 / `12` 下载校验失败 / `13` 安装失败 / `14` 复验失败 / `15` 参数非法。
非零且程序缺失时按上节走 `offline_import.py` 降级（写入任务不中断）。

## 边界与免责

- 安装/升级分支必须用户确认；用户拒绝时不强行下载/执行任何 exe，只给链接。
- 清单双源字节不一致、SHA256/size 不符、安装非零退出：一律中止并如实报告阶段，不绕过校验。
- 程序 ≥1.1.28 时技能只触发 `--check-update`，**绝不代下载或执行安装包**；只有老版本才走技能兜底。
- 程序正在运行时绝不执行静默安装（安装器会强杀进程、丢未保存输入）；只留 pending 包，等程序关闭。
- 技能只写自己的 `ensure-update.json` / `ensure-state.json`，**绝不碰程序侧 `update-state.json`**。
- pending 包超过 7 天或版本与最新清单不一致即作废重下，不装过时包。
- 版本检查失败（双源清单取不到）不阻断任务，如实说明即可。