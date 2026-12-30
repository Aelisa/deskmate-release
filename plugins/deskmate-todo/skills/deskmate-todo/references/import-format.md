# DeskMate 导入格式与参数参考

`SKILL.md` 用到字段时再读这里。所有命令中的 `<exe>` 指已安装或用户提供的 DeskMate 程序路径。

## 标准 JSON

```json
{
  "format": "deskmate-import-v1",
  "target": "项目A",
  "kind": "todo",
  "items": [
    {"content": "整理三个口径并发出", "tag": "项目A", "start": "2026-11-06", "due": "2026-11-10",
     "pinned": true, "detail": "背景、判断依据、下一步写在这里。\n可多行。"},
    {"content": "把结论写进原文档", "target": "归档", "due": "2026-11-12",
     "ref": "projectA:ARCHIVE-001"},
    {"content": "已发出的分析", "done": true}
  ],
  "events": [
    {"title": "评审会", "date": "2026-11-10", "start": "09:30", "end": "10:30",
     "ref": "calendar:20261110-01"},
    {"title": "上海出差", "date": "2026-11-12", "end_date": "2026-11-14",
     "note": "含往返", "ref": "calendar:TRIP-01"}
  ]
}
```

## 字段表

| 字段 | 必填 | 说明 |
|---|---|---|
| `format` | 否 | 固定 `deskmate-import-v1` |
| `target` | 否 | 整批默认清单名；不存在会自动新建，留空进默认清单 |
| `kind` | 否 | `todo`（默认）/ `note`（便签） |
| `items[].content` | **是** | 一句话任务，不带序号、不写背景 |
| `items[].tag` | 否 | 标签，对应界面 `#标签` |
| `items[].detail` | 否 | 说明 / 缘由，支持多行；用户单击卡片看到的就是这段 |
| `items[].start` | 否 | 计划开始日 `YYYY-MM-DD`；与 `due` 一起构成计划区间 |
| `items[].due` | 否 | 计划结束 / 截止日 `YYYY-MM-DD` |
| `items[].done` | 否 | `true` = 已完成 |
| `items[].pinned` | 否 | `true` = 置顶，压过到期日排序 |
| `items[].target` | 否 | 这一条进哪个清单，覆盖外层 `target` |
| `items[].remind_at` | 否 | `YYYY-MM-DD HH:MM` 提醒时间 |
| `items[].ref` | 否 | 外部稳定标识 `<ns>:<key>`（≤120 字符）；待办与便签都支持；同一 ref 已存在即跳过，与 `--keep-duplicates` 无关 |
| `events[]` | 否 | 日程数组，**不归属清单** |
| `events[].title` | **是** | 日程标题 |
| `events[].date` | **是** | 起始日 `YYYY-MM-DD`（缺日期的日程会被丢弃）；跨天日程时为第一天 |
| `events[].end_date` | 否 | 跨天日程**结束日** `YYYY-MM-DD`（含当天）；留空或 ≤ `date` 按单日处理。程序 ≥1.10.5 支持；更老版本忽略此字段、按单日导入 |
| `events[].start` / `end` | 否 | `HH:MM`；只给 `start` 表示「从几点开始」，都不给是全天；跨天日程通常不写时刻（全天） |
| `events[].note` | 否 | 备注 |
| `events[].color` | 否 | `#RRGGBB`，默认主题色 |
| `events[].ref` | 否 | 日程稳定标识，格式同上；按 ref 幂等，无 ref 时按「同日 + 同标题」去重 |

## 常用参数（导入）

| 参数 | 作用 |
|---|---|
| `--import <文件>` | 导入 JSON、Markdown 或文本 |
| `--list <清单名>` | 指定目标清单 |
| `--kind todo\|note\|event` | 指定导入类型 |
| `--tables` | 解析表格行 |
| `--bullets` | 解析普通列表项 |
| `--no-prose` | 不收散文行 |
| `--keep-duplicates` | 关闭去重 |
| `--text "<内容>"` | 直接导入一两句话 |

`--kind event` 时 `--list` 会被忽略（日程是全局的），报告里 `list` 为「（日程，无清单）」。
**读快照（`--export`）、按 ref 改/删待办/便签/日程（`--update-ref` / `--delete-ref`）、撤销导入（`--undo-import`）、插图（`--attach-image`）、其他命令、退出码与回执格式** → 见 `cli-actions.md`。

## 结果校验

报告文件：`%APPDATA%\DeskMate\last-import.json`（`--report` 可改路径）。
`added: 0, skipped: N` 表示内容已存在、去重生效，属于正常结果，不是失败。
完整退出码表与回执格式见 `cli-actions.md`。

## 高频踩坑（导入）

- 🔴 **`--import` 的 payload 必须是完整结构，不能传单条字段补丁**（2026-12-01 踩过）：
  `--import` 只认 `{"format":"deskmate-import-v1","target":"<清单>","items":[{...}]}`。若误传 `{"content":"...","due":"..."}` 这种**只给一条**的补丁结构，程序会按纯文本逐行解析，把 JSON 的每一行都导入成独立待办，产生一堆 `{`、`"due": "2027-01-15",`、`}` 这样的碎片。
  **单条字段补丁只能配 `--set-file`（或 `--set`）用于 `--update-ref`，绝不能用于 `--import`。**
- **碎片清不掉时的处理**：碎片没有 `source_ref`，而 `--delete-ref` 只认 `<ns>:<key>`；`source_ref` 又不在 `--set` 白名单里，所以 CLI 无法清理。只能先备份 `data.db`（`%APPDATA%\DeskMate\data.db`），再用 `sqlite3` 单事务按 id 删除；删除前必须逐条校验特征（无 ref + 无 due_date + 无 detail + content 是 JSON 片段），任一不符即中止。
- **日期不臆测**：没有明确日期就留空字符串；相对时间（「下周三」）先换算成 `YYYY-MM-DD`，算不准就问。
- **content 与 detail 分离**：`content` 只写「要做什么」，背景、判断依据、下一步一律进 `detail`，否则卡片变得又长又难勾。
- **日程必须有日期**：`events[].date` 为空会整条被丢弃。
- **有具体时刻用 events**：塞进 `items` 只会变成带日期的待办，日历上看不到时间段。
- **计划区间 vs 跨天日程**：待办计划区间用 `items` 的 `start` + `due`（列表里显示区间）；跨天日程（出差/请假等日历事件）用 `events` 的 `date` + `end_date`（含结束日）。两者别混用。
- **表格转日程需带时间段**：只有日期的表格行会被当作待办表忽略，避免把任务表整批变成全天日程。
- **去重按压平正文比对**：同一条内容换行差异不会导致重复导入。
- **报告文件优先于 stdout**：程序无控制台，退出码与 `last-import.json` 才是可靠依据。

> 写入前判重 / 合并 / 拆解粒度 / 端到端剧本见 `playbooks.md`。
