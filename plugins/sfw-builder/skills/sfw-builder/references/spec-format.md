# 规格格式（builder 1）

一份规格是一个 JSON 文件，描述一个可以点的演示系统。写完先跑 `python3 tools/sb.py check <文件>`，它会用人话指出每一处问题；没问题再 `apply`。完整例子见 `specs/fba.json`。

## 顶层

```json
{
  "builder": 1,
  "app":   {"key": "fba", "name": "货件创建", "module": "FBA Shipping"},
  "roles": ["货件运营", "货件审核"],
  "types": [ ... ],
  "flow":  { ... },
  "home":  { ... },
  "sheets": [ ... ],
  "samples": { ... }
}
```

- `app.key`：小写英文标识。`app.name`：给人看的中文名。`app.module`：英文模块名。
- `roles`：这个系统里有哪几种人。不能用系统自带的 `Guest`、`All`、`Administrator`、`System Manager`、`Desk User`。
- `flow`（或 `flows`）、`home`、`sheets`、`samples` 可以不写。
- `derive` 和 `stages` 的表达式里，`doc.xxx` 必须是这个类型的字段（或编号 `name`、`owner`、`workflow_state`、`sfw_requester` 这类系统字段）。写错字段名检查不过：装上去的话这条规则在每条记录上都出错，带 `block` 的审查会让谁都存不进。

## types：有哪些东西

```json
{"name": "Shipment Plan", "label": "货件计划",
 "name_by": "format:GJ-{YYYY}{MM}{DD}-{###}", "title": "store_alias",
 "fields": [ ... ], "derive": [ ... ], "stages": [ ... ]}
```

- `name`：英文，大写字母开头。`label`：中文名，界面上显示它。
- `child: true`：这是别的类型里的一张子表（明细行）。子表不能有 `derive`、`stages`，也不能再套子表。
- `name_by`：编号怎么来。写一个字段的 key 就用那个字段的值；写 `format:...` 就按格式生成；不写就用随机编号。

### fields

每个字段：`{"key": "qty", "label": "数量", "type": "int"}`。

| type | 是什么 | 还要写 |
| --- | --- | --- |
| `text` / `long_text` | 一行字 / 多行字 | |
| `int` / `number` / `money` | 整数 / 小数 / 金额 | |
| `date` / `datetime` | 日期 / 日期时间 | |
| `check` | 勾选 | |
| `choice` | 下拉单选 | `options`: ["西部", "中部"] |
| `link` | 指向另一个类型的一条记录 | `to`: 类型名 |
| `rows` | 一张子表 | `to`: 一个 `child: true` 的类型名 |
| `file` / `image` | 附件 / 图片（要真上传，只填一个地址存不进） | |
| `section` / `column` | 版面：分节 / 分栏 | 只要 `label`（可不写），不要 `key` |

可选开关：`required`（必填）、`unique`（不许重复）、`readonly`（只读：界面上不能填，经接口也写不进；新建时塞的值会被清回 `default`，改已有的直接拒；值由 `derive` 算）、`list`（在列表和子表里显示这一列）、`default`（勾选字段写 `0` 或 `1`；日期不能写“今天”）。

### link 字段按条件筛：filter

```json
{"key": "supplier", "label": "供应商", "type": "link", "to": "Supplier", "filter": {"category": "doc.category", "status": "认可"}}
```

下拉里只列出满足条件的记录。值写 `doc.字段` 就取这张单当前的值（在子表里，`doc` 指这一行），写别的就是固定值。保存时服务器也会查一遍，不符合的存不进去，所以不用再另写一条审查规则。

`key` 用小写英文加下划线。不能用这些：`sid`、`name`、`owner`、`parent`、`idx`、`doctype`、`docstatus`、`workflow_state`、`check_results`、`get`、`set`、`save`、`update`、`delete`、`submit`、`cancel`、`validate`、`meta` 等（`check` 会指出来），也不能用 `<审查key>_ok`。

类型名不能和站点上已有的类型重名（比如 `User`、`Customer`），推的时候会被拒绝。两个类型互相 `link` 还不支持。

给已有类型新加一个 `required` 字段时，站点上原来的记录这一栏是空的，下次有人保存它就会被要求补上；样例里记得把这一栏写上。

## derive：保存时自动算

按顺序执行。三种写法：

