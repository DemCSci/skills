# Flow Spec Schema 说明

把这个 schema 作为代码分析与 draw.io XML 生成之间的稳定中间层。

## 顶层对象

- `name`：可选，整份图的名称。
- `pages`：可选，页面对象数组。多页图时使用。
- 如果没有 `pages`，则顶层对象本身就表示单页图。

## 页面对象

- `id`：可选，页面 ID。不写时由生成器自动推导。
- `name`：draw.io 中显示的页面名。
- `direction`：`"TB"` 或 `"LR"`。除非横向更适合阅读，否则优先使用 `"TB"`。
- `spacing`：可选，用于覆盖默认布局参数。
  - `margin_x`
  - `margin_y`
  - `level`：层与层之间的间距。
  - `node`：同层节点之间的间距。
- `nodes`：必填，节点数组。
- `edges`：可选，连线数组。

## 节点对象

- `id`：稳定的机器可读标识。必填。
- `label`：节点上显示的人类可读文本。
- `type`：取值之一：
  - `start`
  - `end`
  - `terminator`
  - `process`
  - `decision`
  - `loop`
  - `subprocess`
  - `io`
  - `exception`
  - `note`
- `width`、`height`：可选，显式指定尺寸。
- `level`：可选，显式指定所在层级。
- `order`：可选，显式指定同层中的顺序。
- `x`、`y`：可选，显式指定坐标。只有在调整间距和层级仍不够时才建议使用。

## 连线对象

- `from`：起点节点 ID。必填。
- `to`：终点节点 ID。必填。
- `label`：可选，连线标签，例如 `是`、`否`、`重试`。
- `kind`：可选，语义提示。
  - `normal`
  - `yes`
  - `no`
  - `error`
  - `back`
- `style`：可选，连线风格提示。
  - `orthogonal`
  - `elbow`
  - `straight`
- `waypoints`：可选，手动路由点数组，格式为 `[x, y]`。

## 单页示例

```json
{
  "name": "创建订单",
  "direction": "TB",
  "spacing": {
    "level": 140,
    "node": 80
  },
  "nodes": [
    {"id": "start", "label": "开始", "type": "start"},
    {"id": "validate_input", "label": "校验输入", "type": "process"},
    {"id": "check_stock", "label": "库存是否充足？", "type": "decision"},
    {"id": "reserve_stock", "label": "预占库存", "type": "subprocess"},
    {"id": "return_error", "label": "返回缺货异常", "type": "exception"},
    {"id": "save_order", "label": "保存订单", "type": "process"},
    {"id": "end", "label": "结束", "type": "end"}
  ],
  "edges": [
    {"from": "start", "to": "validate_input"},
    {"from": "validate_input", "to": "check_stock"},
    {"from": "check_stock", "to": "reserve_stock", "label": "是", "kind": "yes"},
    {"from": "check_stock", "to": "return_error", "label": "否", "kind": "no"},
    {"from": "reserve_stock", "to": "save_order"},
    {"from": "save_order", "to": "end"},
    {"from": "return_error", "to": "end", "kind": "error"}
  ]
}
```

## 多页示例

```json
{
  "name": "订单流程",
  "pages": [
    {
      "name": "概览",
      "direction": "TB",
      "nodes": [
        {"id": "start", "label": "开始", "type": "start"},
        {"id": "validate", "label": "校验请求", "type": "process"},
        {"id": "process_payment", "label": "处理支付", "type": "subprocess"},
        {"id": "ship", "label": "安排发货", "type": "subprocess"},
        {"id": "end", "label": "结束", "type": "end"}
      ],
      "edges": [
        {"from": "start", "to": "validate"},
        {"from": "validate", "to": "process_payment"},
        {"from": "process_payment", "to": "ship"},
        {"from": "ship", "to": "end"}
      ]
    },
    {
      "name": "支付处理",
      "direction": "LR",
      "nodes": [
        {"id": "begin", "label": "开始", "type": "start"},
        {"id": "charge", "label": "调用支付网关", "type": "process"},
        {"id": "retry", "label": "是否需要重试？", "type": "decision"},
        {"id": "stop", "label": "结束", "type": "end"}
      ],
      "edges": [
        {"from": "begin", "to": "charge"},
        {"from": "charge", "to": "retry"},
        {"from": "retry", "to": "charge", "label": "重试", "kind": "back"},
        {"from": "retry", "to": "stop", "label": "完成"}
      ]
    }
  ]
}
```
