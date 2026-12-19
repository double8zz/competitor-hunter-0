"""
产品信息调研 Agent：调研目标产品/大模型的基本信息（定位、功能、应用场景），
用 ReAct 框架通过 MCP 工具（search/scrape_page）获取真实数据。
"""
import os
import json
from typing import Dict, Any
from langchain_core.prompts import PromptTemplate
from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from langgraph.prebuilt import create_react_agent
import time

from src.utils.state_definition import AgentState
from src.tools.mcp_client import get_mcp_tools
from src.utils.logging_config import setup_logger, ERROR_ICON, SUCCESS_ICON, WAIT_ICON
from src.utils.execution_logger import get_execution_logger
from src.utils.react_runner import run_react_agent
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv(override=True)

logger = setup_logger(__name__)


async def product_info_agent(state: AgentState) -> AgentState:
    """
    Performs product info research using direct MCP integration with standard ReAct format.

    Args:
        state: The current agent state containing user query

    Returns:
        Updated AgentState with product info research results
    """
    logger.info(
        f"{WAIT_ICON} ProductInfoAgent: Starting product info research using ReAct framework.")

    # 获取执行日志记录器
    execution_logger = get_execution_logger()
    agent_name = "product_info_agent"

    # 【修复】复制一份再修改：三个分析 Agent 并行执行，避免原地修改共享 dict 互相污染
    current_data = dict(state.get("data", {}))
    current_messages = list(state.get("messages", []))
    current_metadata = dict(state.get("metadata", {}))
    user_query = current_data.get("query")

    # 记录agent开始执行
    execution_logger.log_agent_start(agent_name, {
        "user_query": user_query,
        "product_name": current_data.get("product_name"),
        "input_data_keys": list(current_data.keys())
    })

    if not user_query:
        logger.error(
            f"{ERROR_ICON} ProductInfoAgent: User query is missing in state data.")
        current_data["product_info_error"] = "User query is missing."

        # 记录agent执行失败
        execution_logger.log_agent_complete(
            agent_name, current_data, 0, False, "User query is missing")

        return {"data": current_data, "messages": current_messages, "metadata": current_metadata}

    agent_start_time = time.time()

    try:
        # 1. Create ChatOpenAI model using environment variables
        api_key = os.getenv("OPENAI_COMPATIBLE_API_KEY")
        base_url = os.getenv("OPENAI_COMPATIBLE_BASE_URL")
        model_name = os.getenv("OPENAI_COMPATIBLE_MODEL")

        if not all([api_key, base_url, model_name]):
            logger.error(
                f"{ERROR_ICON} ProductInfoAgent: Missing OpenAI environment variables.")
            current_data["product_info_error"] = "Missing OpenAI environment variables."

            # 记录agent执行失败
            execution_logger.log_agent_complete(agent_name, current_data, time.time(
            ) - agent_start_time, False, "Missing OpenAI environment variables")

            return {"data": current_data, "messages": current_messages, "metadata": current_metadata}

        logger.info(
            f"{WAIT_ICON} ProductInfoAgent: Creating ChatOpenAI with model {model_name}")
        llm = ChatOpenAI(
            model=model_name,
            api_key=api_key,
            base_url=base_url,
            temperature=0.3,
            max_tokens=3000
        )

        # 2. 获取MCP工具
        logger.info(f"{WAIT_ICON} ProductInfoAgent: Fetching MCP tools...")
        try:
            mcp_tools = await get_mcp_tools()
            if not mcp_tools:
                logger.error(
                    f"{ERROR_ICON} ProductInfoAgent: No MCP tools available.")
                current_data["product_info_error"] = "No MCP tools available."

                # 记录agent执行失败
                execution_logger.log_agent_complete(agent_name, current_data, time.time(
                ) - agent_start_time, False, "No MCP tools available")

                return {"data": current_data, "messages": current_messages, "metadata": current_metadata}

            logger.info(
                f"{SUCCESS_ICON} ProductInfoAgent: Successfully loaded {len(mcp_tools)} tools.")

            # 打印可用工具列表
            tool_names = [tool.name for tool in mcp_tools]
            # logger.info(f"Available tools: {tool_names}")

            # 3. 创建ReAct agent - 只传入LLM和工具
            logger.info(
                f"{WAIT_ICON} ProductInfoAgent: Creating ReAct agent...")
            agent = create_react_agent(llm, mcp_tools)

            # 4. 准备输入数据
            product_name = current_data.get('product_name', 'Unknown')
            current_time_info = current_data.get('current_time_info', '未知时间')
            current_date = current_data.get('current_date', '未知日期')
            available_tools = ", ".join(tool_names)

            # 构建详细的分析请求（含工具预算约束，防止无休止重试）
            agent_input = f"""请调研目标产品/大模型：{product_name} 的基本信息。

当前时间：{current_time_info}
当前日期：{current_date}

当前可用工具：{available_tools}

请进行以下「产品信息」调研：
1. 用 search 工具搜索该产品的官方介绍和行业背景（若 search 不在可用工具中则跳过）
2. 用 scrape_page 工具抓取官方产品页，提取产品定位
3. 提取核心功能列表和技术特点
4. 梳理目标用户群体和应用场景
5. 了解所属公司/团队和行业地位
6. 汇总成结构化的产品画像

【工具调用约束（必须遵守）】
- 只能使用当前可用工具列表中的工具，不要调用列表外的工具。
- 整个调研过程工具调用总数不超过 8 次。
- 同一 URL 抓取失败或返回无价值内容时，最多换 1 个地址重试，不要反复尝试同一链接。
- 搜索无结果/工具不可用时不要重复调用同一工具；信息足够或达到调用上限时，立即基于已获取的信息输出结论并注明信息缺口。
请使用可用的 MCP 工具获取真实信息，而不是基于假设。"""

            # logger.info(f"Agent input: {agent_input}")  # 提示词较长，注释避免刷屏

            # 5. 调用 ReAct agent（通过统一 runner：recursion_limit=40、
            #    工具调用日志回调、超限降级、轨迹记录）
            logger.info(
                f"{WAIT_ICON} ProductInfoAgent: Calling ReAct agent...")
            input_data = {
                "messages": [HumanMessage(content=agent_input)]
            }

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

            logger.info(
                f"ReAct agent execution completed in {execution_time:.2f} seconds")
            if run_error:
                logger.warning(
                    f"{WAIT_ICON} ProductInfoAgent: ReAct 执行异常/降级: {run_error}")

            # 6. 记录LLM交互（成功与失败都记录，并保存 ReAct 中间轨迹）
            execution_logger.log_llm_interaction(
                agent_name=agent_name,
                interaction_type="react_agent",
                input_messages=[{"role": "user", "content": agent_input}],
                output_content=final_output or (run_error or ""),
                model_config={
                    "model": model_name,
                    "temperature": 0.3,
                    "max_tokens": 3000,
                    "api_base": base_url
                },
                execution_time=execution_time,
                trajectory=run_result["trace"],
            )

            if run_error and not degraded:
                err_msg = f"Error in MCP or agent execution: {run_error}"
                logger.error(f"{ERROR_ICON} ProductInfoAgent: {err_msg}")
                current_data["product_info_error"] = err_msg
                current_data["product_info"] = f"产品信息调研过程中出现错误: {run_error}"
                current_metadata["product_info_agent_error"] = run_error
                execution_logger.log_agent_complete(
                    agent_name, current_data, time.time() - agent_start_time, False, run_error)
                return {
                    "data": current_data,
                    "messages": current_messages,
                    "metadata": current_metadata
                }

            if run_error and degraded:
                logger.warning(
                    f"{WAIT_ICON} ProductInfoAgent: 已基于中间结果降级输出。")
                current_data["product_info_error"] = run_error
                current_metadata["product_info_agent_degraded"] = True

            logger.info(
                f"Final extracted analysis length: {len(final_output)} characters")

            logger.info(
                f"{SUCCESS_ICON} ProductInfoAgent: Successfully completed product info research.")

            # 8. 更新状态
            current_data["product_info"] = final_output
            current_metadata["product_info_agent_executed"] = True
            current_metadata["product_info_agent_timestamp"] = str(time.time())
            current_metadata["product_info_agent_execution_time"] = f"{execution_time:.2f} seconds"

            # 9. 添加消息记录
            new_message = {"role": "assistant", "content": "产品信息调研已完成"}
            updated_messages = current_messages + [new_message]

            # 记录agent执行成功
            total_execution_time = time.time() - agent_start_time
            execution_logger.log_agent_complete(agent_name, {
                "product_info_length": len(final_output),
                "analysis_preview": final_output[:500] if len(final_output) > 500 else final_output,
                "llm_execution_time": execution_time,
                "total_execution_time": total_execution_time
            }, total_execution_time, True)

            return {
                "data": current_data,
                "messages": updated_messages,
                "metadata": current_metadata
            }

        except Exception as e:
            logger.error(
                f"{ERROR_ICON} ProductInfoAgent: Error in MCP or agent execution: {e}", exc_info=True)
            current_data[
                "product_info_error"] = f"Error in MCP or agent execution: {e}"
            current_data["product_info"] = f"产品信息调研过程中出现错误: {str(e)}"
            current_metadata["product_info_agent_error"] = str(e)

            # 记录agent执行失败
            execution_logger.log_agent_complete(
                agent_name, current_data, time.time() - agent_start_time, False, str(e))

            return {
                "data": current_data,
                "messages": current_messages,
                "metadata": current_metadata
            }

    except Exception as e:
        logger.error(
            f"{ERROR_ICON} ProductInfoAgent: Error during execution: {e}", exc_info=True)
        current_data["product_info_error"] = f"Error during execution: {e}"
        current_metadata["product_info_agent_error"] = str(e)

        # 记录agent执行失败
        execution_logger.log_agent_complete(
            agent_name, current_data, time.time() - agent_start_time, False, str(e))

        return {
            "data": current_data,
            "messages": current_messages,
            "metadata": current_metadata
        }


