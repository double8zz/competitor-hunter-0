import pytest
from unittest.mock import AsyncMock, MagicMock, patch

import src.tools.mcp_client as mcp_client_mod


@pytest.fixture(autouse=True)
def reset_mcp_globals():
    """每个用例前后重置模块级缓存，避免相互污染。"""
    mcp_client_mod._mcp_client_instance = None
    mcp_client_mod._mcp_tools = None
    mcp_client_mod._mcp_lock = None
    yield
    mcp_client_mod._mcp_client_instance = None
    mcp_client_mod._mcp_tools = None
    mcp_client_mod._mcp_lock = None


@pytest.mark.asyncio
async def test_get_mcp_tools_success():
    """成功加载工具并返回。"""
    fake_tools = [MagicMock(name="search"), MagicMock(name="scrape_page")]
    fake_client = MagicMock()
    fake_client.get_tools = AsyncMock(return_value=fake_tools)

    with patch.object(mcp_client_mod, "MultiServerMCPClient", return_value=fake_client), \
            patch.object(mcp_client_mod, "print_tool_details"):
        tools = await mcp_client_mod.get_mcp_tools()

    assert tools is fake_tools


@pytest.mark.asyncio
async def test_get_mcp_tools_empty():
    """未加载到工具时返回空列表。"""
    fake_client = MagicMock()
    fake_client.get_tools = AsyncMock(return_value=[])

    with patch.object(mcp_client_mod, "MultiServerMCPClient", return_value=fake_client):
        tools = await mcp_client_mod.get_mcp_tools()

    assert tools == []


@pytest.mark.asyncio
async def test_get_mcp_tools_error():
    """加载工具抛异常时返回空列表（降级而非崩溃）。"""
    fake_client = MagicMock()
    fake_client.get_tools = AsyncMock(side_effect=Exception("boom"))

    with patch.object(mcp_client_mod, "MultiServerMCPClient", return_value=fake_client):
        tools = await mcp_client_mod.get_mcp_tools()

    assert tools == []


@pytest.mark.asyncio
async def test_get_mcp_tools_cached():
    """第二次调用直接返回缓存，不重复初始化客户端。"""
    fake_tools = [MagicMock(name="search")]
    fake_client = MagicMock()
    fake_client.get_tools = AsyncMock(return_value=fake_tools)

    with patch.object(mcp_client_mod, "MultiServerMCPClient", return_value=fake_client) as mock_cls, \
            patch.object(mcp_client_mod, "print_tool_details"):
        first = await mcp_client_mod.get_mcp_tools()
        second = await mcp_client_mod.get_mcp_tools()

    assert first is second
    mock_cls.assert_called_once()  # 只初始化一次


@pytest.mark.asyncio
async def test_test_tool_call_success():
    """按名称找到工具并调用。"""
    tool = MagicMock()
    tool.name = "search"
    tool.ainvoke = AsyncMock(return_value="搜索结果")

    with patch.object(mcp_client_mod, "get_mcp_tools", new=AsyncMock(return_value=[tool])):
        result = await mcp_client_mod.test_tool_call("search", {"query": "讯飞星火"})

    assert result == "搜索结果"
    tool.ainvoke.assert_awaited_once_with({"query": "讯飞星火"})


@pytest.mark.asyncio
async def test_test_tool_call_not_found():
    """未找到目标工具时返回 None。"""
    tool = MagicMock()
    tool.name = "scrape_page"

    with patch.object(mcp_client_mod, "get_mcp_tools", new=AsyncMock(return_value=[tool])):
        result = await mcp_client_mod.test_tool_call("search", {})

    assert result is None


def test_mcp_config_passes_tavily_key(monkeypatch):
    """MCP 子进程环境应透传 TAVILY_API_KEY。"""
    import src.tools.mcp_config as mcp_config

    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-key")
    env = mcp_config._build_child_env()
    assert env.get("TAVILY_API_KEY") == "tvly-test-key"