```json
{"set": "total", "to": "total(doc.lines, 'qty')", "when": "not doc.total"}
{"each": "lines", "set": "sku", "to": "one('Listing', 'sku', store=doc.store, code=row.code) or ''"}
{"fill": "boxes", "from": "lines", "when": "not doc.boxes", "if": "row.sku",
 "repeat": "split(row.qty, row.boxes, row.per_box)",
 "row": {"box_no": "i", "sku": "row.sku", "qty": "part"}}
```

- `set`：算一个字段。
- `each` + `set`：给子表每一行算一列。
- `fill` + `from`：照着一张子表生成另一张子表。每次都是先清空再生成，所以不会越存越多。`if` 筛行；`repeat` 让一行变多行；`row` 里 `i` 是从 1 起的流水号，`part` 是 `repeat` 给出的那一项。一次最多生成 1000 行。
- `when`：条件不成立就跳过这一步。不写 `when`，每次保存都重算，人手改的会被盖掉。想保留人改过的结果，就写 `"when": "not doc.xxx"`（只在还空着的时候生成）。
- 哪一步算出错，单据照样能存，但所有审查都算不过，「审查结果」里会写明是第几步、什么错。

## stages：审查

```json
{"key": "check1", "label": "第一次", "when": "doc.lines", "rules": [
  {"name": "数量 = 箱数 × 每箱", "each": "lines", "ok": "row.qty == row.boxes * row.per_box", "show": "row.product"},
  {"name": "总箱数对得上", "ok": "doc.total_boxes == total(doc.lines, 'boxes')", "detail": "'填的 %d' % doc.total_boxes"}
]}
```

- 每个审查有一组规则。全部成立，这个审查才算过，结果记在 `<key>_ok` 上（所以 key 写 `form` 就好，不要写成 `form_ok`）。
- `when` 不成立时这个审查不算过，也不出结果（比如还没装箱，就谈不上审装箱）。
- 带 `each` 的规则逐行查，`show` 写不过的那行显示什么；不带 `each` 的查整张单，`detail` 写说明。
- 规则自己算出错（比如除以零），算**不过**。
- 每次保存都重算，点流程按钮时也会先重算一遍再判断能不能过，所以 `total_of` 这类查别的记录的结果总是最新的。改不了、伪造不了。结果列在单据底部「审查结果」里。
- `"block": true`：这个审查没过就不让保存，连草稿也存不进，报错里列出没过的每一条。不写 `block` 的审查照旧只记结果，由流程步骤的 `needs` 决定能不能往下走。带 `block` 的审查通常要写 `when` 把作废这类状态排除掉，否则一张有问题的单连作废都存不了。`derive` 有一步算出错时，带 `block` 的审查同样拦下。

## limits：共用的东西按天不超排

机台、产线、会议室这类东西数量有限，几张单同时占用时，任何一天加起来都不能超过实有的数量。写在主类型上：

```json
"limits": [{"name": "机台不超排", "rows": "machines", "key": "machine_type", "amount": "machine_count",
            "start": "start_date", "end": "end_date", "cap": "OS Machine Type.machine_count",
            "free": ["已作废"], "unit": "台"}]
```

- `rows`：哪张子表记着占用。`key`：子表里指向「有多少」那个类型的 `link` 列。`amount`：占几个（`int` 或 `number`）。`start`、`end`：从哪天占到哪天（`date`，两头都算）。
- `cap`：实有数量记在哪，写成 `类型.字段`。没登记数量的不能排，登记为 0 的也不能排。规格不提供默认值，数量只能来自登记的记录。
- `free`：处在这些流程状态的单不占用（比如已作废）。其余状态都占用，草稿也占。
- `unit`：报错里用的单位。
- 每次保存都查。超了就拒绝保存，并说清是哪一种、哪几天、别的单占了多少、这张单要多少、一共只有多少。只判这张单自己占到的那些天。
- 按天算，不是把重叠的单全加起来：两张前后接着的单不会被算成同时占用。
- 占了却读不出日期、种类或数量的行算有问题，直接拒绝，不当作不占用。
- 两个人同时保存也不会一起超：有占用变化的保存一张一张地过，后一张看得到前一张刚存进去的。偶尔两张单互相挡着（一个人改旧单，另一个人同时排新单），让路的一方会收到「另一张单正在保存，这次没存上，请再保存一次」，再存一次就行。
- 同一个 `cap` 只能有一条 `limits` 管。两条各查各的，合起来就能超，`check` 会拦。
- 占用没变的保存不查（改个备注、作废都能存）。所以实有数量后来调低了，已经排进去的单不会自动失效，要人去处理。
- 删掉一张单，或者把它走到 `free` 里的状态，它占的就放出来了。

