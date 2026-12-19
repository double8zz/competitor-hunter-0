# 主项目 · summary_agent.py 详解

> 文件路径：`src/agents/summary_agent.py`
> 定位：**汇总 Agent**。把产品信息、能力对比、定价分析三份结果合并成一份结构化 Markdown 竞品报告，写入 `reports/` 并回填 `data["final_report"]`。
> 核心概念：非 ReAct 的纯 LLM 汇总、system/user 双层 prompt、文件名清理、报告落盘、错误兜底报告。

---

## 一、这个文件是谁

三个分析 Agent 并行跑完后，各自产出一段文字，但用户要的是一份**连贯、结构化的最终报告**。`summary_agent` 就是那个「收口」节点：

- 它**不用 ReAct、不用工具**，只用一次纯 LLM 调用做文本汇总。
- 读入 `product_info` / `capability_comparison` / `pricing_analysis` 三份内容，让 LLM 合成 Markdown 报告。
- 把报告保存到 `reports/report_<产品名>_<时间戳>.md`，并把内容写回 `data["final_report"]`。
- 失败时降级生成 `reports/error_report_<产品名>_<时间戳>.md`，并写入 `data["summary_error"]`。

```
三个分析结果 ──> summary_agent ──> 最终 Markdown 报告 ──> reports/ + data["final_report"]
```

---

## 二、逐块讲解

### 第 1 块：导入、文件名清理函数与日志初始化（第 1–27 行）

```python
import os
import re
import time
from typing import Dict, Any
from langchain_openai import ChatOpenAI

from src.utils.state_definition import AgentState
from src.utils.logging_config import setup_logger, ERROR_ICON, SUCCESS_ICON, WAIT_ICON
from src.utils.execution_logger import get_execution_logger
from dotenv import load_dotenv

load_dotenv(override=True)
logger = setup_logger(__name__)


def _safe_filename_part(value: str, fallback: str = "competitor_analysis") -> str:
    """把产品名转为适合做文件名的片段：去空格、非法文件名字符与多余标点。"""
    text = (value or "").strip()
    text = re.sub(r"\s+", "_", text)
    text = re.sub(r'[<>:"/\\|?*]', "", text)
    text = re.sub(r"_+", "_", text).strip("._ ")
    return text or fallback
```

- `re`：用于文件名清理的正则。
- `_safe_filename_part` 放在模块顶层，成功报告与错误报告两处都会复用（避免重复写清理逻辑）。
- `load_dotenv(override=True)`：独立加载 `.env`，保证单独测试本模块时也能读到模型配置。

### 第 2 块：读取状态、三份分析 + 收集错误（第 30–78 行）

```python
async def summary_agent(state: AgentState) -> Dict[str, Any]:
    logger.info(f"{WAIT_ICON} SummaryAgent: Starting to consolidate analyses.")

    execution_logger = get_execution_logger()
    agent_name = "summary_agent"

    current_data = dict(state.get("data", {}))
    messages = list(state.get("messages", []))
    user_query = current_data.get("query", "")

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

    product_info = current_data.get("product_info", "Not available")
    capability_comparison = current_data.get("capability_comparison", "Not available")
    pricing_analysis = current_data.get("pricing_analysis", "Not available")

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

    product_name = current_data.get("product_name", "Unknown Product")
```

- **先复制再修改**：`current_data = dict(...)`、`messages = list(...)`，避免修改共享状态对象。
- `log_agent_start` 记录入参摘要，`available_analyses` 的三个 key 已与业务字段对齐（`product_info` / `capability_comparison` / `pricing_analysis`）。
- 三个字段各自 `.get(key, "Not available")` 兜底——即使上游某个 Agent 失败没写入，汇总也不会崩。
- 收集上游的 `*_error` 字段（包括降级 Agent 写入的错误说明），注入 prompt 让模型如实说明「哪些分析缺失」。

### 第 3 块：校验环境变量 + 创建 LLM（第 80–100 行）

