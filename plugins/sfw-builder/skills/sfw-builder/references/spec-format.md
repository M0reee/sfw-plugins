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
  "samples": { ... }
}
```

- `app.key`：小写英文标识。`app.name`：给人看的中文名。`app.module`：英文模块名。
- `roles`：这个系统里有哪几种人。不能用系统自带的 `Guest`、`All`、`Administrator`、`System Manager`、`Desk User`。
- `flow`（或 `flows`）、`home`、`samples` 可以不写。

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

`kind`：`query`、`create`、`flow`（写 `do`，即流程按钮上的字）。`tier` 是 AI 替人办时的档位：`auto` 直接做、`tell` 做完在小秘告诉本人、`ask` 先发确认卡、本人在 SFW 里点确认才做、`self` 只能本人在应用里点（AI 只准备好参数）。人自己办不看档位。每一笔都记在「SFW Action Log」（AI 替我做过的）。AI 账号不能绕过动作直接改应用里的记录。

SFW 的 AI 经 Frappe 自带的 MCP（`/api/v2/mcp` 的 `call_method`）调用 `sfw_components.actions.run`、`list_actions`。

### 表达式新增

- `hours_between(开始, 结束)`：相差几小时（一位小数）。
- `today`（`'2026-12-06'`）、`now`（`'2026-12-06 14:30:00'`）、`me`（当前登录人在 SFW 的人员编号，Frappe 里自己建的账号是 `None`）、`my_user`（当前登录账号）：`derive`、`stages` 里都能用，比如 `{"set": "filed_on", "to": "doc.filed_on or today"}`。`my_user` 在 `access`、`by`、`who` 里也能用。
- 只读单据、`my_user`、`today` 的条件（比如 `doc.workflow_state not in ['已作废']`），对 Frappe 里自己建的账号（不在 SFW）也照常判；用到 `me`、`my_role`、`in_dept` 这些 SFW 身份的条件，对这种账号一律不成立。
- 查询条件支持比较：`count('SC Schedule', resource=doc.resource, planned_start__lt=doc.planned_end, planned_end__gt=doc.planned_start)`（`__lt` `__lte` `__gt` `__gte`）。

## 在 Frappe 里自己拼（不写代码）

1. 在 Frappe 里照常建表。选人、选部门的字段：类型 Link，选项填 `SFW Person` / `SFW Department`。
2. 调 `sfw_components.compose.attach(表名, ["requester", "approval", "workitem", "checks"])` 给表装上组件的字段。
3. 在「SFW Rule Set」里给这张表写规则：`derive`、`stages`、`access`、`approval` + `approve_step`（`{"from": 待批状态, "to": 批准后的状态}`）、`notify`，写法同上。存的时候会检查表达式。
4. 流程用 Frappe 自带的 Workflow 建；审批那一步的条件写 `doc.sfw_approver_user == frappe.session.user`。
5. 提醒也可以用 Frappe 自带的「通知」，渠道选「SFW 小秘」。