子表的行不能绕过主单单独保存（任何接口都一样），要改就改主单。`int` 字段只收整数：填 6.9 会被拒绝，不会按 6.9 算完再按 6 存。这两条对所有类型都生效，不只是写了 `limits` 的。

## 表达式里能用什么

写法像 Python 表达式，但只是其中一小部分：比较、加减乘除、`and`/`or`/`not`、`x if 条件 else y`、下标、列表和字典、推导式、`'%d 件' % n`。没有乘方、`lambda`、切片，也不能调任意方法。字段只能读一层（`doc.store`、`row.qty`）；文字可以用 `.strip() .lower() .upper() .startswith() .endswith() .replace() .split() .join()`。

只能用下面这些名字：

- `doc`：这张单。`doc.字段`、`doc.子表`（一个列表）。日期字段是 `'2026-11-24'` 这样的文字。
- `row`：当前这一行（只在 `each`、`fill` 里有）。
- `num(x)`：转成数，空的算 0。
- `total(rows, '列')`：一列相加。
- `sums(rows, '分组列', '数量列')`：按分组列分别相加，得到 `{组: 合计}`。两张表各算一次再比 `==`，就是"各商品数量一致"。
- `col(rows, '列')`：取一列的值。
- `where(rows, '列', 值)`：筛出这一列等于某值的行。
- `tuples(rows, '列1', '列2', …)`：每行取几列，排好序。两张表各算一次再比 `==`，就是"逐项一样"。
- `split(数量, 份数, 每份)`：分成几份，最后一份取余数。
- `one('类型名', '要哪一列', 条件…)`：去另一个类型里查。**正好一条**才给值，零条或多条都给 `None`（不猜）。
- `count('类型名', 条件…)`：数有几条。
- `total_of('类型名', '数量列', 条件…)`：把符合条件的记录的一列加起来。比如这个部门这个月已经批过的金额：
  `total_of('Request', 'total', dept=doc.dept, month=doc.month, workflow_state=['已批', '可下单'], name__not=doc.name)`

这三个查询的写法：
- 类型名要直接写出来，而且只能是这份规格里的类型。
- 条件写成 `列=值`。值是列表表示“任一”：`workflow_state=['已批', '可下单']`。列名后加 `__not` 表示“不等于”：`name__not=doc.name`（把这张单自己排除掉，算“别的单”时一定要写）。
- 三个查询都可以按 `name`（编号）和 `workflow_state`（流程状态）查。
- 以及 `len min max sum sorted abs round int float str bool all any range list set dict tuple`。

## flow：流程

```json
{"type": "Shipment Plan",
 "states": ["草稿", "一审通过", "已提交"],
 "steps": [
  {"from": "草稿", "do": "第一次审查", "to": "一审通过", "by": "货件审核", "needs": ["check1"]},
  {"from": "一审通过", "do": "提交", "to": "已提交", "by": "货件运营", "when": "doc.shipment_id"}
 ]}
```

- `states` 第一个是起点。
- `ends`：哪几个状态是终点（结局），比如 `["可下单", "已驳回"]`。不写就只有最后一个是终点。终点不能再有往外走的步骤；单据到了终点就锁住，谁都改不了（管理员也不行）。
- `locked`：锁住但还能往下走的状态，比如 `["已提交"]`。在这里字段谁都不能改（管理员也不行），只能点从它出发的按钮（作废、红冲）；那些按钮 `ask` 要填的字段例外。终点和锁住的单都不能删（管理员也不行），要撤回就走流程。
- 几种单据各有自己的流程（采购单、收货单都要锁）：顶层写 `flows`（一个列表，每项一个类型的流程，写法同 `flow`），不写 `flow`。一个类型只能有一个流程。
- 每一步：从哪个状态、按钮上写什么（`do`）、到哪个状态、谁能点（`by`）。
- `needs`：哪些审查过了才能点。
- `when`：按钮出现的条件，只能用 `doc.字段` 和比较、`and`/`or`/`not`，不能用上面那些函数。勾选字段是 0 或 1，直接写 `doc.urgent` 或 `not doc.urgent`。可以比较任何字段，包括自动计算出来的（如 `doc.total > 5000`）。同一个状态可以有几个按钮，用不同的 `when` 分流；**同一个按钮也可以按条件去不同的地方**：写几步 `from`、`do` 相同、`to` 不同的步骤，每一步都写 `when`（比如「提交」：金额 ≥ 1000 去待审批，< 1000 直接已提交）。这几步的 `ask` 要一样，审批步骤不能分流。不同状态的按钮可以同名（比如每一级都叫“驳回”）。
- `ask`：点这个按钮时弹框要人填的字段，比如 `"ask": ["reject_reason"]`。不填不能点过去。这些字段不要再写进 `when`，不然按钮不会出现。

