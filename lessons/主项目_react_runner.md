# 主项目 · react_runner.py 详解

> 文件路径：`src/utils/react_runner.py`
> 定位：**三个分析 Agent 共用的 ReAct 运行辅助**。统一处理 `recursion_limit`、工具调用日志回调、超限降级和中间轨迹序列化。
> 核心概念：`agent.astream`、`GraphRecursionError`、`recursion_limit`、LangChain 回调（`AsyncCallbackHandler`）、降级输出。

---

## 一、这个文件是谁

三个分析 Agent（product_info / capability / pricing）都在做同一种事：

```
create_react_agent(llm, mcp_tools)
    ↓
agent 自主循环：思考 → 调用工具 → 观察 → ... → 最终答案
```

此前它们各自写了一遍 `agent.ainvoke(input_data)` 和结果提取逻辑，存在几个问题，本文件就是为解决这些问题抽出的公共层：

| 问题 | react_runner 的解决方式 |
|------|------------------------|
| LangGraph ReAct 默认 `recursion_limit=25`，多轮工具调用容易超限 | 默认提高到 `DEFAULT_RECURSION_LIMIT = 40` |
| 超限抛 `GraphRecursionError` 后此前已有结果全部丢失 | 用 `agent.astream(..., stream_mode="values")` 逐帧截获中间消息，失败时用已收集的 `ToolMessage` 拼出降级摘要 |
| 工具调用没有被记录（`tools_used_count=0`） | `ToolUsageLoggingCallback` 把每次工具调用写入 `execution_logger.log_tool_usage` |
| 失败时 `llm_interactions` 没有交互记录，无法复盘 | 返回序列化后的 `trace`，Agent 在成功/失败时都调用 `log_llm_interaction(..., trajectory=...)` |

---

## 二、逐块讲解

### 第 1 块：常量与工具调用回调（第 1–58 行）

```python
DEFAULT_RECURSION_LIMIT = 40
MAX_DEGRADED_CHARS = 4000


class ToolUsageLoggingCallback(AsyncCallbackHandler):
    """把每次工具调用记录到执行日志（tools/<agent>_tools.jsonl）。"""

    async def on_tool_start(self, serialized, input_str, *, run_id=None, inputs=None, **kwargs):
        name = (serialized or {}).get("name") or kwargs.get("name") or "unknown"
        tool_input = inputs if inputs is not None else input_str
        self._starts[str(run_id)] = (time.time(), name, tool_input)

    async def on_tool_end(self, output, *, run_id=None, **kwargs):
        ...
        self.execution_logger.log_tool_usage(
            self.agent_name, name, tool_input, output,
            time.time() - t0, success=True)

    async def on_tool_error(self, error, *, run_id=None, **kwargs):
        ...
        self.execution_logger.log_tool_usage(
            self.agent_name, name, tool_input, "",
            time.time() - t0, success=False, error=str(error))
```

- `AsyncCallbackHandler` 是 LangChain 的异步回调基类，`run_react_agent` 会把它塞进 `config["callbacks"]`。
- `on_tool_start` 记录开始时间、工具名和输入；`on_tool_end` / `on_tool_error` 用 `run_id` 对应回同一次调用，计算耗时并写日志。
- 日志落到 `logs/runs/<execution_id>/tools/<agent>_tools.jsonl`，由 `execution_logger.log_tool_usage` 负责。

### 第 2 块：消息序列化与结果提取（第 60–112 行）

```python
def serialize_messages(messages):
    """把 ReAct 中间消息序列化为可落 JSON 的结构，便于复盘轨迹。"""
    trace = []
    for msg in messages or []:
        item = {"type": type(msg).__name__, "content": getattr(msg, "content", "")}
        if getattr(msg, "tool_calls", None):
            item["tool_calls"] = msg.tool_calls
        if getattr(msg, "name", None):
            item["name"] = msg.name
        trace.append(item)
    return trace
```

关键提取函数：

