import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from langchain_core.messages import AIMessage

from src.agents.capability_agent import capability_agent
from src.utils.state_definition import AgentState


@pytest.fixture
def mock_llm():
    """Mock ChatOpenAI 实例（capability_agent 内直接创建）。"""
    return AsyncMock()


def _mock_tools():
    """返回带 .name 属性的工具对象列表。"""
    search = MagicMock()
    search.name = "search"
    scrape = MagicMock()
    scrape.name = "scrape_page"
    return [search, scrape]


def _make_stream_agent(messages=None, error=None):
    """模拟 ReAct agent 的 astream 接口（react_runner 使用 astream 运行）。"""
    agent = AsyncMock()

    async def _astream(input_data, config=None, stream_mode=None):
        if error is not None:
            raise error
        yield {"messages": messages or []}

    agent.astream = _astream
    return agent


def _initial_state(**overrides):
    data = {
        "query": "对比讯飞星火",
        "product_name": "讯飞星火",
    }
    data.update(overrides)
    return AgentState(messages=[], data=data, metadata={})


@pytest.mark.asyncio
async def test_capability_agent_success(mock_llm):
    """成功路径：ReAct agent 返回 AI 消息 → 写入 capability_comparison。"""
    initial_state = _initial_state()

    react_agent = _make_stream_agent(
        messages=[AIMessage(content="讯飞星火的能力对比结果……")]
    )

    with patch("src.agents.capability_agent.ChatOpenAI", return_value=mock_llm), \
            patch("src.agents.capability_agent.get_mcp_tools",
                  new=AsyncMock(return_value=_mock_tools())), \
            patch("src.agents.capability_agent.create_react_agent", return_value=react_agent):
        result = await capability_agent(initial_state)

    assert "capability_comparison" in result["data"]
    assert result["data"]["capability_comparison"] == "讯飞星火的能力对比结果……"
    assert "capability_comparison_error" not in result["data"]


@pytest.mark.asyncio
async def test_capability_agent_missing_query():
    """缺少 query 时返回 capability_comparison_error。"""
    initial_state = _initial_state(query=None)

    result = await capability_agent(initial_state)

    assert "capability_comparison" not in result["data"]
    assert "capability_comparison_error" in result["data"]
    assert "User query is missing" in result["data"]["capability_comparison_error"]


@pytest.mark.asyncio
async def test_capability_agent_environment_variables_missing():
    """缺少环境变量时返回 capability_comparison_error。"""
    initial_state = _initial_state()

    with patch("src.agents.capability_agent.os.getenv", return_value=None):
        result = await capability_agent(initial_state)

    assert "capability_comparison" not in result["data"]
    assert "capability_comparison_error" in result["data"]
    assert "Missing OpenAI environment variables" in result["data"]["capability_comparison_error"]


@pytest.mark.asyncio
async def test_capability_agent_mcp_tools_unavailable(mock_llm):
    """MCP 工具不可用时返回 capability_comparison_error。"""
    initial_state = _initial_state()

    with patch("src.agents.capability_agent.ChatOpenAI", return_value=mock_llm), \
            patch("src.agents.capability_agent.get_mcp_tools", new=AsyncMock(return_value=[])):
        result = await capability_agent(initial_state)

    assert "capability_comparison" not in result["data"]
    assert "capability_comparison_error" in result["data"]
    assert "No MCP tools available" in result["data"]["capability_comparison_error"]


@pytest.mark.asyncio
async def test_capability_agent_execution_error(mock_llm):
    """ReAct agent 执行抛异常 → 捕获并写入 capability_comparison_error。"""
    initial_state = _initial_state()

    react_agent = _make_stream_agent(error=Exception("Agent execution error"))

    with patch("src.agents.capability_agent.ChatOpenAI", return_value=mock_llm), \
            patch("src.agents.capability_agent.get_mcp_tools",
                  new=AsyncMock(return_value=_mock_tools())), \
            patch("src.agents.capability_agent.create_react_agent", return_value=react_agent):
        result = await capability_agent(initial_state)

    assert "capability_comparison_error" in result["data"]
    assert "Agent execution error" in result["data"]["capability_comparison_error"]