## home：首页

```json
{"title": "货件创建",
 "numbers": [{"label": "待审查", "type": "Shipment Plan", "filters": {"workflow_state": "草稿"}}],
 "shortcuts": ["Shipment Plan", "Listing"]}
```

`numbers` 是数字卡，默认数有几条；写 `"sum": "amount"` 就把这一列加起来（数字或金额字段）。`filters` 的值写 `"@me"` 是当前登录人（只能用在 `owner` 建单人、`sfw_approver_user` 待谁审批上，比如「待我审批」`{"sfw_approver_user": "@me"}`），写 `"@today"` 是今天（只能用在日期字段上）。`shortcuts` 是入口。

## sheets：打印用的表

把一条记录排成厂里原来那种纸质表的样子：能在网页上看、能打印、能下载 Excel，三处是同一张表。

```json
{"key": "plan", "type": "OS Schedule", "name": "订单排期表", "cols": 10,
 "widths": [15, 15, 15, 15, 15, 15, 15, 15, 15, 15],
 "fills": {"业务": "FCF305", "采购": "99CC00"},
 "lists": {"sizes": ["12寸", "13寸", "14寸"]},
 "rows": [
  [{"t": "订单排期表", "w": 7, "style": "title"}, "排单日期：", {"v": "doc.creation", "w": 2}],
  ["客户：", {"v": "doc.customer", "fill": "业务"}, "..."],
  {"each": "where(doc.materials, 'kind', '缝辅')", "min": 3,
   "cells": [{"v": "row.item", "w": 4, "fill": "业务"}, {"v": "row.order_date", "w": 3, "fill": "业务"},
             {"v": "row.arrival_date", "w": 3, "fill": "采购"}]},
  ["机型：", {"for": "sizes", "v": "x"}, "..."],
  ["1款数", {"for": "sizes", "v": "total(where(doc.machines, 'machine_type', x), 'qty') or ''"}, "..."]
 ]}
```

- `name` 是表的名字，会显示在表单的按钮上：最多 40 个字，不能有 `< > &`、引号、反斜杠、换行。
- 表是一个 `cols` 列宽的格子（最多 30 列），`rows` 一行一行写。每一行各格的 `w` 加起来必须正好等于 `cols`，否则检查不过。`widths` 是每列的宽度（Excel 的列宽单位），可以不写。
- 一格的写法：直接写一段字；`{"t": "字"}`；`{"v": "表达式"}`。都可以带 `w`（横着占几列，默认 1）、`fill`（底色，写 `fills` 里的一个名字）、`style`（`title` 表名，`head` 表头）。
- `fills` 给底色起名字，值是 6 位十六进制颜色。名字会出现在页面下方的图例里，所以用「业务」「采购」这种说明谁填的名字。
- `"for"`：把这一格沿一个列表横着重复，列表写 `lists` 里的名字或直接写一组值，表达式里 `x` 是当前这一个。每重复一次占 `w` 列。
- `{"each": 表达式, "cells": [...]}`：表达式得到几行就排几行，`row` 是当前这一行。`"min": n` 表示不足 n 行时补空行，底色照留，方便打印出来手写。
- `{"side": [{"rows": [...]}, {"rows": [...], "stretch": true}]}`：几块并排，各块的列数加起来等于 `cols`。高度按最高的一块算，矮的补空行；写了 `stretch` 的那块不补，把最后一行拉到底（备注栏这种）。`side` 里不能再套 `side`。
- 表达式里 `doc` 是这条记录。能用「表达式里能用什么」里不查库的那些函数（`where`、`total`、`col`、`num`、`days_between`、`add_days` 等），另有 `md(日期)` 得到 `11/5`、`ymd(日期)` 得到 `2025年11月5日`。不能用 `one`、`count`、`total_of`：表只排这条记录自己的内容。写了不存在的字段（`doc.xxx`、`row.xxx`）检查时就指出来。检查看不出、到了某条记录才出的错（空字段去加、除以 0、`each` 得到的不是几行）不会让整张表出不来：那一格（或那一处的一行）写「算不出」，别的照常。
- 格子里的值怎么显示：空和 `None` 留空；日期显示成 `2025年11月5日`；整数样的小数显示成整数；几个值用顿号连起来；是非显示成「是」「否」。Excel 里数还是数，能拿去算；字一律按字存，写成公式样子的字不会被算。
- 谁能看：能读这条记录的人才能看它的表，按 `access` 判。
- 表单上会多一个以 `name` 命名的按钮，点开就是这张表的网页，页面上有「打印」和「下载 Excel」。直接地址是 `/api/method/sfw_components.sheet.view?app=<app.key>&sheet=<key>&name=<记录编号>`，Excel 把 `view` 换成 `xlsx`。
- 同一个应用里 `key` 不能重复。一张表最多排 200 行。