# For local testing
async def test_product_info_agent():
    """Test function for the product info agent"""
    from src.utils.state_definition import AgentState
    from datetime import datetime

    # 准备测试数据
    current_datetime = datetime.now()
    current_date_cn = current_datetime.strftime("%Y年%m月%d日")
    current_date_en = current_datetime.strftime("%Y-%m-%d")
    current_weekday_cn = ["星期一", "星期二", "星期三", "星期四",
                          "星期五", "星期六", "星期日"][current_datetime.weekday()]
    current_time = current_datetime.strftime("%H:%M:%S")
    current_time_info = f"{current_date_cn} ({current_date_en}) {current_weekday_cn} {current_time}"

    test_state = AgentState(
        messages=[],
        data={
            "query": "对比讯飞星火",
            "product_name": "讯飞星火",
            "current_date": current_date_en,
            "current_date_cn": current_date_cn,
            "current_time": current_time,
            "current_weekday_cn": current_weekday_cn,
            "current_time_info": current_time_info,
            "analysis_timestamp": current_datetime.isoformat()
        },
        metadata={}
    )

    # Run the agent
    result = await product_info_agent(test_state)
    print("Product Info Result:")
    print(result.get("data", {}).get("product_info", "No analysis found"))

    return result

if __name__ == "__main__":
    import asyncio
    asyncio.run(test_product_info_agent())
