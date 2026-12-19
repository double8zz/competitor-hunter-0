"""
总结 Agent：汇总产品信息/能力对比/定价分析三个维度的结果，生成竞品对比报告。
"""
import os
import re
import time
from typing import Dict, Any
from langchain_openai import ChatOpenAI

from src.utils.state_definition import AgentState
from src.utils.logging_config import setup_logger, ERROR_ICON, SUCCESS_ICON, WAIT_ICON
from src.utils.execution_logger import get_execution_logger
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv(override=True)

logger = setup_logger(__name__)


def _safe_filename_part(value: str, fallback: str = "competitor_analysis") -> str:
    """把产品名转为适合做文件名的片段：去空格、非法文件名字符与多余标点。"""
    text = (value or "").strip()
    text = re.sub(r"\s+", "_", text)
    text = re.sub(r'[<>:"/\\|?*]', "", text)
    text = re.sub(r"_+", "_", text).strip("._ ")
    return text or fallback


async def summary_agent(state: AgentState) -> Dict[str, Any]:
    """
    Consolidates analyses from product info, capability comparison, and pricing agents.
    Uses LLM to generate a final comprehensive report.
    """
    logger.info(f"{WAIT_ICON} SummaryAgent: Starting to consolidate analyses.")

    # 获取执行日志记录器
    execution_logger = get_execution_logger()
    agent_name = "summary_agent"

    current_data = dict(state.get("data", {}))
    messages = list(state.get("messages", []))
    user_query = current_data.get("query", "")

    # 记录agent开始执行
    execution_logger.log_agent_start(agent_name, {
        "user_query": user_query,
        "available_analyses": {
            "product_info": "product_info" in current_data,
            "capability_comparison": "capability_comparison" in current_data,
            "pricing_analysis": "pricing_analysis" in current_data
        },
        "input_data_keys": list(current_data.keys())
    })

    agent_start_time = time.time()

    # Get analyses from previous agents
    product_info = current_data.get(
        "product_info", "Not available")
    capability_comparison = current_data.get(
        "capability_comparison", "Not available")
    pricing_analysis = current_data.get("pricing_analysis", "Not available")

    # Error handling for individual analyses
    errors = []
    if "product_info_error" in current_data:
        errors.append(
            f"Product Info Analysis Error: {current_data['product_info_error']}")
    if "capability_comparison_error" in current_data:
        errors.append(
            f"Capability Comparison Error: {current_data['capability_comparison_error']}")
    if "pricing_analysis_error" in current_data:
        errors.append(
            f"Pricing Analysis Error: {current_data['pricing_analysis_error']}")

    # 目标产品名
    product_name = current_data.get("product_name", "Unknown Product")

    try:
        # Create OpenAI model (we're using direct API calls, not ReAct framework for summarization)
        api_key = os.getenv("OPENAI_COMPATIBLE_API_KEY")
        base_url = os.getenv("OPENAI_COMPATIBLE_BASE_URL")
        model_name = os.getenv("OPENAI_COMPATIBLE_MODEL")

        if not all([api_key, base_url, model_name]):
            logger.error(
                f"{ERROR_ICON} SummaryAgent: Missing OpenAI environment variables.")
            current_data["summary_error"] = "Missing OpenAI environment variables."

            # 记录agent执行失败
            execution_logger.log_agent_complete(agent_name, current_data, time.time(
            ) - agent_start_time, False, "Missing OpenAI environment variables")

            return {"data": current_data, "messages": messages}

        # 获取当前时间信息
        current_time_info = current_data.get("current_time_info", "未知时间")
        current_date = current_data.get("current_date", "未知日期")

        # Prepare the system prompt for summarization
        system_prompt = f"""
        你是一个专业的产品/大模型竞品分析师，负责创建全面、深入的竞品对比报告。
        
        **重要时间信息：当前实际时间是 {current_time_info}**
        **分析基准日期：{current_date}**
        
        这是真实的当前时间，不是你的训练数据截止时间。请在生成报告时：
        - 基于实际当前时间来判断数据的时效性
        - 正确标注"最新"、"近期"等时间概念
        - 在报告中明确标注分析的时间基准点为：{current_date}
        
        你的任务是综合三种不同的分析结果：
        1. 产品信息调研 - 关注产品定位、核心功能、应用场景
        2. 能力对比分析 - 关注技术能力、性能指标、差异化特点
        3. 定价分析 - 关注定价方案、性价比、成本结构

        请创建一份结构清晰、内容连贯的竞品对比报告，整合所有三种分析的见解。
        即使某些分析数据不完整或缺失，也请基于可用信息提供最佳的综合分析。

        报告应包含以下部分：
        
        # [目标产品] 竞品对比分析报告
        
        ## 执行摘要
        [提供简明扼要的总体结论和核心洞察]
        
        ## 产品概况
        [简要介绍产品的定位、核心功能、目标用户]
        
        ## 产品信息
        [详细分析产品定位、功能特点、应用场景]
        
        ## 能力对比
        [详细对比技术能力、性能指标、与同类产品的差异]
        
        ## 定价分析
        [详细分析定价方案、性价比、与竞品的价格对比]
        
        ## 综合评估
        [分析不同维度之间的一致点和分歧点，提供更全面的视角]
        
        ## 优劣势总结
        [总结该产品的优势、劣势和差异化定位]
        
        ## 附录：数据来源与限制
        [说明数据来源，以及分析过程中遇到的任何数据限制或缺失]

        输出必须是有效的Markdown格式，使用适当的标题、项目符号和格式。
        不要包含任何代码块标记，如```markdown或```，直接输出纯Markdown内容。
        
        使用专业的分析语言，但保持可读性。报告应该全面且深入，包含足够的细节和数据支持，
        同时聚焦于最重要的见解。
        
        **重要提醒：**
        - 请在报告末尾明确标注分析基准时间：{current_time_info}
        - 基于这个实际时间来判断所有数据的时效性
        - 避免使用模糊的时间概念，要基于实际当前时间进行判断
        
        如果某些分析数据不完整或有错误，请在报告中明确说明，并尽可能基于可用信息提供有价值的分析。
        """

        # Prepare the summary prompt
        summary_prompt_messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"""
            Please create a comprehensive competitor analysis report for {product_name} based on the following analyses.
            
            Original user query: {user_query}
            
            PRODUCT INFO:
            {product_info}
            
            CAPABILITY COMPARISON:
            {capability_comparison}
            
            PRICING ANALYSIS:
            {pricing_analysis}
            
            {"ANALYSIS ISSUES:" if errors else ""}
            {". ".join(errors) if errors else ""}
            
            IMPORTANT: Your output MUST be in valid Markdown format with proper headings, bullet points, 
            and formatting. Include a clear recommendation section at the end.
            
            DO NOT include any code block markers like ```markdown or ``` in your output.
            Just write pure Markdown content directly.
            """}
        ]

        logger.info(
            f"{WAIT_ICON} SummaryAgent: Generating final report using LLM for {product_name}...")

        # 记录模型配置
        model_config = {
            "model": model_name,
            "temperature": 0.5,
            "max_tokens": 10000,
            "api_base": base_url
        }

        # Use either the ChatOpenAI model or the existing get_chat_completion utility
        # Option 1: Using ChatOpenAI
        llm = ChatOpenAI(
            model=model_name,
            api_key=api_key,
            base_url=base_url,
            temperature=0.5,  # 提高温度以增加创造性和更自然的表达
            max_tokens=10000   # 增大输出长度以生成更详细的综合报告
        )

        # 记录LLM交互开始时间
        llm_start_time = time.time()

        llm_message = await llm.ainvoke(summary_prompt_messages)
        final_report = llm_message.content

        # 记录LLM交互执行时间
        llm_execution_time = time.time() - llm_start_time

        # 记录LLM交互详情
        execution_logger.log_llm_interaction(
            agent_name=agent_name,
            interaction_type="summary_generation",
            input_messages=summary_prompt_messages,
            output_content=final_report,
            model_config=model_config,
            execution_time=llm_execution_time
        )

        # Remove any markdown code block markers if they still appear
        final_report = final_report.replace(
            "```markdown", "").replace("```", "").strip()

        # Option 2: Using existing get_chat_completion (alternative approach)
        # final_report = await get_chat_completion(messages=summary_prompt_messages)

        logger.info(
            f"{SUCCESS_ICON} SummaryAgent: Final report generated for {product_name}.")
        logger.debug(f"Final report preview: {final_report[:300]}...")

        # Save the report to a Markdown file
        timestamp = time.strftime("%Y%m%d_%H%M%S")

        # 处理产品名，确保文件名有意义（去掉空格、非法字符和“一下”等语气词）
        safe_product_name = _safe_filename_part(product_name)
        if safe_product_name == "Unknown_Product" or safe_product_name == "Extracted_from_analysis":
            safe_product_name = _safe_filename_part(
                user_query.replace("分析", "").replace("对比", "").replace("一下", ""))
        safe_file_prefix = f"report_{safe_product_name}"

        report_filename = f"{safe_file_prefix}_{timestamp}.md"

        # Ensure the reports directory exists
        reports_dir = os.path.join(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))), "reports")
        os.makedirs(reports_dir, exist_ok=True)

        report_path = os.path.join(reports_dir, report_filename)

        with open(report_path, "w", encoding="utf-8") as f:
            f.write(final_report)

        logger.info(
            f"{SUCCESS_ICON} SummaryAgent: Report saved to {report_path}")

        # Return the updated state with the final report
        current_data["final_report"] = final_report
        current_data["report_path"] = report_path

        # 记录agent执行成功
        total_execution_time = time.time() - agent_start_time
        execution_logger.log_agent_complete(agent_name, {
            "final_report_length": len(final_report),
            "report_path": report_path,
            "report_preview": final_report,
            "llm_execution_time": llm_execution_time,
            "total_execution_time": total_execution_time
        }, total_execution_time, True)

        return {"data": current_data, "messages": messages}

    except Exception as e:
        logger.error(
            f"{ERROR_ICON} SummaryAgent: Error generating final report: {e}", exc_info=True)
        current_data["summary_error"] = f"Error generating final report: {e}"

        # Create a minimal report even if there was an error
        error_report = f"""
        # 竞品对比分析报告 for {product_name}
        
        **Error encountered during report generation**: {e}
        
        ## Available Analysis Fragments:
        
        - Product Info: {"Available" if product_info != "Not available" else "Not available"}
        - Capability Comparison: {"Available" if capability_comparison != "Not available" else "Not available"}
        - Pricing Analysis: {"Available" if pricing_analysis != "Not available" else "Not available"}
        
        Please review the individual analyses directly for more information.
        """
        current_data["final_report"] = error_report

        # Save the error report to a file as well
        timestamp = time.strftime("%Y%m%d_%H%M%S")

        # 处理产品名，确保文件名有意义
        safe_product_name = _safe_filename_part(product_name)
        if safe_product_name == "Unknown_Product" or safe_product_name == "Extracted_from_analysis":
            safe_product_name = _safe_filename_part(
                user_query.replace("分析", "").replace("对比", "").replace("一下", ""))
        safe_file_prefix = f"error_report_{safe_product_name}"

        report_filename = f"{safe_file_prefix}_{timestamp}.md"

        # Ensure the reports directory exists
        reports_dir = os.path.join(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))), "reports")
        os.makedirs(reports_dir, exist_ok=True)

        report_path = os.path.join(reports_dir, report_filename)

        with open(report_path, "w", encoding="utf-8") as f:
            f.write(error_report)

        logger.info(
            f"{ERROR_ICON} SummaryAgent: Error report saved to {report_path}")
        current_data["report_path"] = report_path

        # 记录agent执行失败
        execution_logger.log_agent_complete(
            agent_name, current_data, time.time() - agent_start_time, False, str(e))

        return {"data": current_data, "messages": messages}


# For local testing
async def test_summary_agent():
    """Test function for the summary agent"""
    from src.utils.state_definition import AgentState

    # Sample state for testing with mock analyses
    test_state = AgentState(
        messages=[],
        data={
            "query": "对比讯飞星火",
            "product_name": "讯飞星火",
            "product_info": "讯飞星火是科大讯飞推出的认知大模型，具备文本生成、语言理解、知识问答、逻辑推理等能力，覆盖教育、办公、医疗等多个应用场景。",
            "capability_comparison": "讯飞星火在中文理解和多模态能力上有优势，支持语音交互；相比豆包、Kimi 等模型，在垂直行业（教育、医疗）的数据积累更深。",
            "pricing_analysis": "讯飞星火提供免费体验额度，API 按 token 计费，具体价格分档；相比 ChatGPT 的订阅制，国内模型普遍提供更灵活的按量计费方式。"
        },
        metadata={}
    )

    # Run the agent
    result = await summary_agent(test_state)
    print("Summary Report:")
    print(result.get("data", {}).get("final_report", "No report generated"))
    print(
        f"Report saved to: {result.get('data', {}).get('report_path', 'Not saved')}")

    return result

if __name__ == "__main__":
    import asyncio
    asyncio.run(test_summary_agent())
