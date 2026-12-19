# 主项目 · product_info_agent.py 详解

> 文件路径：`src/agents/product_info_agent.py`
> 定位：**产品信息调研 Agent**（三个并行分析 Agent 之一）。用 ReAct 框架 + MCP 工具调研目标产品的定位、功能、应用场景，结果写入状态 `data["product_info"]`。
> 核心概念：ReAct Agent（`create_react_agent`）、工具调用预算、`run_react_agent` 统一运行、状态读写、降级兜底。

> ⚠️ 三个分析 Agent（product_info / capability / pricing）**结构完全同构**，只有「prompt 内容」和「输出字段」不同。读透本文件，另外两个只需看差异即可。

---

## 一、这个文件是谁

它是「搜索 → 抓取 → 结构化提取」链路的执行者：接到 `product_name` 后，交给一个 **ReAct agent**——让 LLM 自己决定调用 `search` 还是 `scrape_page`、传什么参数、怎么组合多次调用，最后把调研结果写成一段文字，回填到状态里。

```
state (product_name)
    ↓
复制 state.data/messages/metadata（避免并行分支共享可变对象）
    ↓
ChatOpenAI + MCP 工具 → create_react_agent
    ↓
run_react_agent：astream 迭代，recursion_limit=40，工具回调记日志
    ↓
正常 → 提取最后一条无 tool_calls 的 AIMessage.content
超限 → 用已收集的 ToolMessage 生成降级摘要
    ↓
data["product_info"] = 调研结果（或错误 / 降级结果）
```

---

## 二、逐块讲解

### 第 1 块：导入与初始化（第 1–25 行）

```python
from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from langgraph.prebuilt import create_react_agent
from src.utils.state_definition import AgentState
from src.tools.mcp_client import get_mcp_tools
from src.utils.execution_logger import get_execution_logger
from src.utils.react_runner import run_react_agent
from dotenv import load_dotenv

load_dotenv(override=True)
logger = setup_logger(__name__)
```

关键导入：

- `ChatOpenAI`：OpenAI 兼容协议封装（DeepSeek 也走它）。
- `create_react_agent`：LangGraph 预构建的 ReAct Agent 工厂，一行代码把「LLM + 工具」组合成能自主调用工具的执行器。
- `get_mcp_tools`：从 `mcp_client.py` 拿工具列表。
- `run_react_agent`：统一运行 ReAct agent（`recursion_limit`、降级、工具调用日志、轨迹），见 [主项目_react_runner.md](主项目_react_runner.md)。
- `load_dotenv(override=True)`：加载 `.env` 环境变量（每个 Agent 模块都独立 load，保证单独测试时也能读到 key）。

### 第 2 块：复制状态 + 校验 query（第 45–75 行）

```python
# 【修复】复制一份再修改：三个分析 Agent 并行执行，避免原地修改共享 dict 互相污染
current_data = dict(state.get("data", {}))
current_messages = list(state.get("messages", []))
current_metadata = dict(state.get("metadata", {}))
user_query = current_data.get("query")

if not user_query:
    current_data["product_info_error"] = "User query is missing."
    return {"data": current_data, "messages": current_messages, "metadata": current_metadata}
```

- 从状态取三样东西（`data` 业务数据、`messages` 消息、`metadata` 元数据），**先复制再修改**——三个并行分支若直接原地改同一个 dict，会互相污染（日志里曾出现 capability 的输出混入 product_info 的字段）。
- **空值校验**：没有 `query` 就写 `product_info_error` 并提前返回——「快速失败」，不往下浪费调用。

### 第 3 块：校验环境变量 + 创建 LLM（第 80–105 行）

```python
api_key = os.getenv("OPENAI_COMPATIBLE_API_KEY")
base_url = os.getenv("OPENAI_COMPATIBLE_BASE_URL")
model_name = os.getenv("OPENAI_COMPATIBLE_MODEL")

if not all([api_key, base_url, model_name]):
    current_data["product_info_error"] = "Missing OpenAI environment variables."
    return {...}

llm = ChatOpenAI(
    model=model_name, api_key=api_key, base_url=base_url,
    temperature=0.3, max_tokens=3000
)
```

