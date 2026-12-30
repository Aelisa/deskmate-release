# 读 / 改 / 删 / 回执 与常用命令（`cli-actions.md`）

> 按需加载：需要读快照、按 ref 改/删待办/便签/日程、撤销导入、插图、或查退出码与回执文件时读本文件。
> 写入字段与示例在 `import-format.md`；邮件/行情各自的 API 在 `mail-api.md` / `stock-api.md`。

## 1. 只读快照 `--export`

```bash
"<exe>" --export "<临时文件>.json"
```

- 纯读分支：不写回执、不通知界面、不改任何计数；父目录不存在会自动创建。
- 输出结构（`export_all()` 原样列）：

```json
{
  "version": 1,
  "exported_at": "…",
  "lists":  [{"id", "name", "kind", "color", "sort", "created_at"}],
  "todos":  [{"id", "list_id", "content", "done", "pinned", "tag", "start_date", "due_date",
              "remind_at", "source_ref", "detail", "created_at", "done_at", "...": "..."}],
  "notes":  [{"id", "list_id", "content", "detail", "pinned", "archived", "source_ref", "created_at", "updated_at"}],
  "events": [{"id", "title", "date", "end_date", "start_time", "end_time", "color", "note",
              "todo_id", "created_at", "source_ref"}]
}
```

- 关键字段：`source_ref` 是按 ref 改/删的依据（空表示该条不能按 ref 操作；非空即 AI/外部写入标记，待办/便签/日程都有）；`todos` 用 `start_date` / `due_date`（界面叫计划开始/截止），`events` 的 `date` 是起始日、`end_date` 是跨天结束日（含当天，空=单日）。
- 快照含 `detail` 等隐私内容：只落本机，不要上传外部服务。
- 退出码：`0` 成功 / `5` 写文件失败。

## 2. 按 ref 改 / 删（待办 / 便签 / 日程）

按 `<ref>` 自动到 todos → events → notes 里找；同一条 ref 可能出现在多类时用
`--kind todo|note|event` 限定。回执带 `kind`（`todo` / `event` / `note`）。

### `--update-ref <ref> [--kind todo|note|event] --set '<json>'` / `--set-file <文件>`

```bash
"<exe>" --update-ref "projectA:ARCHIVE-001" --set '{"detail":"补充一句","due":"2026-11-12"}'
# detail 多行/含引号时用文件更稳
"<exe>" --update-ref "projectA:ARCHIVE-001" --set-file "<补丁.json>"
"<exe>" --update-ref "calendar:20261110-01" --set '{"title":"评审会（改）","end_time":"11:30"}'
"<exe>" --update-ref "ai:N1" --kind note --set '{"content":"新便签正文","pinned":true}'
```

- 补丁必须是非空 JSON 对象；各类型字段严格白名单（白名单外退出码 `9`）：

**待办（`todo`）**

| 补丁字段 | 目标列 | 类型 / 说明 |
|---|---|---|
| `content` | `content` | 字符串，一句话任务 |
| `detail` | `detail` | 字符串，可多行（大段内容用 `--set-file`） |
| `tag` | `tag` | 字符串 |
| `start` | `start_date` | `YYYY-MM-DD`（计划开始日） |
| `due` | `due_date` | `YYYY-MM-DD`（计划结束/截止日） |
| `remind_at` | `remind_at` | `YYYY-MM-DD HH:MM` |
| `done` | `done` | `true/false` 或 `1/0` |
| `pinned` | `pinned` | `true/false` 或 `1/0` |

**日程（`event`）**

| 补丁字段 | 目标列 | 类型 / 说明 |
|---|---|---|
| `title` | `title` | 字符串，日程标题 |
| `date` | `date` | 起始日 `YYYY-MM-DD` |
| `end_date` | `end_date` | 跨天结束日（含当天；空=单日） |
| `start` / `start_time` | `start_time` | `HH:MM` |
| `end` / `end_time` | `end_time` | `HH:MM` |
| `color` | `color` | `#RRGGBB` |
| `note` | `note` | 字符串，备注 |

**便签（`note`）**

| 补丁字段 | 目标列 | 类型 / 说明 |
|---|---|---|
| `content` | `content` | 字符串，便签正文 |
| `detail` | `detail` | 字符串，说明 / 缘由（可多行） |
| `color` | `color` | 字符串 |
| `pinned` | `pinned` | `true/false` 或 `1/0` |
| `archived` | `archived` | `true/false` 或 `1/0`（归档 / 取消归档） |

- 回执 `updated` 列的是目标列名（如 `["detail","due_date"]`）。
- 合并方向：**先 update 追加信息，确认彻底重复再 delete**，不要反过来。
- 类型不对（例如给便签传 `tag`，或给文本列传数字）退出码 `9`；按 `--kind` 限定类型却找不到退出码 `8`。

### `--delete-ref <ref> [--kind todo|note|event]`

```bash
"<exe>" --delete-ref "projectA:ARCHIVE-002"
"<exe>" --delete-ref "ai:N1" --kind note
```

- 删除该待办 / 日程 / 便签（待办/日程/便签正文引用的图片附件一并清理），**不可逆**；之后同一 ref 可再次导入。
- ref 格式 `<ns>:<key>`（≤120 字符）；非法缺参退出码 `7`，找不到退回码 `8`。