- `extract_final_output(messages)`：优先返回最后一条「**没有 `tool_calls` 且内容非空**」的 `AIMessage.content`——真正完成推理的最终答案；找不到再退回到最后一条非空 AIMessage。
- `extract_partial_output(messages)`：从后往前收集 `ToolMessage` 内容（每个工具结果截断 1200 字符，总计不超过 `MAX_DEGRADED_CHARS`），拼成降级摘要；如果没有工具结果则退回已有 AI 文本。

> 为什么区分「无 `tool_calls` 的 AIMessage」：ReAct 循环中间会多次出现带 `tool_calls` 的 AIMessage（模型说「我要调用某工具」），它们不是最终答案。

### 第 3 块：`run_react_agent` 主入口（第 115–177 行）⭐ 核心

```python
async def run_react_agent(agent, input_data, *, execution_logger, agent_name,
                          recursion_limit=DEFAULT_RECURSION_LIMIT):
    callback = ToolUsageLoggingCallback(execution_logger, agent_name)
    config = {
        "recursion_limit": recursion_limit,
        "callbacks": [callback],
    }

    start_time = time.time()
    messages = []
    error = None
    recursion_exceeded = False

    try:
        async for state in agent.astream(input_data, config=config, stream_mode="values"):
            if isinstance(state, dict) and isinstance(state.get("messages"), list):
                messages = state["messages"]
    except GraphRecursionError as e:
        recursion_exceeded = True
        error = (
            f"ReAct agent 达到推理/工具调用步数上限（recursion_limit={recursion_limit}）仍未收敛，"
            f"已降级为基于截获的中间结果生成结论。原始错误: {e}"
        )
    except Exception as e:
        error = str(e)

    execution_time = time.time() - start_time

    final_output = ""
    degraded = False
    if error is None:
        final_output = extract_final_output(messages) or "No analysis generated."
    else:
        partial = extract_partial_output(messages)
        if partial:
            degraded = True
            final_output = (
                f"【降级结果】{error}\n\n"
                f"以下为失败前已收集到的部分信息（未完成完整分析，请注明信息缺口）：\n{partial}"
            )

    return {
        "final_output": final_output,
        "messages": messages,
        "trace": serialize_messages(messages),
        "execution_time": execution_time,
        "error": error,
        "recursion_exceeded": recursion_exceeded,
        "degraded": degraded,
    }
```

要点：

1. **`stream_mode="values"`**：每执行一步都拿到一份完整状态（含 `messages`），取代 `ainvoke` 的一次性返回；这样即便中途异常，也能保留上一次 yield 的消息列表。
2. **`config["recursion_limit"]`**：把 ReAct 图的最大 superstep 从 LangGraph 默认 25 提高到 40。
3. **统一返回字典**：调用方（三个 Agent）只需要读取 `final_output / trace / execution_time / error / degraded`，不需要重复写提取逻辑。
4. **降级语义**：
   - 正常：`error=None`，`final_output` 为最终答案；
   - 超限/异常且拿到工具中间结果：`degraded=True`，`final_output` 带「【降级结果】」标记 + 工具结果摘要；
   - 异常且没有任何可用内容：`error` 非空、`degraded=False`，由 Agent 写入错误状态字段。

---

## 三、和 Agent 的配合关系

```
analyze_agent()
    ├─ create_react_agent(llm, mcp_tools)
    ├─ run_react_agent(agent, input_data, ...)
    │      ├─ config = recursion_limit + callbacks
    │      ├─ astream 收集 messages
    │      ├─ GraphRecursionError → 生成降级摘要
    │      └─ 回调写 tools/<agent>_tools.jsonl
    ├─ execution_logger.log_llm_interaction(..., trajectory=run_result["trace"])
    └─ 写回 product_info / capability_comparison / pricing_analysis
```

> 面试可讲：**ReAct Agent 的鲁棒性不能只靠模型自觉**——要给它设步数预算、失败时保留中间结果降级输出、并把工具调用轨迹落盘，这样评测和复盘才有依据。

---

## 四、一句话总结

> `react_runner.py` 是三个 ReAct Agent 的统一执行层：用 `astream` + `recursion_limit=40` 控制推理预算，用回调记录工具调用，用「截获中间消息 + GraphRecursionError 降级」保证超限时不丢失已有信息，并把 ReAct 轨迹交给执行日志留存。
