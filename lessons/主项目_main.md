# 主项目 · main.py 详解

> 文件路径：`src/main.py`
> 定位：**LangGraph 图编排 + CLI 入口**。把四个 Agent 用 `StateGraph` 编排成「并行分析 + 汇总」的工作流，解析用户输入、提取产品名、准备初始状态、执行并输出报告路径。
> 核心概念：StateGraph（节点/边/并行/收敛）、`compile()`、`ainvoke()`、CLI 交互、产品名提取、部分失败的顶层状态判定。

---

## 一、这个文件是谁

它是整个系统的「总装车间」：别的文件都是零件（状态、工具、Agent），`main.py` 负责把它们**按图结构组装起来**，并提供一个命令行入口让用户输入产品名、拿到竞品报告。

它回答了一个核心问题——**为什么用图编排而不是线性链**：因为需要「三个 Agent 并行跑，再收敛到汇总节点」，线性链做不到并行分支。

```
start_node ──┬──> product_info_analyst ──┐
             ├──> capability_analyst   ──┼──> summarizer ──> END
             └──> pricing_analyst       ──┘
```

---

## 二、逐块讲解

### 第 1 块：导入与项目根路径（第 1–25 行）

```python
from src.utils.state_definition import AgentState
from src.agents.summary_agent import summary_agent
from src.agents.pricing_agent import pricing_agent
from src.agents.capability_agent import capability_agent
from src.agents.product_info_agent import product_info_agent
from langgraph.graph import StateGraph, END
from dotenv import load_dotenv
import argparse, asyncio, os, sys, re, time
from datetime import datetime

logger = setup_logger(__name__)
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PROJECT_ROOT)
```

- `StateGraph, END`：LangGraph 的图构建核心。
- **`_PROJECT_ROOT` + `sys.path.insert(0, ...)`**：把项目根目录插到 `sys.path` 最前面，保证 `from src.agents...` 正确导入，直接 `python src/main.py` 也能跑；同时给后续日志绝对路径提供基准。
- `load_dotenv(override=True)`：加载 `.env`，`override=True` 用文件值覆盖已有环境变量。

### 第 2 块：环境变量日志（已注释，第 29–40 行）

```python
load_dotenv(override=True)

# Debug: 打印关键环境变量以验证配置（控制台输出过多，已注释，详情见日志文件）
# logger.info(f"Environment Variables Loaded:")
# logger.info(f"  OPENAI_COMPATIBLE_MODEL: ...")
...
```

原实现在启动时打印模型、Base URL、脱敏后的 API Key；为了减少控制台噪音已注释掉，配置详情仍可从执行日志 `execution_info.json` 中查看。

### 第 3 块：`extract_product_name` — 产品名提取（第 44–76 行）

```python
def extract_product_name(user_query: str) -> str:
    """从自然语言查询中提取目标产品/模型名，去掉“帮我/对比一下”等请求词与语气词。"""
    text = (user_query or "").strip()
    if not text:
        return ""

    # 1. 去掉开头的礼貌/请求词
    text = re.sub(r"^(?:请|帮我|帮忙|麻烦你|麻烦|给我|我想|我想要|想|能不能|可以|能否|能)+", "", text).strip()

    # 2. 去掉动作关键词，取其后部分作为候选（长关键词优先）
    for keyword in ("对比一下", "比较一下", "分析一下", ... "对比", "比较", "分析",
                    "调研", "了解", "看看", "评估", "研究", "调查"):
        idx = text.find(keyword)
        if idx != -1:
            rest = text[idx + len(keyword):].strip()
            if rest:
                text = rest
                break

    # 3. 去掉开头的语气词/量词（如“一下”“关于”“的”等）
    text = re.sub(r"^(?:一下|一下子|下|关于|有关|对于|针对|把|将|对|的)+", "", text).strip()

    # 4. 去掉结尾的“的定价/的能力/的情况”等询问后缀
    text = re.sub(r"[的]?(?:定价(?:情况)?|价格(?:情况)?|能力(?:和价格|对比)?|情况|功能|介绍|信息|怎么样|如何|吧|吗|呢|呀|啊)+$", "", text).strip(" ，,。.?？!！")

    return text or user_query.strip()
```

四条规则依次处理：

1. 去开头请求词：`帮我对比一下DeepSeek和Kimi` → `对比一下DeepSeek和Kimi`；
2. 识别「对比/分析/调研/了解…」等动作关键词（长词优先），取其后作为候选：→ `DeepSeek和Kimi`；
3. 去开头语气词：「一下」「关于」「对于」等；
4. 去结尾询问后缀：「的定价」「的能力和价格」「怎么样」等。

这样既能把 `帮我对比一下DeepSeek和Kimi` 正确提取为 `DeepSeek和Kimi`，也能让后续报告文件名不再出现「一下」。

