# 主项目 · state_definition.py 详解

> 文件路径：`src/utils/state_definition.py`
> 定位：**状态定义层**。定义 `AgentState`（LangGraph 在节点间传递的共享状态），是理解「多 Agent 之间怎么传数据」的地基。
> 核心概念：TypedDict、Annotated + reducer、`operator.add`、字典合并。

---

## 一、这个文件是谁

多 Agent 系统的核心问题之一：**多个节点并发跑，各自产生结果，怎么安全地合到一个状态里？**

`state_definition.py` 只做一件事——定义 `AgentState` 这个「共享状态」的结构，以及每个字段的**合并规则（reducer）**。全文件只有约 20 行，但它是整个 LangGraph 工作流的数据契约。

```
product_info_agent ──┐
capability_agent  ──┼──> 各自返回 {"data": ..., "metadata": ...}
pricing_agent      ──┘        │
                            ▼
              LangGraph 按 reducer 合并进共享 AgentState
```

---

## 二、逐块讲解

### 第 1 块：导入与 `merge_dicts`（第 1–8 行）

```python
from typing import TypedDict, Sequence, Dict, Any, Annotated
from langchain_core.messages import BaseMessage
import operator


def merge_dicts(d1: Dict[str, Any], d2: Dict[str, Any]) -> Dict[str, Any]:
    """Merge two dictionaries, d2 values overwrite d1."""
    return {**d1, **d2}
```

- `TypedDict`：给 dict 做「静态结构标注」，告诉类型检查器 `AgentState` 里该有哪些键、值是什么类型。
- `Annotated`：Python 的「带元数据的类型标注」。LangGraph 用它把 reducer 函数挂在字段类型上——这是本文件最关键的一个机制。
- `BaseMessage`：LangChain 的消息基类（`HumanMessage`/`AIMessage` 等都继承它）。
- `operator.add`：Python 内置的加法函数，对 list 来说就是「拼接」。
- `merge_dicts(d1, d2)`：字典合并，`{**d1, **d2}` 解包后 **d2 的同名键覆盖 d1**。这是后面 `data`、`metadata` 字段的 reducer。

### 第 2 块：`AgentState`（第 11–16 行）

```python
class AgentState(TypedDict):
    messages: Annotated[Sequence[BaseMessage], operator.add]
    data: Annotated[Dict[str, Any], merge_dicts]
    metadata: Annotated[Dict[str, Any], merge_dicts]
```

三个字段，两个关键设计点：

| 字段 | 类型 | reducer | 合并方式 | 用途 |
|------|------|---------|---------|------|
| `messages` | 消息序列 | `operator.add` | **累加** | 对话历史、LangChain 约定 |
| `data` | 字典 | `merge_dicts` | 覆盖合并 | 业务数据（query、product_name、三个分析结果、final_report…） |
| `metadata` | 字典 | `merge_dicts` | 覆盖合并 | 运行信息（每个 Agent 是否执行、耗时、时间戳） |

**为什么 `messages` 用累加、`data`/`metadata` 用合并？**

- `messages` 是**追加语义**：每轮对话、每个 Agent 都往历史里「续」消息，不能互相覆盖，所以用 `operator.add` 把 list 拼起来。
- `data`/`metadata` 是**键值语义**：同一个键（比如 `product_info`）只该有一个最终值，多个 Agent 各自写不同的键，用字典合并正好「不同键并集、同键后写覆盖」。

> 这正是「reducer」的精髓：LangGraph 不关心每个节点返回什么，只关心**用哪个函数把返回值合并进共享状态**。节点返回 `{"data": {...}}` 时，LangGraph 自动调 `merge_dicts` 把新旧 data 合并，而不是整体替换。

---

## 三、reducer 是如何生效的（原理）

`Annotated[Dict[str, Any], merge_dicts]` 里的第二个参数 `merge_dicts`，会被 LangGraph 读取，用作该字段的 **reducer**：

```
节点 A 返回 {"data": {"product_info": "..."}}
节点 B 返回 {"data": {"pricing_analysis": "..."}}
          ↓ LangGraph 对 data 字段应用 merge_dicts
最终共享状态 data = {"product_info": "...", "pricing_analysis": "..."}
```

如果没有 reducer（普通 TypedDict），后写的节点会**整体覆盖**前一个节点的 `data`，导致前面的结果丢失。这就是为什么并行 Agent 必须给 `data` 配 reducer。

---

## 四、实际使用方式

在 `main.py` 里构造初始状态：

```python
initial_state = AgentState(
    messages=[],           # Langchain 约定
    data={
        "query": "对比讯飞星火",
        "product_name": "讯飞星火",
        "current_time_info": "...",
    },
    metadata={}
)
final_state = await app.ainvoke(initial_state)   # LangGraph 按 reducer 合并各节点返回
```

各 Agent 内部读写状态：

```python
# 先复制再修改：三个并行分支若原地改同一个 dict 会互相污染
current_data = dict(state.get("data", {}))
current_data["product_info"] = final_output    # 改
return {"data": current_data, ...}             # 返回部分状态，LangGraph 负责合并
```

> **并行分支的注意事项**：三个分析 Agent 共享同一份初始 `state`，在 LangGraph 中并行执行。如果直接 `current_data = state.get("data", {})` 后原地写入，实际上会修改同一个 dict 引用，导致并行分支之间数据串扰（此前日志里 capability 的输出混入 product_info 字段就是这个原因）。所以现在的 Agent 都会先 `dict(...)` / `list(...)` 复制一份再改。

---

## 五、一句话总结

> `AgentState` 用 `Annotated` 给三个字段挂了 reducer：`messages` 用 `operator.add` 累加、`data`/`metadata` 用 `merge_dicts` 覆盖合并，从而让多个并行 Agent 各自返回「部分结果」时，能安全地合成一份完整共享状态——这是 LangGraph 状态传递的核心机制。
