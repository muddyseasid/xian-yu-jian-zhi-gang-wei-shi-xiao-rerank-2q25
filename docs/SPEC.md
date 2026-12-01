# 县域兼职岗位时效重排数据与决策约定

业务回执含 `suggest-shifts` 的结果、各阶段来源版本及隔离计数。

## 请求与状态

查询由 `POST /api/suggest-shifts` 或 CLI 的 `suggest-shifts` 命令接收。请求示例位于 `sample_data/request.json`。`at` 是观察时刻，接受带时区 ISO 8601。省略时采用服务器 UTC 当前时间。

每个来源版本为不可变快照。`replace` 全量替换，`delta` 依据 `expected` 指定的上一版本应用记录级修改。`operation=remove` 仅用于增量发布。`effective` 指定生效时间，多次操作同一时点时按提交顺序。撤销将旧版本重新激活，旧的发布活动和回执仍可查询。

`starts`（含）和 `ends`（不含）在版本内部限制单条记录的可见区间。无效区间、错误类型和重复 ID 会隔离。未明确允许部分发布时，存在隔离行会终止整个发布。

请求在同一个 SQLite 读快照内选取所有生效版本。各阶段回执记录直接上游的指纹，指纹由渠道、发布流水、来源内容、上游和当次阶段结果计算。

## 来源与业务规则

| 来源 | 字段（必填，问号为可选） | 使用方式 |
|---|---|---|
| `shift_feasibility` | `county` text, `district` text, `travel_minutes` integer, `allowed` flag | 对照县域交通和求职者可工作区间确定可展示的到岗时刻。 |
| `county_jobs` | `county` text, `district` text, `employer` text, `sector` text, `pay` decimal, `posted` instant, `start` instant, `finish` instant, `openings` integer | 按到岗窗口、发布日期、结束时间及有效余量筛岗位。 |
| `visit_features` | `employer` text, `last_seen` instant, `attended` integer, `accepted` integer, `verified` flag | 以最近可信观察值调节时薪相关度，低资质或时效更差时降权。 |
| `decline_memory` | `person` text, `job` text, `kind` text, `observed` instant, `expires` instant, `repetitions` integer | 在当前观察时点删除仍生效的明确拒绝，并按历史展示疲劳衰减分数。 |
| `employer_balance` | `kind` text, `target` text, `cap` integer, `distinct_bonus` decimal | 分配雇主和行业上限，按边际新类别收益填补首屏空位。 |
| `shift_board` | `county` text, `terminal` text, `max_cards` integer, `accepting` flag | 当县域终端开放时签发短班名单，岗位上下班时间保留原排班。 |
| `cash_settlement` | `job` text, `amount` decimal, `available` instant, `batch` text | 按班次结算金额与到账时点发出可兑现名单；同一班次只取一条确认依据，重试批次不重复累加。 |

## 现金目标与可兑现名单

请求携带 `cash_goal`（用钱净额）时必须同时给出 `need_by`（用钱日）；此时在短班首屏之后追加可兑现名单，未带 `cash_goal` 的请求保持原首屏结果不变。首屏岗位照常排出；首屏中在 `need_by`（含）前到账的结算净额合计为 `cash.on_time_net`，与 `cash_goal` 的差额即 `cash.shortfall`。晚于用钱日到账的岗位不抵补缺口，只作为保留席位。`need_by` 不得早于观察时点 `at`。

终端余位（`max_cards` 减去首屏已排岗位）在缺口为正时留给晚到账岗位：从首屏候选池中排除已排岗位与本人明确拒绝的岗位后，按结算金额、标识排序（记为 `cash.reserved`）。缺口为零时余位留空。晚到账岗位只占余位、不抵补缺口；`cash.late_net` 为已签发名单中晚于用钱日到账的结算净额。`cash.remaining` 为裁决后仍空余的位置。`cash.unfunded` 列出已排出但本期没有结算依据的首屏岗位。

同一班次存在多条本期结算记录时只采用一条确认依据：同一 `batch` 的重复记录视为重试，先归一；仍有多个批次时取到账最早的一条为依据（避免较晚批次把按时到账改判为晚到账）。被舍弃的记录在 `cash.ignored` 中说明原因（`retried_settlement_batch` 或 `secondary_settlement_basis`）。

`result.redeemable` 逐项给出岗位、来源（`first_screen` 或 `late_reserve`）、到账金额、到账时点、结算批次、确认依据记录及是否按时；每项金额必须与 `result.cards` 中同一岗位一致。回执保存当时的结算依据，之后来源变化不改变已签发回执的金额；新请求按新版本重新计算。重新生成失败（校验或对账不通过）不写入新回执，旧回执仍可查询。

## 输出

`status=served` 表示已完成裁决。业务空集仍返回一份回执。`result.items` 为按业务顺序选出的对象，`result.reasons` 逐项说明排除或降级。缺失生效版本时返回 `unavailable`，写入遇到过期的 `expected` 返回 HTTP 409。

样例中混入缺字段、空区间和同 ID 上下游冲突。查询使用干净的有效行，隔离内容可通过来源历史回查。
