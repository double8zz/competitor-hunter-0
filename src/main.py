from src.utils.logging_config import setup_logger, SUCCESS_ICON, ERROR_ICON, WAIT_ICON
from src.utils.state_definition import AgentState
from src.utils.execution_logger import initialize_execution_logger, finalize_execution_logger, get_execution_logger
from src.agents.summary_agent import summary_agent
from src.agents.pricing_agent import pricing_agent
from src.agents.capability_agent import capability_agent
from src.agents.product_info_agent import product_info_agent
from langgraph.graph import StateGraph, END
from dotenv import load_dotenv
import argparse
import asyncio
import os
import sys
import re
import time
from datetime import datetime


logger = setup_logger(__name__)
# 添加项目根目录到Python路径
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PROJECT_ROOT)


# Agent imports

# AgentState import

# Load environment variables
load_dotenv(override=True)

# Debug: 打印关键环境变量以验证配置（控制台输出过多，已注释，详情见日志文件）
# logger.info(f"Environment Variables Loaded:")
# logger.info(
#     f"  OPENAI_COMPATIBLE_MODEL: {os.getenv('OPENAI_COMPATIBLE_MODEL', 'Not Set')}")
# logger.info(
#     f"  OPENAI_COMPATIBLE_BASE_URL: {os.getenv('OPENAI_COMPATIBLE_BASE_URL', 'Not Set')}")
# logger.info(
#     f"  OPENAI_COMPATIBLE_API_KEY: {'*' * 20 if os.getenv('OPENAI_COMPATIBLE_API_KEY') else 'Not Set'}")

# Setup logger（顶部已初始化，避免重复创建）


def extract_product_name(user_query: str) -> str:
    """从自然语言查询中提取目标产品/模型名，去掉“帮我/对比一下”等请求词与语气词。"""
    text = (user_query or "").strip()
    if not text:
        return ""

    # 1. 去掉开头的礼貌/请求词
    text = re.sub(
        r"^(?:请|帮我|帮忙|麻烦你|麻烦|给我|我想|我想要|想|能不能|可以|能否|能)+",
        "", text).strip()

    # 2. 去掉动作关键词，取其后部分作为候选（长关键词优先）
    for keyword in ("对比一下", "比较一下", "分析一下", "调研一下", "了解一下",
                    "评估一下", "研究一下", "调查一下", "对比", "比较", "分析",
                    "调研", "了解", "看看", "评估", "研究", "调查"):
        idx = text.find(keyword)
        if idx != -1:
            rest = text[idx + len(keyword):].strip()
            if rest:
                text = rest
                break

    # 3. 去掉开头的语气词/量词（如“一下”“关于”“的”等）
    text = re.sub(
        r"^(?:一下|一下子|下|关于|有关|对于|针对|把|将|对|的)+", "", text).strip()

    # 4. 去掉结尾的“的定价/的能力/的情况”等询问后缀
    text = re.sub(
        r"[的]?(?:定价(?:情况)?|价格(?:情况)?|能力(?:和价格|对比)?|情况|功能|介绍|信息|怎么样|如何|吧|吗|呢|呀|啊)+$",
        "", text).strip(" ，,。.?？!！")

    return text or user_query.strip()