### 第 4 块：初始化执行日志 + 构建图（第 80–119 行）⭐ 核心

```python
async def main():
    # 【修复】使用项目根目录下的绝对路径，避免从 src/ 启动时把 logs 建到 src/logs/
    # 执行轨迹放到 logs/runs/，与模块运行日志（logs/app/）分开
    execution_logger = initialize_execution_logger(
        os.path.join(_PROJECT_ROOT, "logs", "runs"))
    logger.info(f"{SUCCESS_ICON} 执行日志系统已初始化，日志目录: {execution_logger.execution_dir}")
    main_start_time = time.time()

    workflow = StateGraph(AgentState)

    workflow.add_node("start_node", lambda state: state)   # 起始节点（透传）
    workflow.add_node("product_info_analyst", product_info_agent)
    workflow.add_node("capability_analyst", capability_agent)
    workflow.add_node("pricing_analyst", pricing_agent)
    workflow.add_node("summarizer", summary_agent)

    workflow.set_entry_point("start_node")

    # 并行分支：start 同时连向三个分析 Agent
    workflow.add_edge("start_node", "product_info_analyst")
    workflow.add_edge("start_node", "capability_analyst")
    workflow.add_edge("start_node", "pricing_analyst")

    # 收敛：三个分析 Agent 都连向 summarizer
    workflow.add_edge("product_info_analyst", "summarizer")
    workflow.add_edge("capability_analyst", "summarizer")
    workflow.add_edge("pricing_analyst", "summarizer")

    workflow.add_edge("summarizer", END)

    app = workflow.compile()
```

这是整个系统最核心的编排逻辑：

1. **`StateGraph(AgentState)`**：以 `AgentState` 为共享状态的图。
2. **`add_node`**：注册节点。`start_node` 是 `lambda state: state` 透传节点——LangGraph 需要明确起点，从它同时 fan-out 三条边。
3. **并行分支**：`start_node` 连向三个分析 Agent 三条边，LangGraph 会**并行**执行它们。
4. **收敛**：三个 Agent 都连向 `summarizer`，LangGraph 保证 **summarizer 等所有直接前驱都完成后才执行**。
5. **`add_edge("summarizer", END)`**：汇总完结束。
6. **`compile()`**：把图编译成可执行应用 `app`。

> 面试重点：`add_edge` 从同一节点出发多条边 = 并行；多个节点指向同一节点 = 收敛（该节点等所有前驱）。这就是「线性链做不到，图能表达」的具体实现。

### 第 5 块：CLI 解析与精简启动输出（第 121–144 行）

```python
parser = argparse.ArgumentParser(description="Competitor Agent CLI")
parser.add_argument("--command", type=str, required=False, ...)
args = parser.parse_args()

if args.command:
    user_query = args.command
else:
    # 原 ASCII 艺术开屏图与长篇使用说明已注释精简，仅保留关键提示
    print("🔍 竞品分析智能体系统（输入产品/模型名，或「对比 X 和 Y」）")
    user_query = input("💬 请输入您的分析需求: ")
    while not user_query.strip():
        print(f"{ERROR_ICON} 输入不能为空，请重新输入！")
        user_query = input("请输入您的分析需求: ")
```

- 两种输入方式：`--command "对比讯飞星火"` 直接跑，或不带参数进入交互式模式。
- 原来庞大的 ASCII 开屏图、使用说明列表已注释精简，只保留一行提示和控制台输入框，减少控制台刷屏。

### 第 6 块：提取产品名 + 准备初始状态（第 145–184 行）

```python
execution_logger.log_agent_start("main", {"user_query": user_query})

product_name = extract_product_name(user_query)
logger.info(f"从查询中提取 - 目标产品名: {product_name}")

current_datetime = datetime.now()
...
current_time_info = f"{current_date_cn} ({current_date_en}) {current_weekday_cn} {current_time}"

initial_data = {
    "query": user_query,
    "current_date": current_date_en,
    ...
    "analysis_timestamp": current_datetime.isoformat()
}
if product_name:
    initial_data["product_name"] = product_name

initial_state = AgentState(messages=[], data=initial_data, metadata={})
```

- 调用 `extract_product_name` 得到干净的产品名（不再带「一下」）；
- 生成中文/英文日期、星期、时间拼成 `current_time_info`，注入每个 Agent 的 prompt 作为时间基准；
- 把 `query`、`product_name`、时间信息塞进 `data`，构造初始 `AgentState`。

### 第 7 块：执行工作流 + 进度输出（第 186–200 行）