```python
try:
    api_key = os.getenv("OPENAI_COMPATIBLE_API_KEY")
    base_url = os.getenv("OPENAI_COMPATIBLE_BASE_URL")
    model_name = os.getenv("OPENAI_COMPATIBLE_MODEL")

    if not all([api_key, base_url, model_name]):
        logger.error(f"{ERROR_ICON} SummaryAgent: Missing OpenAI environment variables.")
        current_data["summary_error"] = "Missing OpenAI environment variables."
        execution_logger.log_agent_complete(
            agent_name, current_data, time.time() - agent_start_time,
            False, "Missing OpenAI environment variables")
        return {"data": current_data, "messages": messages}

    current_time_info = current_data.get("current_time_info", "未知时间")
    current_date = current_data.get("current_date", "未知日期")
```

- 缺少任一 OpenAI 兼容环境变量时：写入 `summary_error`、记录 agent 执行失败并直接返回（不落盘报告）。

### 第 4 块：System Prompt（第 101–161 行）⭐ 核心

```python
system_prompt = f"""
你是一个专业的产品/大模型竞品分析师...
**重要时间信息：当前实际时间是 {current_time_info}**
**分析基准日期：{current_date}**
...
你的任务是综合三种不同的分析结果：
1. 产品信息调研 - 关注产品定位、核心功能、应用场景
2. 能力对比分析 - 关注技术能力、性能指标、差异化特点
3. 定价分析 - 关注定价方案、性价比、成本结构
...
报告应包含以下部分：
# [目标产品] 竞品对比分析报告
## 执行摘要
## 产品概况
## 产品信息
## 能力对比
## 定价分析
## 综合评估
## 优劣势总结
## 附录：数据来源与限制
...
输出必须是有效的Markdown格式...不要包含任何代码块标记..."""
```

几个关键设计：

1. **注入时间基准**：反复强调「当前实际时间」，让模型判断数据时效性（避免用训练数据里的旧信息说成「最新」）。
2. **显式规定报告结构**：列出 8 个章节标题，强制结构化输出，方便面试讲「结构化准确率」这个评测指标。
3. **禁止代码块标记**：明确要求「不要输出 ```markdown」，因为报告要直接落盘成 .md 文件，多了围栏会污染内容。
4. **允许数据缺失**：提示「即使数据不完整也基于可用信息提供分析」——上游失败时汇总仍有产出。

### 第 5 块：User Prompt 拼装三份内容（第 163–189 行）

```python
summary_prompt_messages = [
    {"role": "system", "content": system_prompt},
    {"role": "user", "content": f"""
        Please create a comprehensive competitor analysis report for {product_name} ...
        Original user query: {user_query}
        PRODUCT INFO:
        {product_info}
        CAPABILITY COMPARISON:
        {capability_comparison}
        PRICING ANALYSIS:
        {pricing_analysis}
        {"ANALYSIS ISSUES:" if errors else ""}
        {". ".join(errors) if errors else ""}
        ..."""}
]
```

- 用 `system` + `user` 两层消息：system 定角色与规则，user 塞实际数据。
- 直接把三份分析结果和错误列表拼进 user 消息，让 LLM 据此生成报告。

### 第 6 块：调用 LLM + 记录交互 + 清洗（第 191–240 行）

```python
model_config = {
    "model": model_name,
    "temperature": 0.5,
    "max_tokens": 10000,
    "api_base": base_url,
}
llm = ChatOpenAI(
    model=model_name,
    api_key=api_key,
    base_url=base_url,
    temperature=0.5,
    max_tokens=10000,
)

llm_start_time = time.time()
llm_message = await llm.ainvoke(summary_prompt_messages)
final_report = llm_message.content
llm_execution_time = time.time() - llm_start_time

execution_logger.log_llm_interaction(
    agent_name=agent_name,
    interaction_type="summary_generation",
    input_messages=summary_prompt_messages,
    output_content=final_report,
    model_config=model_config,
    execution_time=llm_execution_time,
)