async def main():
    # 初始化执行日志系统
    # 【修复】使用项目根目录下的绝对路径，避免从 src/ 启动时把 logs 建到 src/logs/
    # 执行轨迹放到 logs/runs/，与模块运行日志（logs/app/）分开
    execution_logger = initialize_execution_logger(
        os.path.join(_PROJECT_ROOT, "logs", "runs"))
    logger.info(
        f"{SUCCESS_ICON} 执行日志系统已初始化，日志目录: {execution_logger.execution_dir}")
    main_start_time = time.time()

    try:
        # 1. Define the LangGraph workflow (Step 15)
        workflow = StateGraph(AgentState)

        # Add a simple pass-through node to act as a clear starting point for parallel branches
        workflow.add_node("start_node", lambda state: state)

        # Add agent nodes
        workflow.add_node("product_info_analyst", product_info_agent)
        workflow.add_node("capability_analyst", capability_agent)
        workflow.add_node("pricing_analyst", pricing_agent)
        workflow.add_node("summarizer", summary_agent)

        # Set the entry point
        workflow.set_entry_point("start_node")

        # Edges for parallel execution of product info, capability comparison, and pricing agents
        workflow.add_edge("start_node", "product_info_analyst")
        workflow.add_edge("start_node", "capability_analyst")
        workflow.add_edge("start_node", "pricing_analyst")

        # Edges to converge the outputs into the summary agent
        # LangGraph will ensure "summarizer" waits for all its direct predecessors.
        workflow.add_edge("product_info_analyst", "summarizer")
        workflow.add_edge("capability_analyst", "summarizer")
        workflow.add_edge("pricing_analyst", "summarizer")

        # Edge from the summary agent to the end of the workflow
        workflow.add_edge("summarizer", END)

        # Compile the workflow
        app = workflow.compile()

        # 2. Implement the command-line interface (Step 16)
        parser = argparse.ArgumentParser(description="Competitor Agent CLI")
        parser.add_argument(
            "--command",
            type=str,
            required=False,  # 改为非必需
            help="The user query for competitor analysis (e.g., '对比讯飞星火')"
        )
        args = parser.parse_args()

        # 如果未提供command参数，则提示用户输入查询
        if args.command:
            user_query = args.command
        else:
            # 原 ASCII 艺术开屏图与长篇使用说明已注释精简，仅保留关键提示
            print("🔍 竞品分析智能体系统（输入产品/模型名，或「对比 X 和 Y」）")

            user_query = input("💬 请输入您的分析需求: ")

            # 确保输入不为空
            while not user_query.strip():
                print(f"{ERROR_ICON} 输入不能为空，请重新输入！")
                user_query = input("请输入您的分析需求: ")

        # 记录用户查询
        execution_logger.log_agent_start("main", {"user_query": user_query})

        # 从查询中提取目标产品/模型名（去掉“一下”“帮我”等语气词）
        product_name = extract_product_name(user_query)

        # 记录提取结果
        logger.info(f"从查询中提取 - 目标产品名: {product_name}")

        # 获取当前时间信息
        current_datetime = datetime.now()
        current_date_cn = current_datetime.strftime("%Y年%m月%d日")
        current_date_en = current_datetime.strftime("%Y-%m-%d")
        current_weekday_cn = ["星期一", "星期二", "星期三", "星期四",
                              "星期五", "星期六", "星期日"][current_datetime.weekday()]
        current_time = current_datetime.strftime("%H:%M:%S")

        # 格式化完整的时间信息
        current_time_info = f"{current_date_cn} ({current_date_en}) {current_weekday_cn} {current_time}"

        logger.info(f"当前时间: {current_time_info}")

        # 准备初始状态
        initial_data = {
            "query": user_query,
            "current_date": current_date_en,
            "current_date_cn": current_date_cn,
            "current_time": current_time,
            "current_weekday_cn": current_weekday_cn,
            "current_time_info": current_time_info,
            "analysis_timestamp": current_datetime.isoformat()
        }
        if product_name:
            initial_data["product_name"] = product_name

        # Prepare the initial state for the workflow
        initial_state = AgentState(
            messages=[],  # Langchain convention
            data=initial_data,  # Application-specific data with extracted info
            metadata={}  # For any other run-specific info
        )

        print(f"\n{WAIT_ICON} 正在开始对 '{user_query}' 进行竞品分析...")
        if product_name:
            print(f"{WAIT_ICON} 目标产品: {product_name}")
        # logger.info(
        #     f"Starting competitor analysis workflow for query: '{user_query}'")

        # 显示分析阶段提示（控制台输出已精简，仅保留关键进度）
        # print(f"\n{WAIT_ICON} 正在执行产品信息调研...")
        # print(f"{WAIT_ICON} 正在执行能力对比分析...")
        # print(f"{WAIT_ICON} 正在执行定价分析...")
        # print(f"{WAIT_ICON} 这可能需要几分钟时间，请耐心等待...\n")

        # Invoke the workflow. This is a blocking call.
        final_state = await app.ainvoke(initial_state)
        print(f"{SUCCESS_ICON} 分析完成！")
        # logger.info("Workflow execution completed successfully")

        # 汇总各分析模块的失败情况，用于顶层状态与 main 执行记录
        final_data = (final_state or {}).get("data", {}) or {}
        agent_error_map = {
            "产品信息调研": "product_info_error",
            "能力对比分析": "capability_comparison_error",
            "定价分析": "pricing_analysis_error",
            "报告汇总": "summary_error",
        }
        failed_agents = [
            label for label, key in agent_error_map.items() if final_data.get(key)
        ]

        # Extract and print the final report
        if final_state and final_state.get("data") and "final_report" in final_state["data"]:
            # 完整报告较长，已保存到文件；控制台不再打印正文（如需查看可取消下面注释）
            # print("\n--- 最终分析报告 (Final Analysis Report) ---\n")
            # print(final_state["data"]["final_report"])

            # Display the report file path if available
            if "report_path" in final_state["data"]:
                print(
                    f"\n{SUCCESS_ICON} 报告已保存到: {final_state['data']['report_path']}")
                # logger.info(
                #     f"Report saved to: {final_state['data']['report_path']}")

                # 记录最终报告到执行日志
                execution_logger.log_final_report(
                    final_state["data"]["final_report"],
                    final_state["data"]["report_path"]
                )
        else:
            print(f"\n{ERROR_ICON} 错误: 无法从工作流中检索最终报告。")
            logger.error(
                "Could not retrieve the final report from the workflow")
            # print("调试信息 - 最终状态内容:", final_state)

        has_report = bool(final_data.get("final_report"))
        workflow_success = has_report and not failed_agents
        main_error = None
        if failed_agents:
            main_error = f"部分分析模块失败: {', '.join(failed_agents)}"
            logger.warning(f"{ERROR_ICON} {main_error}")
            print(f"{ERROR_ICON} {main_error}")
        elif not has_report:
            main_error = "未能生成最终报告"

        # 【修复】记录 main 节点的完成状态（此前只调用了 log_agent_start，
        # 导致摘要中 main 被误判为「❌ 失败」）
        execution_logger.log_agent_complete(
            "main",
            {
                "has_final_report": has_report,
                "report_path": final_data.get("report_path"),
                "failed_agents": failed_agents,
            },
            time.time() - main_start_time,
            success=workflow_success,
            error=main_error,
        )

        # 完成执行日志记录（顶层状态真实反映部分失败）
        finalize_execution_logger(success=workflow_success, error=main_error)
        print(f"{SUCCESS_ICON} 执行日志已保存到: {execution_logger.execution_dir}")

    except Exception as e:
        print(f"\n{ERROR_ICON} 工作流执行期间发生错误: {e}")
        logger.error(f"Error during workflow execution: {e}", exc_info=True)

        # 记录错误并完成执行日志
        try:
            execution_logger.log_agent_complete(
                "main",
                {"user_query": locals().get("user_query")},
                time.time() - main_start_time,
                success=False,
                error=str(e),
            )
        except Exception:
            logger.exception("记录 main 节点失败状态时出错")

        error_log_dir = execution_logger.execution_dir
        finalize_execution_logger(success=False, error=str(e))
        print(f"{ERROR_ICON} 错误日志已保存到: {error_log_dir}")