- 三个环境变量缺一不可，缺了就报错返回。
- `temperature=0.3`：较低温度，让调研结果更稳定、少发散（分析类任务适合低温）。
- `max_tokens=3000`：限制单次输出长度。

### 第 4 块：获取 MCP 工具（第 106–118 行）

```python
mcp_tools = await get_mcp_tools()
if not mcp_tools:
    current_data["product_info_error"] = "No MCP tools available."
    return {...}
```

调 `get_mcp_tools()` 拿工具，空列表则报错返回。这是「工具不可用」的兜底。

> 注意：`mcp_client.get_mcp_tools()` 在未配置 `TAVILY_API_KEY` 时会自动过滤掉 `search` 工具，所以下面 prompt 中会动态告知「当前可用工具」。

### 第 5 块：创建 ReAct Agent + 构建输入（第 120–165 行）⭐ 核心

```python
agent = create_react_agent(llm, mcp_tools)

product_name = current_data.get('product_name', 'Unknown')
current_time_info = current_data.get('current_time_info', '未知时间')
current_date = current_data.get('current_date', '未知日期')
available_tools = ", ".join(tool_names)

agent_input = f"""请调研目标产品/大模型：{product_name} 的基本信息。

当前时间：{current_time_info}
当前日期：{current_date}

当前可用工具：{available_tools}

请进行以下「产品信息」调研：
1. 用 search 工具搜索该产品的官方介绍和行业背景（若 search 不在可用工具中则跳过）
2. 用 scrape_page 工具抓取官方产品页，提取产品定位
...
【工具调用约束（必须遵守）】
- 只能使用当前可用工具列表中的工具，不要调用列表外的工具。
- 整个调研过程工具调用总数不超过 8 次。
- 同一 URL 抓取失败或返回无价值内容时，最多换 1 个地址重试，不要反复尝试同一链接。
- 搜索无结果/工具不可用时不要重复调用同一工具；信息足够或达到调用上限时，立即基于已获取的信息输出结论并注明信息缺口。
请使用可用的 MCP 工具获取真实信息，而不是基于假设。"""
```

- **`create_react_agent(llm, mcp_tools)`**：把 LLM 和工具绑定成 ReAct 执行器。模型按「思考 → 调工具 → 观察结果 → 再思考 → ... → 给出最终答案」的循环自主运行。
- **`agent_input` 是 Prompt 工程**：
  - 动态注入「当前可用工具」，避免模型调用已被移除的 `search`；
  - 增加**工具调用预算约束**（总数 ≤8 次、失败最多换 1 个地址、不可用不重试）——这是修复 `GRAPH_RECURSION_LIMIT` 循环报错的关键之一。

### 第 6 块：通过 runner 调用 + 记录轨迹（第 160–200 行）

```python
input_data = {"messages": [HumanMessage(content=agent_input)]}

run_result = await run_react_agent(
    agent,
    input_data,
    execution_logger=execution_logger,
    agent_name=agent_name,
)
execution_time = run_result["execution_time"]
final_output = run_result["final_output"]
run_error = run_result["error"]
degraded = run_result["degraded"]

execution_logger.log_llm_interaction(
    agent_name=agent_name,
    interaction_type="react_agent",
    input_messages=[{"role": "user", "content": agent_input}],
    output_content=final_output or (run_error or ""),
    model_config={...},
    execution_time=execution_time,
    trajectory=run_result["trace"],
)
```

- 不再直接 `agent.ainvoke(...)`，而是交给 `run_react_agent`：
  - 内部用 `agent.astream(..., config={"recursion_limit": 40, "callbacks": [...]}, stream_mode="values")`；
  - 成功时提取最后一条 AI 消息；触发 `GraphRecursionError` 时用已收集的 `ToolMessage` 生成降级摘要；
  - 回调把每次工具调用写入 `execution_logger.log_tool_usage`；
  - 返回的 `trace` 通过 `trajectory` 参数写入 `llm_interactions`（成功/失败都记录，失败也可复盘）。
