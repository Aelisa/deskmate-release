# DeskMate 本地桌面整理 API（`--desk-api`）参考

> `SKILL.md` 用到桌面栅栏 / 规则 / 快照时再读这里。程序要求 ≥ 2.1.1。
> 完整项目文档在仓库 `docs/桌面接口.md`；本文件是随技能包分发的精简契约。

## 调用方式

```bash
"<exe>" --desk-api "<请求.json>" [--report "<结果.json>"]
```

- 请求文件：UTF-8 JSON，顶层 `format` 固定 `"deskmate-desk-api-v1"`，最大 64 KB。
- 结果默认写 `%APPDATA%\DeskMate\last-desk.json`，`--report` 可改路径（父目录自动创建）；失败也写 `ok: false`。
- 不监听端口、不联网、不弹出界面；改动类动作成功会通知已打开的界面刷新。
- **边界**：只操作本机 DeskMate 的栅栏 / 归属 / 规则 / 快照数据库；**不移动、不重命名、不删除磁盘上的真实文件**（真实文件操作只由用户在桌面界面里主动触发）。
- 除 `action` / `format` 外**未知字段直接拒绝**（退出码 `7`）；`action` 不在白名单退出码 `9`。

## 条件格式（规则与智能栅栏共用）

条件数组，**全部满足（AND）**才命中；`conditions` 为空非法。

| type | 字段 | 含义 |
|---|---|---|
| `type` | `value`: `folder` / `program` / `document` / `image` / `other` / `file` | 项目类型（`file` = 任意非文件夹） |
| `ext` | `exts`: 扩展名数组（不含点，小写，1~60 个） | 扩展名命中 |
| `name` | `value`: 1~80 字关键词或通配符（含 `*`/`?` 时按通配符） | 名称包含 / 匹配 |
| `recent` | `days`: 1~36500 整数 | 最近 N 天内修改 |
| `size` | `op`: `gt` / `lt`，`mb`: 非负数字 | 文件大小大于 / 小于 MB |

## 动作总表

| action | 作用 | 关键字段 |
|---|---|---|
| `status` | 桌面目录、桌面项目数、栅栏/规则/快照计数 | 无 |
| `list_fences` | 列出栅栏（含 `item_count`；智能栅栏带 `filter` 与 `conditions_text`） | 无 |
| `create_fence` | 新建栅栏 | `title` 必填；`kind`=`fence`（默认）/ `smart`；`color` 可选；智能栅栏需 `filter` |
| `update_fence` | 改栅栏属性 | `id` 必填；再给 `title`/`color`/`filter`/`collapsed`/`locked`/`x`/`y`/`w`/`h` 至少一项（`w=0`/`h=0` 用统一默认尺寸 320×368；内容超出时画布内滚动） |
| `delete_fence` | 删除栅栏（收件栏不可删；项目回到收件栏；删除前自动存快照） | `id` 必填 |
| `list_items` | 列当前桌面项目与归属（不含智能栅栏的实时结果） | `fence_id` 可选（`0`=桌面收件栏）；`limit` 1–2000（默认 500） |
| `move_item` | 把桌面项目改归到某个栅栏（只改归属，不动文件） | `path`（来自 `list_items`）、`fence_id`（`0`=收件栏；不能放进智能栅栏） |
| `list_rules` | 列出整理规则（按优先级顺序，带目标标题与条件文案） | 无 |
| `add_rule` | 新增整理规则（默认排最前，优先于内置规则） | `conditions` 必填、`target_id` 必填；`name`、`enabled` 可选 |
| `delete_rule` | 删除规则 | `id` 必填 |
| `apply_rules` | 重新扫描桌面并应用规则（只改归属） | `reset_manual` 布尔，默认 `true`（清掉手动摆放标记后全部重算） |
| `snapshot_save` | 保存栅栏布局快照（栅栏位置/大小/折叠/归属，不存规则） | `name` 必填（≤60 字） |
| `snapshot_list` | 列出快照（含 `auto` / 计数） | 无 |
| `snapshot_restore` | 恢复快照（恢复前自动存「恢复快照前」；规则按栅栏标题保留） | `id` 必填 |
| `export_config` | 导出整份配置 JSON（栅栏 + 归属 + 规则） | `path` 必填（输出文件） |
| `import_config` | 导入整份配置（导入前自动存快照；规则无对应目标时丢弃） | `path` 必填 |

