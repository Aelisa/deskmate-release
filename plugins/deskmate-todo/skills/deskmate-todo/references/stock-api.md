# DeskMate 本地行情 API（`--stock-api`）参考

> `SKILL.md` 用到行情动作时再读这里。程序要求 ≥ 1.1.93。**接口只读**。
> 完整项目文档在仓库 `docs/股票接口.md`；本文件是随技能包分发的精简契约。

## 调用方式

```bash
"<exe>" --stock-api "<请求.json>" [--report "<结果.json>"]
```

- 请求文件：UTF-8 JSON，顶层 `format` 固定 `"deskmate-stock-api-v1"`，最大 64 KB。
- 结果默认写 `%APPDATA%\DeskMate\last-stock.json`，`--report` 可改路径（父目录自动创建）；失败也写 `ok: false`。
- 不监听端口、不起服务、不开窗口；响应公共字段：`ok`、`format`、`action`、`generated_at`。
- 只读：不写 `config.json`、不改自选/预警、不交易、不通知界面。

## 动作总表

| action | 作用 | 关键字段 |
|---|---|---|
| `status` | 自选列表、图表模式、预警阈值、交易时段、指数清单（纯本地，不联网） | 无 |
| `quotes` | 实时报价（现价 / 涨跌 / 开高低昨收 / 量额 / 五档买卖盘 / 时间） | `codes`：字符串数组，缺省取本机自选，一次 1–30 只 |
| `indexes` | 上证 / 深成 / 创业板三大指数 | 无 |
| `kline` | 前复权 K 线 + MA5 / MA10 / MA20 | `code` 必填；`period`=`day`/`week`/`month`（默认 `day`）；`limit` 1–320（默认 60） |
| `minute` | 当日分时（时间 / 价 / 均价 / 累计量） | `code` 必填 |
| `alerts` | 本机价格预警阈值列表（纯本地） | 无 |

**明确禁止**（入口直接拒绝，退出码 `10` / `error_code: "forbidden_action"`）：
`trade` / `order` / `buy` / `sell` / `place_order` / `cancel_order`；
`watchlist_add` / `watchlist_remove` / `set_watchlist`；
`set_alert` / `clear_alert` / `delete_alert` / `set_price_alert`。

除 `action` / `format` 外，**未知字段直接拒绝**（退出码 `7`）。

## 代码格式

- `code` 支持 `600519` / `sh600519` / `sz000001` / `bj830799`，自动补交易所前缀并小写；
  非法代码 / 非 6 位数字 / 超出自选上限（30 只）一律拒绝。
- 指数代码：`sh000001`（上证）、`sz399001`（深成）、`sz399006`（创业板）。

## 响应要点

### status

返回 `market_phase`（交易中 / 午间休市 / 未开盘 / 已收盘 / 周末休市）、`trading`、`refresh_interval_ms`、
`watch_count`、`max_watch`、`watchlist[]`、`chart_mode`（`minute`/`day`/`week`/`month`）、
`alerts[]`（`{code, high?, low?}`）、`indexes[]`（`{code, label}`）、`read_only: true`。

### quotes

```json
{"format": "deskmate-stock-api-v1", "action": "quotes", "codes": ["600519", "000001"]}
```

返回 `count`、`quotes[]`、`missing[]`（请求了但本轮未取到的代码）。
`quotes[]` 每项字段：`code`、`name`、`price`、`prev_close`、`open`、`high`、`low`、`volume`（股）、
`amount`（元）、`change`、`pct`、`time`、`bids`（买一~买五 `[[价, 量(手)], ...]`）、`asks`（卖一~卖五）。
部分代码取不到仍 `ok: true` 并列入 `missing`；**全部取不到**返回退出码 `4` / `fetch_failed`。

### indexes

返回 `count`、`indexes[]`（同 quotes 的报价结构，按上证 / 深成 / 创业板固定顺序）。全部失败退出码 `4`。

### kline

```json
{"format": "deskmate-stock-api-v1", "action": "kline", "code": "600519",
 "period": "day", "limit": 60}
```

返回 `code`、`period`、`label`（日K / 周K / 月K）、`count`、`rows[]`。
`rows[]` 按时间升序，字段：`date`（`YYYY-MM-DD`）、`open`、`close`、`high`、`low`、`volume`（股）、
`ma5` / `ma10` / `ma20`（历史不足为 `null`）。`limit` 截取最近 N 根，均线按完整历史计算后再截取。
无数据或接口失败返回退出码 `4` / `fetch_failed`。

### minute

```json
{"format": "deskmate-stock-api-v1", "action": "minute", "code": "600519"}
```

返回 `code`、`date`（`YYYYMMDD`）、`pre_close`、`count`、`points[]`。
`points[]` 字段：`time`（`HH:MM`，09:30 起，午休归到 11:30/13:00）、`price`、`avg`（均价 = 累计成交额 ÷ 累计成交股数）、`cum_volume`（累计成交量，单位：手）。无数据返回退出码 `4`。

### alerts

返回 `count`、`alerts[]`（`{code, high?, low?}`，来自本机 `stock.alerts` 配置）。纯本地，不联网。

## 退出码与错误

| 退出码 | 含义 | `error_code` |
|---|---|---|
| `0` | 成功 | — |
| `2` | 读不到请求文件 | `file` |
| `3` | 非法 UTF-8 JSON / 非对象 / `format` 不匹配 / 超过 64 KB | `parse` |
| `4` | 行情拉取失败或执行失败 | `fetch_failed` / `execute` |
| `5` | 结果文件写失败 | `report` |
| `7` | 缺 action / 参数非法 / 未知字段 / 类型不对 / 非法代码 / 越界 | `bad_request` |
| `9` | 未知动作 | `field` |
| `10` | 禁止的写 / 交易类动作 | `forbidden_action` |

失败结果带 `allowed_actions`（`status` / `quotes` / `indexes` / `kline` / `minute` / `alerts`）。

## 使用纪律

- 行情来自新浪（主）/ 腾讯（备）免费接口，存在延迟，**仅供信息参考，不构成投资建议**；不要据此给出买卖指令。
- 接口失败如实告知用户（`fetch_failed`），**不编造价格、K 线或分时数据**。
- 一次最多查 30 只；超出请让用户分批或在界面自选里精简。
- 仅在用户明确询问行情 / 自选表现时调用；结果只落本地，不回传外部服务。

## 典型工作流

1. `status` → 看自选列表、当前图表模式、已设预警阈值、是否交易时段；
2. `indexes` / `quotes` → 看大盘与自选实时表现（可传 `codes` 临时指定代码）；
3. `kline`（`day`/`week`/`month`，带 MA5/10/20）或 `minute`（带均价）→ 进一步分析走势；
4. `alerts` → 核对本机价格预警阈值。