- **ReAct agent 的输入是 messages 格式**：把任务包成 `HumanMessage`。

### 第 7 块：错误 / 降级分支（第 195–220 行）

```python
if run_error and not degraded:
    err_msg = f"Error in MCP or agent execution: {run_error}"
    current_data["product_info_error"] = err_msg
    current_data["product_info"] = f"产品信息调研过程中出现错误: {run_error}"
    current_metadata["product_info_agent_error"] = run_error
    execution_logger.log_agent_complete(agent_name, current_data, ..., False, run_error)
    return {...}

if run_error and degraded:
    current_data["product_info_error"] = run_error
    current_metadata["product_info_agent_degraded"] = True
```

- 没有可用内容的失败：写 `product_info_error` / `product_info` 并标记 agent 执行失败；
- **超限但拿到了工具中间结果（degraded）**：仍然把降级摘要写入 `product_info`，同时在 `product_info_error` 中保留降级原因并标记 `product_info_agent_degraded=True`——summary 会在报告里注明该模块的部分数据缺口。

### 第 8 块：写回状态（第 225–270 行）

```python
current_data["product_info"] = final_output
current_metadata["product_info_agent_executed"] = True
current_metadata["product_info_agent_timestamp"] = str(time.time())
current_metadata["product_info_agent_execution_time"] = f"{execution_time:.2f} seconds"

new_message = {"role": "assistant", "content": "产品信息调研已完成"}
updated_messages = current_messages + [new_message]

return {"data": current_data, "messages": updated_messages, "metadata": current_metadata}
```

- 结果写入 `data["product_info"]`（这是本 Agent 的输出字段，对应金融版的 `fundamental_analysis`）。
- 执行标记写入 `metadata`（`product_info_agent_executed` 等）。
- 返回**部分状态**，LangGraph 用 reducer 合并（见 [主项目_state_definition.md](主项目_state_definition.md)）。

### 第 9 块：两层异常兜底（第 240–280 行）

```python
    try:
        ...  # 第 4~8 块都在这个内层 try 里
    except Exception as e:                                  # 内层：MCP/ReAct 执行失败
        current_data["product_info_error"] = f"Error in MCP or agent execution: {e}"
        current_data["product_info"] = f"产品信息调研过程中出现错误: {str(e)}"
        return {...}
except Exception as e:                                       # 外层：其余异常
    current_data["product_info_error"] = f"Error during execution: {e}"
    return {...}
```

**两层 try**：内层专门兜「MCP 工具加载 / ReAct 执行」的失败；外层兜其它意外。任何失败都不抛给 LangGraph，而是把错误写进状态、返回一个「带错误信息」的合法状态——多 Agent 系统的**降级**思路：单个 Agent 失败不拖垮整个工作流。

---

## 三、完整数据流

```
state ──复制──> query / product_name / time
    │ 校验 query、环境变量、工具（无 TAVILY 时 search 已被 mcp_client 过滤）
    ▼
ChatOpenAI + mcp_tools → create_react_agent
    ▼
run_react_agent(recursion_limit=40, 工具回调, astream 截获中间消息)
    ▼
成功: 最后一条无 tool_calls 的 AIMessage.content
超限/异常有中间结果: 【降级结果】+ ToolMessage 摘要
    ▼
data["product_info"] = 结果 / 降级结果  (失败另有 product_info_error)
    ▼
return {"data", "messages", "metadata"} → LangGraph 合并进共享状态
```

---

## 四、一句话总结

> `product_info_agent` 是「ReAct Agent 模式」的样板：读状态并复制 → 校验（query/环境变量/工具）→ `create_react_agent(llm, tools)` + 带预算约束的 prompt → 交给 `run_react_agent` 执行（40 步上限、工具日志、轨迹、超限降级）→ 写回 `data["product_info"]`，并用两层 try 保证失败也返回合法状态。