final_report = final_report.replace("```markdown", "").replace("```", "").strip()
```

- `temperature=0.5` 比分析 Agent 略高，让报告表达更自然。
- `max_tokens=10000` 大输出，容纳完整报告。
- 通过 `execution_logger.log_llm_interaction` 记录完整 prompt、输出、模型配置和耗时。
- **二次清洗**：即使模型没听话输出了代码块标记，也在这里强制移除（防御式处理）。

### 第 7 块：落盘报告（第 242–269 行）

```python
timestamp = time.strftime("%Y%m%d_%H%M%S")

safe_product_name = _safe_filename_part(product_name)
if safe_product_name == "Unknown_Product" or safe_product_name == "Extracted_from_analysis":
    safe_product_name = _safe_filename_part(
        user_query.replace("分析", "").replace("对比", "").replace("一下", ""))
safe_file_prefix = f"report_{safe_product_name}"

report_filename = f"{safe_file_prefix}_{timestamp}.md"

reports_dir = os.path.join(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))), "reports")
os.makedirs(reports_dir, exist_ok=True)
report_path = os.path.join(reports_dir, report_filename)

with open(report_path, "w", encoding="utf-8") as f:
    f.write(final_report)

current_data["final_report"] = final_report
current_data["report_path"] = report_path
```

- 文件名含产品名 + 时间戳，避免覆盖；`_safe_filename_part` 统一处理空格、Windows 非法字符和多余标点，fallback 时还会去掉「分析/对比/一下」等词，避免出现 `report_一下DeepSeek和Kimi_...md` 这类文件名。
- `reports/` 目录不存在则 `makedirs` 自动创建。
- 报告内容写回 `data["final_report"]`、路径写回 `data["report_path"]`；`main.py` 会在控制台打印**报告路径**（完整正文不再刷屏打印，可在报告文件中查看）并记录到执行日志。

成功路径随后还会记录执行完成：

```python
total_execution_time = time.time() - agent_start_time
execution_logger.log_agent_complete(agent_name, {
    "final_report_length": len(final_report),
    "report_path": report_path,
    "report_preview": final_report,
    "llm_execution_time": llm_execution_time,
    "total_execution_time": total_execution_time
}, total_execution_time, True)

return {"data": current_data, "messages": messages}
```

### 第 8 块：异常兜底报告（第 283–334 行）

```python
except Exception as e:
    logger.error(f"{ERROR_ICON} SummaryAgent: Error generating final report: {e}", exc_info=True)
    current_data["summary_error"] = f"Error generating final report: {e}"

    error_report = f"""
    # 竞品对比分析报告 for {product_name}
    **Error encountered during report generation**: {e}
    ## Available Analysis Fragments:
    - Product Info: {"Available" if ... else "Not available"}
    - Capability Comparison: ...
    - Pricing Analysis: ...
    """
    current_data["final_report"] = error_report

    # 同样使用 _safe_filename_part 生成 error_report_*.md 并落盘
    ...
    current_data["report_path"] = report_path
    execution_logger.log_agent_complete(
        agent_name, current_data, time.time() - agent_start_time, False, str(e))
    return {"data": current_data, "messages": messages}
```

**即使 LLM 调用失败，也会生成一份最小「错误报告」并落盘为 `error_report_*.md`**，同时写入 `data["summary_error"]`（后续 `main.py` 会把它算作失败模块）——保证用户总能拿到一个文件，而不是空手而归。这是「优雅降级」的典型实现。

---

## 三、数据流

```
product_info / capability_comparison / pricing_analysis (+ *_error)
    ↓
system_prompt（角色 + 8 章节结构 + 时间基准）
    ↓
user prompt（拼三份内容 + errors）
    ↓
llm.ainvoke → final_report
    ↓ log_llm_interaction（记录 prompt/输出/耗时）
清洗代码块标记 → _safe_filename_part → 落盘 reports/report_*.md
    ↓
data["final_report"] + data["report_path"]
    ↓
失败时 → summary_error + error_report_*.md
```

---

## 四、一句话总结

> `summary_agent` 用一次纯 LLM 调用（非 ReAct）把三份分析合并成固定 8 章节的 Markdown 报告，注入时间基准、强约束输出格式、用 `_safe_filename_part` 生成干净文件名落盘到 `reports/`，并在 LLM 失败时降级生成最小错误报告——是工作流的「收口」节点。
