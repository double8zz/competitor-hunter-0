import pytest
from unittest.mock import MagicMock

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.errors import GraphRecursionError

from src.utils.react_runner import (
    ToolUsageLoggingCallback,
    run_react_agent,
)


class _FakeExecutionLogger:
    def __init__(self):
        self.tool_calls = []

    def log_tool_usage(self, *args, **kwargs):
        self.tool_calls.append((args, kwargs))


@pytest.mark.asyncio
async def test_run_react_agent_degrades_on_recursion_limit():
    """触发 GraphRecursionError 时应从已截获的 ToolMessage 生成降级输出。"""

    async def _astream(input_data, config=None, stream_mode=None):
        yield {"messages": [
            ToolMessage(content="DeepSeek 定价页数据", tool_call_id="1", name="scrape_page")
        ]}
        raise GraphRecursionError("Recursion limit of 40 reached")

    agent = MagicMock()
    agent.astream = _astream
    fake_logger = _FakeExecutionLogger()

    result = await run_react_agent(
        agent, {"messages": []},
        execution_logger=fake_logger,
        agent_name="test_agent",
    )

    assert result["recursion_exceeded"] is True
    assert result["degraded"] is True
    assert "降级结果" in result["final_output"]
    assert "DeepSeek 定价页数据" in result["final_output"]


@pytest.mark.asyncio
async def test_run_react_agent_success_extracts_last_ai_message():
    async def _astream(input_data, config=None, stream_mode=None):
        yield {"messages": [
            AIMessage(content="思考过程", tool_calls=[{"name": "search", "args": {}, "id": "t1"}]),
            AIMessage(content="最终分析结论"),
        ]}

    agent = MagicMock()
    agent.astream = _astream
    result = await run_react_agent(
        agent, {"messages": []},
        execution_logger=_FakeExecutionLogger(),
        agent_name="test_agent",
    )

    assert result["error"] is None
    assert result["degraded"] is False
    assert result["final_output"] == "最终分析结论"


@pytest.mark.asyncio
async def test_tool_usage_callback_logs_start_and_end():
    fake_logger = _FakeExecutionLogger()
    cb = ToolUsageLoggingCallback(fake_logger, "agent_x")

    await cb.on_tool_start({"name": "search"}, "q", run_id="r1", inputs={"query": "DeepSeek"})
    await cb.on_tool_end("搜索结果", run_id="r1")

    assert len(fake_logger.tool_calls) == 1
    args, kwargs = fake_logger.tool_calls[0]
    assert args[0] == "agent_x"
    assert args[1] == "search"
    assert kwargs.get("success") is True
