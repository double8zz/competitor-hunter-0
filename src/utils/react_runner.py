"""
ReAct Agent 运行辅助
===================
统一处理三个分析 Agent 的 ReAct 执行，解决以下问题：

1. **递归步数上限**：LangGraph ReAct 默认 recursion_limit=25，每个「模型节点 + 工具节点」
   算一步，实际只够约 12 次工具往返；本模块默认提高到 40。
2. **超限降级**：使用 astream 逐帧截获中间消息，即使触发 GraphRecursionError，
   也能从已收集的 ToolMessage / AI 消息中拼出降级结论，而不是直接丢失全部结果。
3. **工具调用可观测性**：通过 LangChain 回调把每次工具调用写入
   execution_logger.log_tool_usage（tools/<agent>_tools.jsonl）。
4. **轨迹留存**：把 ReAct 中间消息序列化后交给上层写入 llm_interactions，
   失败时也能复盘「调了哪些工具、为什么循环」。
"""
import time
from typing import Any, Dict, List, Optional

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.errors import GraphRecursionError

# LangGraph 默认 25 步对「多轮工具调用 + 多目标对比」偏紧，提高到 40
DEFAULT_RECURSION_LIMIT = 40
MAX_DEGRADED_CHARS = 4000


class ToolUsageLoggingCallback(AsyncCallbackHandler):
    """把每次工具调用记录到执行日志（tools/<agent>_tools.jsonl）。"""

    def __init__(self, execution_logger, agent_name: str):
        self.execution_logger = execution_logger
        self.agent_name = agent_name
        self._starts: Dict[str, tuple] = {}

    async def on_tool_start(self, serialized: Dict[str, Any], input_str: str,
                            *, run_id=None, inputs=None, **kwargs):
        name = (serialized or {}).get("name") or kwargs.get("name") or "unknown"
        tool_input = inputs if inputs is not None else input_str
        self._starts[str(run_id)] = (time.time(), name, tool_input)

    async def on_tool_end(self, output: Any, *, run_id=None, **kwargs):
        start = self._starts.pop(str(run_id), None)
        if not start:
            return
        t0, name, tool_input = start
        self.execution_logger.log_tool_usage(
            self.agent_name, name, tool_input, output,
            time.time() - t0, success=True)

    async def on_tool_error(self, error: BaseException, *, run_id=None, **kwargs):
        start = self._starts.pop(str(run_id), None)
        if not start:
            return
        t0, name, tool_input = start
        self.execution_logger.log_tool_usage(
            self.agent_name, name, tool_input, "",
            time.time() - t0, success=False, error=str(error))


def serialize_messages(messages: List[Any]) -> List[Dict[str, Any]]:
    """把 ReAct 中间消息序列化为可落 JSON 的结构，便于复盘轨迹。"""
    trace: List[Dict[str, Any]] = []
    for msg in messages or []:
        item: Dict[str, Any] = {
            "type": type(msg).__name__,
            "content": getattr(msg, "content", ""),
        }
        tool_calls = getattr(msg, "tool_calls", None)
        if tool_calls:
            item["tool_calls"] = tool_calls
        name = getattr(msg, "name", None)
        if name:
            item["name"] = name
        trace.append(item)
    return trace


def extract_final_output(messages: List[Any]) -> str:
    """从消息列表提取最终答案：优先最后一条「无 tool_calls 且非空」的 AIMessage。"""
    if not messages:
        return ""
    ai_messages = [m for m in messages if isinstance(m, AIMessage)]
    for msg in reversed(ai_messages):
        content = msg.content
        if isinstance(content, str) and content.strip() and not getattr(msg, "tool_calls", None):
            return content.strip()
    for msg in reversed(ai_messages):
        content = msg.content
        if isinstance(content, str) and content.strip():
            return content.strip()
    return ""


def extract_partial_output(messages: List[Any], max_chars: int = MAX_DEGRADED_CHARS) -> str:
    """从已收集的中间消息拼出降级摘要（优先工具返回内容，其次已有 AI 文本）。"""
    parts: List[str] = []
    total = 0
    for msg in reversed(messages or []):
        if isinstance(msg, ToolMessage):
            content = msg.content if isinstance(msg.content, str) else str(msg.content)
            content = content.strip()
            if content:
                snippet = f"- [{getattr(msg, 'name', 'tool')}] {content[:1200]}"
                parts.append(snippet)
                total += len(snippet)
        if total >= max_chars:
            break
    parts.reverse()
    body = "\n".join(parts)[:max_chars]
    if not body:
        body = extract_final_output(messages)
    return body


async def run_react_agent(agent, input_data: Dict[str, Any], *,
                          execution_logger, agent_name: str,
                          recursion_limit: int = DEFAULT_RECURSION_LIMIT) -> Dict[str, Any]:
    """运行 ReAct agent，返回统一结果字典。

    返回字段：
        final_output: 最终答案 / 降级摘要（无可用内容时为空字符串）
        messages: LangChain 消息对象列表
        trace: 序列化后的 ReAct 轨迹
        execution_time: 耗时（秒）
        error: 错误信息（无错误为 None）
        recursion_exceeded: 是否因 recursion_limit 终止
        degraded: 是否用中间结果生成了降级输出
    """
    callback = ToolUsageLoggingCallback(execution_logger, agent_name)
    config = {
        "recursion_limit": recursion_limit,
        "callbacks": [callback],
    }

    start_time = time.time()
    messages: List[Any] = []
    error: Optional[str] = None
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
    except Exception as e:  # noqa: BLE001 - 统一交给上层决定如何降级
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