```python
print(f"\n{WAIT_ICON} 正在开始对 '{user_query}' 进行竞品分析...")
if product_name:
    print(f"{WAIT_ICON} 目标产品: {product_name}")

# 显示分析阶段提示（控制台输出已精简，仅保留关键进度）
# print(f"\n{WAIT_ICON} 正在执行产品信息调研...")
# print(f"{WAIT_ICON} 正在执行能力对比分析...")
# print(f"{WAIT_ICON} 正在执行定价分析...")
# print(f"{WAIT_ICON} 这可能需要几分钟时间，请耐心等待...\n")

final_state = await app.ainvoke(initial_state)
print(f"{SUCCESS_ICON} 分析完成！")
```

- **`app.ainvoke(initial_state)`**：一行代码执行整个图，LangGraph 自动调度并行分支、等收敛、按 reducer 合并状态。
- 阶段提示打印已注释，只保留开始/目标产品/完成三条关键进度。

### 第 8 块：汇总失败模块 + 输出报告（第 204–249 行）

```python
final_data = (final_state or {}).get("data", {}) or {}
agent_error_map = {
    "产品信息调研": "product_info_error",
    "能力对比分析": "capability_comparison_error",
    "定价分析": "pricing_analysis_error",
    "报告汇总": "summary_error",
}
failed_agents = [label for label, key in agent_error_map.items() if final_data.get(key)]

if final_state and final_state.get("data") and "final_report" in final_state["data"]:
    # 完整报告较长，已保存到文件；控制台不再打印正文（如需查看可取消下面注释）
    # print(final_state["data"]["final_report"])
    if "report_path" in final_state["data"]:
        print(f"\n{SUCCESS_ICON} 报告已保存到: {final_state['data']['report_path']}")
        execution_logger.log_final_report(
            final_state["data"]["final_report"],
            final_state["data"]["report_path"]
        )

has_report = bool(final_data.get("final_report"))
workflow_success = has_report and not failed_agents
main_error = None
if failed_agents:
    main_error = f"部分分析模块失败: {', '.join(failed_agents)}"
    logger.warning(f"{ERROR_ICON} {main_error}")
    print(f"{ERROR_ICON} {main_error}")
elif not has_report:
    main_error = "未能生成最终报告"
```

- **顶层状态真实反映失败**：检查 `product_info_error / capability_comparison_error / pricing_analysis_error / summary_error`，任意一个存在就记为部分失败；此前即使 2/3 分析失败，摘要也会显示「成功」。
- 完整报告不再刷屏打印到控制台，只在终端提示**报告保存路径**（正文在 `reports/*.md` 文件里；需要控制台查看可取消注释）。
- 执行日志的顶层 `success` 现在由 `workflow_success` 决定。

### 第 9 块：记录 main 节点 + 收尾日志（第 251–265 行）

```python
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

finalize_execution_logger(success=workflow_success, error=main_error)
print(f"{SUCCESS_ICON} 执行日志已保存到: {execution_logger.execution_dir}")
```

- 此前只调用了 `log_agent_start("main", ...)` 没调 complete，导致 `EXECUTION_SUMMARY.md` 把 main 误统计为「❌ 失败」；现在补全。
- 最后收尾执行日志并打印日志目录。

### 第 10 块：异常兜底（第 267–285 行）

```python
except Exception as e:
    print(f"\n{ERROR_ICON} 工作流执行期间发生错误: {e}")
    logger.error(f"Error during workflow execution: {e}", exc_info=True)
    try:
        execution_logger.log_agent_complete(
            "main", {"user_query": locals().get("user_query")},
            time.time() - main_start_time, success=False, error=str(e))
    except Exception:
        logger.exception("记录 main 节点失败状态时出错")
    error_log_dir = execution_logger.execution_dir
    finalize_execution_logger(success=False, error=str(e))
    print(f"{ERROR_ICON} 错误日志已保存到: {error_log_dir}")
```

整个工作流异常时：记录 main 失败、取执行日志目录、收尾日志、打印错误信息——用户总能拿到日志路径去排查。

---

## 三、完整数据流

```
用户输入 "帮我对比一下DeepSeek和Kimi"
    ↓
extract_product_name → "DeepSeek和Kimi"
    ↓
准备 AgentState（query + product_name + 时间信息）
    ↓
app.ainvoke(initial_state)
    ↓ LangGraph 调度
start_node ─┬─> product_info_agent → data["product_info"]
            ├─> capability_agent   → data["capability_comparison"]   (三者并行)
            └─> pricing_agent      → data["pricing_analysis"]
    ↓ 收敛（等三者都完成）
summarizer → data["final_report"] + data["report_path"]
    ↓
检查 failed_agents → 打印报告路径/日志路径 → 收尾执行日志
```

---

## 四、一句话总结

> `main.py` 用 `StateGraph` 把「start → 三分析 Agent（并行）→ summarizer（收敛）→ END」编排成图，`compile()` 后 `ainvoke()` 一行执行；外层负责精简的 CLI 交互、干净的产品名提取、初始状态准备、部分失败判定与日志收尾——是整个系统「图编排」思想的集中体现。