`delete_fence` / `update_fence` / `move_item` / `snapshot_restore` / `add_rule` 的目标 id 或路径不存在 → 退出码 `8` / `not_found`。

## 响应要点

- 公共字段：`ok`、`format`、`action`、`generated_at`；改动类动作成功带 `gui_notified`。
- `status`：`desktop_dir`、`desktop_items`、`fences`、`smart_fences`、`items`、`rules`、`snapshots`。
- `list_fences`：`count`、`fences[]`（`id/kind/title/color/collapsed/locked/x/y/w/h/sort/item_count`，智能栅栏另有 `filter`/`conditions_text`）。
- `create_fence` / `update_fence`：`fence{...}`。
- `list_items`：`total`、`count`、`truncated`、`items[]`（`path/name/type/ext/is_dir/size/mtime/fence_id/fence_title/manual/shell`）；`shell=true` 是回收站/此电脑等系统虚拟图标（`path` 形如 `shell:::{GUID}`），只能打开与改归属，不能重命名/删除。
- `list_rules`：`count`、`rules[]`（`id/name/conditions/conditions_text/target_id/target_title/enabled/sort`）。
- `apply_rules`：`moved`、`new`、`scanned`、`rules`、`reset_manual`。
- `snapshot_list`：`count`、`snapshots[]`（`id/name/auto/created_at/fence_count/item_count`）。
- `export_config` / `import_config`：`file`、`fences`、`items`、`rules`（导入另带 `moved`）。

## 退出码与错误

| 退出码 | 含义 | `error_code` |
|---|---|---|
| `0` | 成功 | — |
| `2` | 读不到请求文件 / 配置文件 | `file` |
| `3` | 非法 UTF-8 JSON / 非对象 / `format` 不匹配 / 超 64 KB / 配置文件或快照内容无效 | `parse` |
| `4` | 执行失败 | `execute` |
| `5` | 结果 / 导出文件写失败 | `write` / `report` |
| `7` | 缺 action / 参数非法 / 未知字段 / 类型不对 / 条件非法 / 删收件栏 / 放进智能栅栏 | `bad_request` |
| `8` | 栅栏 / 规则 / 快照 / 桌面项目不存在 | `not_found` |
| `9` | 未知动作（不在白名单） | `field` |

## 使用纪律

- 写动作（`create_fence` / `update_fence` / `delete_fence` / `move_item` / `add_rule` / `delete_rule` / `apply_rules` / `snapshot_restore` / `import_config`）只在用户明确要求整理桌面时调用；
- 先 `status` / `list_fences` / `list_items` 看真实现状，不臆造 `id` 或 `path`；
- **不改真实文件**：需要重命名、删除、拖出到资源管理器时，提示用户在桌面栅栏里手动操作或到资源管理器处理；
- 导入 / 恢复前建议先 `export_config` 或 `snapshot_save` 备份（接口自身也会自动存快照）；
- 结果如实汇报：`moved` / `added` / `fences` / `rules` / `file`，失败报退出码与 `error`，不静默重试。

## 典型工作流

1. 用户说「帮我把下载的 pdf 都归到文档栏」：`list_fences` 找到「文档」id → 已有文档规则的话直接 `apply_rules`；没有就 `add_rule`（`conditions: [{"type":"ext","exts":["pdf"]}]`）→ `apply_rules` → 读回执；
2. 用户要「最近 7 天的文件单独一栏」：`create_fence`（`kind: "smart"`, `filter: [{"type":"recent","days":7}]`）；
3. 整理前备份布局：`snapshot_save`；改完不满意 `snapshot_list` 找到 id → `snapshot_restore`；或 `export_config` / `import_config` 迁移整份配置。