## samples：样例数据

```json
{"Store": [{"store_id": "25", "full_name": "…", "aliases": [{"alias": "XMHF-US"}]}]}
```

按类型名给记录，子表直接写在记录里。样例都从流程的起点开始，不能直接放在某个中间状态。已经走到终点的样例，重复 `apply` 时不再覆盖。新规格里去掉的样例，`apply` 会从站点上删掉（人自己建的记录不碰）。重复 `apply` 不会重复插入：按 `name_by` 的字段认同一条；`name_by` 不是字段的，必须在类型上写 `"sample_key": ["store", "sku"]` 指明用哪几列认。

## SFW 组件（builder 1 第二版，11-25 起）

搭出来的应用原生用 SFW：账号是 SFW 的，权限按 SFW 组织继承，审批人按 SFW 组织算，提醒发到小秘。完整例子见 `specs/scheduling.json`（设计稿的生产排单）。

### use：用哪些组件

```json
"use": ["sfw.org", "sfw.approval", "sfw.secretary", "sfw.workitem", "sfw.ontology"]
```

身份（SFW 账号登录）和规则引擎总是开着，不用写。

### 新的字段类型

| type | 是什么 | 需要 |
| --- | --- | --- |
| `person` | 选 SFW 里的人（下拉就是 SFW 组织） | sfw.org |
| `dept` | 选 SFW 里的部门 | sfw.org |
| `work_item` / `goal` | SFW 工单号 / 目标号 | sfw.workitem |

每个不是子表的类型都会自动加「提出人」`sfw_requester`（谁建的，按 SFW 人员记，AI 替人建的记本人）。

### access：权限直接继承 SFW

```json
"access": {
  "read": "in_dept(me, '生产部') or my_role == 'owner'",
  "create": "in_dept(me, '生产部')",
  "write": "doc.sfw_requester == me or is_superior(me, doc.sfw_requester)"
}
```

不写就是 SFW 里所有人都能。能用的名字（都是 SFW 里的事实）：`me`（我在 SFW 的人员编号）、`my_role`（owner / manager / staff）、`my_dept`、`is_ai`、`in_dept(人, '部门名')`（含下级部门）、`is_superior(我, 他)`（我在他的上级链上）、`manager_of(人)`、`dept_of(人)`、`leader_of(部门)`、`role_of(人)`。`write` / `delete` 还能用 `doc`。在 SFW 里调岗、换上级，应用里马上跟着变。

flow 每一步的 `by` 也可以写成这样的条件（比如 `"by": "doc.sfw_requester == me"`），不再需要 `roles`。

### approval：审批人按 SFW 组织算

```json
"approval": {"subject": "requester", "chain": [
  {"by": "manager"},
  {"by": "position:厂长", "when": "num(doc.hours) > 8"}]}
```

flow 里标一步 `"approve": true`（比如 待审批 → 已批准）。进入审批状态时按 chain 算出审批人：`manager`（直属上级，再写一次就是再上一级）、`dept_leader`、`owner`、`position:岗位名`、`person:人员编号`、`field:字段`（单上记的那个人，person 字段）、`field:关联字段.字段`（单上关联的那条记录里记的人，比如 `field:store.manager` 是这家门店的店长）。本人不能批自己（自动往上一级），同一人不批两次，找不到就交老板。只有当前这一级的审批人本人能点，AI 账号永远不能批。多级时一级一级来，最后一级批完才进下一个状态。审批人会在小秘里收到提醒。

### notify：发到小秘

```json
"notify": [{"type": "SC Schedule", "on": "state:已批准", "to": "requester", "title": "排程已批准",
            "text": "'排程 %s 已批准' % doc.name"}]
```

