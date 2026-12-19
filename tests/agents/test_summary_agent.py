import pytest
from unittest.mock import AsyncMock, patch, MagicMock

from src.agents.summary_agent import summary_agent
from src.utils.state_definition import AgentState


@pytest.fixture
def mock_llm_client_summary():
    llm_client = AsyncMock()
    message = MagicMock()
    message.content = "综合报告：讯飞星火产品定位清晰，能力突出，定价合理。建议关注。"
    llm_client.ainvoke.return_value = message
    return llm_client


def _initial_state(**overrides):
    data = {
        "query": "对比讯飞星火",
        "product_name": "讯飞星火",
        "product_info": {"summary": "产品定位清晰", "details": "..."},
        "capability_comparison": {"summary": "能力突出", "details": "..."},
        "pricing_analysis": {"summary": "定价合理", "details": "..."},
    }
    data.update(overrides)
    return AgentState(messages=[], data=data, metadata={})


@pytest.mark.asyncio
async def test_summary_agent_success(mock_llm_client_summary):
    """成功路径：生成最终报告。"""
    initial_state = _initial_state()

    with patch("src.agents.summary_agent.ChatOpenAI", return_value=mock_llm_client_summary):
        result_state = await summary_agent(initial_state)

    assert "final_report" in result_state["data"]
    assert "讯飞星火" in result_state["data"]["final_report"]
    assert "产品定位清晰" in result_state["data"]["final_report"]
    assert "能力突出" in result_state["data"]["final_report"]
    assert "定价合理" in result_state["data"]["final_report"]
    assert "建议关注" in result_state["data"]["final_report"]
    assert "summary_error" not in result_state["data"]


@pytest.mark.asyncio
async def test_summary_agent_missing_analysis(mock_llm_client_summary):
    """部分分析缺失时仍能生成报告。"""
    initial_state = _initial_state(capability_comparison=None)

    message = MagicMock()
    message.content = "综合报告（部分数据缺失）：讯飞星火产品定位清晰，定价合理。"
    mock_llm_client_summary.ainvoke.return_value = message

    with patch("src.agents.summary_agent.ChatOpenAI", return_value=mock_llm_client_summary):
        result_state = await summary_agent(initial_state)

    assert "final_report" in result_state["data"]
    assert "部分数据缺失" in result_state["data"]["final_report"]
    assert "summary_error" not in result_state["data"]


@pytest.mark.asyncio
async def test_summary_agent_environment_variables_missing():
    """缺少环境变量时返回 summary_error，不生成报告。"""
    initial_state = _initial_state()

    with patch("src.agents.summary_agent.os.getenv", return_value=None):
        result_state = await summary_agent(initial_state)

    assert "final_report" not in result_state["data"]
    assert "summary_error" in result_state["data"]
    assert "Missing OpenAI environment variables" in result_state["data"]["summary_error"]


@pytest.mark.asyncio
async def test_summary_agent_llm_failure(mock_llm_client_summary):
    """LLM 调用失败时生成最小错误报告。"""
    initial_state = _initial_state()

    mock_llm_client_summary.ainvoke.side_effect = Exception("LLM summarization failed")

    with patch("src.agents.summary_agent.ChatOpenAI", return_value=mock_llm_client_summary):
        result_state = await summary_agent(initial_state)

    assert "final_report" in result_state["data"]  # 即使失败也会创建一个最小报告
    assert "summary_error" in result_state["data"]
    assert "Error generating final report" in result_state["data"]["summary_error"]
