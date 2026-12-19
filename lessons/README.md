# 竞品分析多 Agent 系统学习路径

本目录是「Financial-MCP-Agent 竞品分析版」核心源码的逐文件详解，帮助从 0 理解一个基于 **LangGraph + MCP** 的多 Agent 系统是怎么搭起来的。

学完全部内容后，你能讲清四个面试高频点：

- **为什么用图编排而不是线性链** —— 并行分支 + 收敛 + 状态传递
- **MCP 解决什么问题、client 视角是什么** —— 工具像 USB 一样即插即用
- **ReAct Agent 怎么自主调工具** —— 模型自己决定调用哪个工具、传什么参数
- **状态如何传递、错误如何降级** —— `AgentState` + reducer + 逐层兜底

---

## 系统架构速览

```
start_node ──┬──> product_info_analyst (产品信息) ──┐
             ├──> capability_analyst   (能力对比) ──┼──> summarizer ──> END
             └──> pricing_analyst       (定价分析) ──┘
```

- 三个分析 Agent **并行**执行，各是一个 **ReAct agent**，通过 **MCP 客户端**加载自建 MCP server 的两个工具（`scrape_page` 抓网页、`search` 搜索）。
- 汇总 Agent 把三份分析合并成 Markdown 报告，写入 `reports/`。
- 整个系统通过 `AgentState`（TypedDict + reducer）在节点间传递数据。

---

## 核心概念对照

| 概念 | 在本项目中的落点 | 对应文件 |
|------|----------------|---------|
| 图编排（StateGraph） | 定义节点、并行边、收敛边 | `src/main.py` |
| 状态管理（reducer） | `messages` 累加 / `data`、`metadata` 合并 | `src/utils/state_definition.py` |
| MCP · Server | 暴露 `scrape_page` / `search` 工具 | `src/tools/competitor_tools_server.py` |
| MCP · Client | `MultiServerMCPClient` 加载工具 | `src/tools/mcp_client.py` |
| MCP · 传输 | stdio（子进程 + JSON-RPC + 环境变量透传） | `src/tools/mcp_config.py` |
| ReAct Agent | `create_react_agent(llm, tools)` | 三个 `*_agent.py` |
| ReAct 运行治理 | `recursion_limit`、工具日志回调、超限降级 | `src/utils/react_runner.py` |
| 可观测性 | 每次运行落盘独立日志目录 | `src/utils/execution_logger.py` |

---

## 源码文件详解

| 顺序 | 文档 | 对应源码 | 角色 |
|------|------|---------|------|
| 1 | [state_definition.py 详解](主项目_state_definition.md) | `src/utils/state_definition.py` | 状态定义（AgentState + reducer） |
| 2 | [mcp_config.py 详解](主项目_mcp_config.md) | `src/tools/mcp_config.py` | MCP server 连接配置（含环境变量透传） |
| 3 | [competitor_tools_server.py 详解](主项目_competitor_tools_server.md) | `src/tools/competitor_tools_server.py` | 竞品分析 MCP server（scrape_page / search） |
| 4 | [mcp_client.py 详解](主项目_mcp_client.md) | `src/tools/mcp_client.py` | MCP 客户端（加锁缓存与工具过滤） |
| 5 | [react_runner.py 详解](主项目_react_runner.md) | `src/utils/react_runner.py` | ReAct 运行辅助（步数上限、降级、工具可观测性） |
| 6 | [product_info_agent.py 详解](主项目_product_info_agent.md) | `src/agents/product_info_agent.py` | 产品信息调研 Agent（ReAct 范式） |
| 7 | [capability_agent.py 详解](主项目_capability_agent.md) | `src/agents/capability_agent.py` | 能力对比 Agent |
| 8 | [pricing_agent.py 详解](主项目_pricing_agent.md) | `src/agents/pricing_agent.py` | 定价分析 Agent |
| 9 | [summary_agent.py 详解](主项目_summary_agent.md) | `src/agents/summary_agent.py` | 汇总 Agent（生成报告） |
| 10 | [logging_config.py 详解](主项目_logging_config.md) | `src/utils/logging_config.py` | 日志配置（控制台 WARNING / 文件 DEBUG） |
| 11 | [execution_logger.py 详解](主项目_execution_logger.md) | `src/utils/execution_logger.py` | 执行日志系统（可观测性） |
| 12 | [main.py 详解](主项目_main.md) | `src/main.py` | LangGraph 图编排 + CLI 入口 |

---

## 推荐阅读顺序

1. **state_definition.py** —— 先懂"状态"长什么样、reducer 怎么合并，这是所有 Agent 之间传数据的地基。
2. **mcp_config.py → competitor_tools_server.py → mcp_client.py** —— 按 MCP 的 Server→Client 顺序，先懂"工具提供方"，再懂"工具消费方"。
3. **react_runner.py** —— 三个分析 Agent 共用的 ReAct 运行器：`recursion_limit`、超限降级、工具调用日志回调。
4. **product_info_agent.py**（重点）→ **capability_agent.py** → **pricing_agent.py** —— 三个分析 Agent 结构完全同构，读透第一个，后两个只需看差异（prompt 与输出字段）。
5. **summary_agent.py** —— 上游结果怎么被合并成报告。
6. **logging_config.py → execution_logger.py** —— 可观测性，理解"Agent 行为不可控，所以要记录轨迹"。
7. **main.py** —— 图编排总装，把上面所有组件串成并行工作流。

> 阅读逻辑：先懂「状态」和「工具」，再懂「单个 Agent」，最后懂「图怎么把 Agent 编排起来」。

---

## 环境准备

```bash
# 必须用 Python 3.11（langchain==0.3.0 对 3.13 支持不完善）
conda create -n competitor_env python=3.11 -y
conda activate competitor_env
pip install -r requirements.txt

# 复制 .env.example 为 .env，填入密钥
cp .env.example .env
```

```env
OPENAI_COMPATIBLE_API_KEY=sk-你的DeepSeekKey
OPENAI_COMPATIBLE_BASE_URL=https://api.deepseek.com
OPENAI_COMPATIBLE_MODEL=deepseek-chat
TAVILY_API_KEY=tvly-你的TavilyKey   # search 工具需要，可选
```

运行：

```bash
python src/main.py --command "对比讯飞星火"
# 或不带参数进入交互式模式
python src/main.py
```