`on`：`new`、`state:状态名`、`approval`、`when:条件`（条件从不成立变成成立时发一次）。`to`：`requester`、`approver`、`manager`、`dept_leader` 或一个 person 字段。SFW 每人每小时最多收 30 条，所以不急的提醒最多等一分钟、合并成一条发；审批提醒、找人帮忙立即发。

### actions：人和 AI 办事的唯一入口

```json
{"key": "create_schedule", "label": "新建排程", "kind": "create", "type": "SC Schedule", "tier": "tell",
 "who": "in_dept(me, '生产部')", "params": ["work_order", "resource", "planned_start", "planned_end"]}
```

`kind`：`query`、`create`、`update`、`flow`（写 `do`，即流程按钮上的字）。`query` 可以写 `"order": "weave_start asc"`（`字段 asc|desc`，字段要是这个类型的字段或 `modified`、`creation`），不写就按最后修改时间倒序。`tier` 是 AI 替人办时的档位：`auto` 直接做、`tell` 做完在小秘告诉本人、`ask` 先发确认卡、本人在 SFW 里点确认才做、`self` 只能本人在应用里点（AI 只准备好参数）。人自己办不看档位。每一笔都记在「SFW Action Log」（AI 替我做过的）。AI 账号不能绕过动作直接改应用里的记录。

`update` 改一条已有的记录：调用时传 `name` 和要改的字段，只能改 `params` 里写明的那些，流程状态、编号这类系统字段改不了。子表按新的每一行整张替换，行里只留能填的列，夹带的行号、自动算的列一律去掉。`ask` 档的确认卡上逐项写明「标签 旧值 → 新值」，子表写成新的每一行；传的值和现在一样就回「没有变化」，不发卡。卡片写不下全部改动就拒绝，不截断。本人确认前这条记录又被改过，这张卡作废，要重新发起。

`ask` 档发卡之前，服务器先照着办一遍再全部收回（不留记录、不发通知、不走审批）。这一遍存不进（规则不过、超出上限、没有权限、已经有同名的记录），就直接回「这样存不进，没有发确认卡：原因」，本人不会收到一张点了也办不成的卡。存得进，回的结果里带 `changes`（改了什么）和 `results`（跟着变的：自动算的字段和子表里自动算的列，写成「旧值 → 新值」），卡上也写「跟着变的」，写不下时卡上只留改动本身。本人点了之后，小秘里会多一条「已办好：动作名 单号」或「没办成：原因」。

SFW 的 AI 经 Frappe 自带的 MCP（`/api/v2/mcp` 的 `call_method`）调用 `sfw_components.actions.run`、`list_actions`。

### 表达式新增

- `hours_between(开始, 结束)`：相差几小时（一位小数）。
- `days_between(开始, 结束)`：相差几天（整数，读不出来算 0）。`add_days(日期, 天数)`：往后推几天，得到 `'2025-11-30'` 这样的文字，读不出来得 `None`。
- `today`（`'2026-12-06'`）、`now`（`'2026-12-06 14:30:00'`）、`me`（当前登录人在 SFW 的人员编号，Frappe 里自己建的账号是 `None`）、`my_user`（当前登录账号）：`derive`、`stages` 里都能用，比如 `{"set": "filed_on", "to": "doc.filed_on or today"}`。`my_user` 在 `access`、`by`、`who` 里也能用。
- 只读单据、`my_user`、`today` 的条件（比如 `doc.workflow_state not in ['已作废']`），对 Frappe 里自己建的账号（不在 SFW）也照常判；用到 `me`、`my_role`、`in_dept` 这些 SFW 身份的条件，对这种账号一律不成立。
- 查询条件支持比较：`count('SC Schedule', resource=doc.resource, planned_start__lt=doc.planned_end, planned_end__gt=doc.planned_start)`（`__lt` `__lte` `__gt` `__gte`）。

## 在 Frappe 里自己拼（不写代码）

1. 在 Frappe 里照常建表。选人、选部门的字段：类型 Link，选项填 `SFW Person` / `SFW Department`。
2. 调 `sfw_components.compose.attach(表名, ["requester", "approval", "workitem", "checks"])` 给表装上组件的字段。
3. 在「SFW Rule Set」里给这张表写规则：`derive`、`stages`、`access`、`approval` + `approve_step`（`{"from": 待批状态, "to": 批准后的状态}`）、`notify`，写法同上。存的时候会检查表达式。
4. 流程用 Frappe 自带的 Workflow 建；审批那一步的条件写 `doc.sfw_approver_user == frappe.session.user`。
5. 提醒也可以用 Frappe 自带的「通知」，渠道选「SFW 小秘」。