async def test_chain_agents():
    """Test function for running the agent chain directly"""
    from src.utils.state_definition import AgentState

    # Sample test query
    test_query = "对比讯飞星火"

    # Initialize state
    initial_state = AgentState(
        messages=[],
        data={"query": test_query},
        metadata={}
    )

    # Execute product info agent
    print(f"{WAIT_ICON} Running product info agent...")
    product_info_result = await product_info_agent(initial_state)

    # Execute capability agent
    print(f"{WAIT_ICON} Running capability agent...")
    capability_result = await capability_agent(initial_state)

    # Execute pricing agent
    print(f"{WAIT_ICON} Running pricing agent...")
    pricing_result = await pricing_agent(initial_state)

    # Merge results
    merged_data = {
        **initial_state.get("data", {}),
        **product_info_result.get("data", {}),
        **capability_result.get("data", {}),
        **pricing_result.get("data", {})
    }

    merged_state = AgentState(
        messages=[],
        data=merged_data,
        metadata={}
    )

    # Execute summary agent
    print(f"{WAIT_ICON} Running summary agent...")
    summary_result = await summary_agent(merged_state)

    # Print the final report
    if "final_report" in summary_result.get("data", {}):
        print("\n--- 最终分析报告 (Final Analysis Report) ---\n")
        print(summary_result["data"]["final_report"])

        # Display the report file path if available
        if "report_path" in summary_result["data"]:
            print(
                f"\n{SUCCESS_ICON} 报告已保存到: {summary_result['data']['report_path']}")
    else:
        print(f"\n{ERROR_ICON} 无法生成最终报告")

    return summary_result


if __name__ == "__main__":
    asyncio.run(main())