### `--undo-import`（撤销最近一次导入新增）

```bash
"<exe>" --undo-import
```

- 每次 `--import` 成功**实际新增**条目后，会把本批 `kind / id / ref` 记到
  `%APPDATA%\\DeskMate\\last-import-undo.json`（覆盖上一批）；`--undo-import` 按它删除这批新增条目并清掉记录。
- 只撤一次；之后同一 ref 可重新导入。某条若已被删掉或改成别的 `source_ref` 会跳过，不误删。
- 只处理新增：**不回滚 `--update-ref` 的字段修改，也不恢复 `--delete-ref` 删掉的内容**（那些请重新导入）。
- 没有可撤销记录，或条目都已不存在 → 退出码 `8`、回执 `ok:false`。

### `--attach-image <图片路径> --attach-ref <ref>`

```bash
"<exe>" --attach-image "D:/tmp/图.png" --attach-ref "projectA:ARCHIVE-001"
```

- 仅支持已有**待办**（没有该 ref 返回退出码 `8`）；图片必须可解码（否则 `2`）。
- 图片落本机 `%APPDATA%\DeskMate\media\`，待办 `detail` 末尾追加 `![](media/<uuid>)`，并登记附件索引。
- **不写 `last-import.json`**：以退出码 `0` 为准；成功后可 `--export` 看该条 `detail` 末尾是否含 `![](media/…)`。
- 图片不进 `--export` 快照 / 备份 / 导入契约；不要把 `image` 当字段写进导入 JSON 或 `--set` 白名单。
- 需要程序 ≥ 1.1.34。

## 3. 常用命令一览

| 命令 | 作用 |
|---|---|
| `--import <文件> [--list 名称] [--kind todo\|note\|event] [--tables] [--bullets] [--no-prose] [--keep-duplicates]` | 导入 JSON / Markdown / 文本（字段见 `import-format.md`） |
| `--text "<内容>" [--list 名称] [--kind todo\|note\|event]` | 直接导入一两句话 |
| `--export <文件>` | 只读导出快照 |
| `--update-ref <ref> [--kind todo\|event\|note] --set <json>` / `--set-file <文件>` | 按 ref 改待办 / 日程 / 便签（白名单） |
| `--delete-ref <ref> [--kind todo\|event\|note]` | 按 ref 删待办 / 日程 / 便签 |
| `--undo-import` | 撤销最近一次导入实际新增的条目（只撤一次） |
| `--attach-image <路径> --attach-ref <ref>` | 给待办追加图片引用（仍只支持待办） |
| `--version` | 打印版本号（无 JSON） |
| `--update-status` | 只读更新状态 JSON（stdout） |
| `--check-update` | 检查并下载新版（不安装；输出 JSON） |
| `--refresh-holidays` | 联网刷新今年+明年节假日；写 `last-import.json`（`action: refresh-holidays`） |
| `--help` | 程序自带说明 |

- `--apply-update` 是程序自更新 helper 调用的内部入口，LLM 不要直接调用；升级走 `ensure_app.py`（见 `app-setup.md`）。
- `--report <路径>` 可改结果文件位置（邮件/行情各自默认 `last-mail.json` / `last-stock.json`）。

## 4. 退出码（通用 CLI）

| 码 | 含义 | 码 | 含义 |
|---|---|---|---|
| `0` | 成功 | `5` | 导出写文件失败 |
| `2` | 读不到输入文件 | `6` | 更新检查失败 |
| `3` | 解析失败 / 补丁参数缺失或非 JSON | `7` | ref 格式非法或缺必填参数 |
| `4` | 导入 / 更新 / 删除执行失败 | `8` | 按 ref 没找到条目 / 没有可撤销的导入 |
| `9` | 更新字段不在白名单或类型不对 | `10` | 被策略禁止的动作（邮件发送/删除/移动、行情交易/改自选等） |

- `--mail-api` / `--stock-api` 各自还有细分 `error_code`，见 `mail-api.md` / `stock-api.md`。
- `ensure_app.py` 有独立退出码 `10–15`（见 `app-setup.md`），与这里的 `10` 含义不同。

## 5. 回执文件

默认 `%APPDATA%\DeskMate\last-import.json`（`--report` 可改路径）：

- 导入：`{"ok":true,"added":3,"skipped":0,"list":"工作","format":"table-md","undo_available":true}`（JSON 导入 `format` 为 `deskmate-import-v1`；`undo_available:true` 表示刚写了撤销记录）
- 更新/删除：`{"ok":true,"action":"update|delete","ref":"…","kind":"todo|event|note","updated":["detail"],"deleted":true,"list":"…","format":"ref-action-v1","gui_notified":true}`（`list` 仅待办带）
- 撤销导入：`{"ok":true,"action":"undo-import","deleted":{"todo":1,"event":0,"note":0},"skipped":0,"batch_at":"…","format":"undo-import-v1"}`
- 刷节假日：`{"ok":true,"action":"refresh-holidays","updated":[…],"missing":[…],"message":"…"}`
- 失败时 `ok:false` 且带 `error` 字段。

**stdout 不可靠（程序无控制台），以退出码 + 回执文件为准。** `--attach-image` 例外（无回执，见上）。