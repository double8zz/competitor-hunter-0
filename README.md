<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=gradient&customColorList=12,15,20,24&height=200&section=header&text=竞品分析智能体系统&fontSize=72&fontAlignY=35&desc=产品/大模型竞品对比平台&descAlignY=60&animation=fadeIn" />

[![License](https://img.shields.io/badge/License-GPLv3-lightgrey.svg?style=flat-square&logo=gnu)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11-blue.svg?style=flat-square&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![LangGraph](https://img.shields.io/badge/LangGraph-0.2.56-green?style=flat-square)](https://github.com/langchain-ai/langgraph)
[![MCP](https://img.shields.io/badge/MCP-Tools-E6162D?style=flat-square)](https://modelcontextprotocol.io/)

<img src="https://img.shields.io/badge/智能分析-产品信息/能力对比/定价-E6162D?style=for-the-badge">

</div>

<div align="center">
<img src="https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/rainbow.png" width="100%">
</div>

## 🔍 项目概述

这是一个基于 **LangGraph + MCP** 的多 Agent 竞品分析系统。输入一个产品或大模型名，系统会自动完成「产品信息调研 → 能力对比 → 定价分析」三个维度的并行分析，并汇总成一份结构化的竞品对比报告。

> 本项目由 [Financial-MCP-Agent](https://github.com/24mlight/Financial-MCP-Agent)（A 股金融分析）改造而来：保留其「并行多 Agent + `MultiServerMCPClient`（client 视角）调工具」的核心架构，把场景切换为产品/大模型竞品对比，工具替换为自建的竞品分析 MCP server。

<div align="center">
<table>
  <tr>
    <td align="center"><img src="https://img.icons8.com/fluency/48/null/group-of-projects.png" width="30px"/><br><b>多 Agent 协作</b></td>
    <td align="center"><img src="https://img.icons8.com/fluency/48/null/tools.png" width="30px"/><br><b>MCP 工具集成</b></td>
    <td align="center"><img src="https://img.icons8.com/fluency/48/null/artificial-intelligence.png" width="30px"/><br><b>ReAct 智能调用</b></td>
  </tr>
  <tr>
    <td>三个分析 Agent 并行工作，各司其职</td>
    <td>通过 MCP 协议标准化接入抓取/搜索工具</td>
    <td>每个分析 Agent 用 ReAct 自主决定工具调用</td>
  </tr>
  <tr>
    <td align="center"><img src="https://img.icons8.com/fluency/48/null/data-flow.png" width="30px"/><br><b>状态传递</b></td>
    <td align="center"><img src="https://img.icons8.com/fluency/48/null/markdown.png" width="30px"/><br><b>Markdown 报告</b></td>
    <td align="center"><img src="https://img.icons8.com/fluency/48/null/query.png" width="30px"/><br><b>自然语言查询</b></td>
  </tr>
  <tr>
    <td>用 AgentState 在节点间传递数据</td>
    <td>自动生成 Markdown 报告并保存</td>
    <td>支持任意自然语言描述分析需求</td>
  </tr>
</table>
</div>

<div align="center">
<img src="https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/rainbow.png" width="100%">
</div>

## ✨ 功能特点

- **多 Agent 并行协作**：产品信息、能力对比、定价分析三个 Agent 并行执行，总结 Agent 汇总
- **MCP 工具集成**：通过 `langchain-mcp-adapters` 的 `MultiServerMCPClient` 以 stdio 方式加载自建 MCP server 的工具
- **ReAct 智能工具选择**：每个分析 Agent 用 `create_react_agent` 框架，自主决定调用哪个工具、传什么参数
- **数据流传递**：`AgentState`（messages 累加 / data、metadata 字典合并）在节点间传递
- **Markdown 报告**：汇总 Agent 生成结构化报告并保存到 `reports/` 目录
- **执行日志系统**：每次运行生成独立日志目录，记录 Agent 状态、LLM 交互、工具调用

<div align="center">
<img src="https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/rainbow.png" width="100%">
</div>

## 🏗️ 系统架构

系统基于 LangGraph 框架，工作流如下：

```
start_node ──┬──> product_info_analyst (产品信息) ──┐
             ├──> capability_analyst   (能力对比) ──┼──> summarizer ──> END
             └──> pricing_analyst       (定价分析) ──┘
```

| 组件 | 描述 |
| --- | --- |
| **AgentState** | 自定义 TypedDict，`messages` 用 `operator.add` 累加、`data`/`metadata` 用字典合并 |
| **product_info_analyst** | 产品信息调研：定位、核心功能、目标用户、应用场景 |
| **capability_analyst** | 能力对比：技术能力、性能指标、与同类产品的差异化 |
| **pricing_analyst** | 定价分析：定价方案、性价比、成本结构 |
| **summarizer** | 综合三个维度，生成 Markdown 竞品对比报告 |
| **MCP 工具** | `scrape_page`（抓网页正文）、`search`（Tavily 搜索） |
| **工作流** | `StateGraph` 定义并行分支与收敛 |

### 场景字段映射（金融 → 竞品）

| 原（金融） | 现（竞品） |
| --- | --- |
| `company_name` | `product_name` |
| `stock_code` | 删除 |
| `fundamental_analysis` | `product_info` |
| `technical_analysis` | `capability_comparison` |
| `value_analysis` | `pricing_analysis` |

<div align="center">
<img src="https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/rainbow.png" width="100%">
</div>

## 🔧 MCP 工具

本项目通过 **client 视角**使用 MCP：Agent 是 MCP 客户端，通过 `MultiServerMCPClient` 以子进程（stdio）方式启动自建的 MCP server（`src/tools/competitor_tools_server.py`），加载其暴露的工具。

| 工具 | 说明 | 依赖 |
| --- | --- | --- |
| `scrape_page(url)` | 抓取网页正文文本（去脚本/样式/导航噪音），截断 8000 字符 | 无，requests + BeautifulSoup |
| `search(query)` | 搜索公开信息（标题 + 链接 + 摘要） | `TAVILY_API_KEY` |

> 说明：`scrape_page` 用 requests + BeautifulSoup 做轻量实现；如需绕反爬，可参考 [competitor-hunter](https://github.com/Duang777/competitor-hunter) 的 Playwright 抓取方案替换。

<div align="center">
<img src="https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/rainbow.png" width="100%">
</div>

## 🚀 使用方法

### 环境设置

1. 创建并激活 conda 环境（**必须用 Python 3.11**，`langchain==0.3.0` 对 3.13 支持不完善）：

   ```bash
   conda create -n competitor_env python=3.11 -y
   conda activate competitor_env
   pip install -r requirements.txt
   ```

2. 配置环境变量：复制 `.env.example` 为 `.env` 并填入密钥：

   ```bash
   cp .env.example .env
   ```

   ```
   OPENAI_COMPATIBLE_API_KEY=sk-你的DeepSeekKey
   OPENAI_COMPATIBLE_BASE_URL=https://api.deepseek.com
   OPENAI_COMPATIBLE_MODEL=deepseek-chat

   # search 工具需要，可选（Tavily 有免费额度）
   TAVILY_API_KEY=tvly-你的TavilyKey
   ```

### 运行分析

#### 方式一：命令行参数模式

```bash
python src/main.py --command "对比讯飞星火"
```

#### 方式二：交互式模式

```bash
python src/main.py
```

**支持的自然语言查询示例：**

- "对比讯飞星火"
- "分析豆包大模型"
- "调研 ChatGPT 的定价"
- "帮我对比一下 Kimi 和通义千问"
- "了解一下 DeepSeek 的能力和价格"

### 输出

系统在终端打印报告保存路径，并将完整的 Markdown 报告保存到 `reports/` 目录；每次运行在 `logs/runs/` 下生成独立的执行日志（Agent 状态、LLM 交互、工具调用），模块运行日志写入 `logs/app/`。

<div align="center">
<img src="https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/rainbow.png" width="100%">
</div>

## 📁 项目结构

```
Financial-MCP-Agent/
├── logs/
│   ├── app/                 # 模块运行日志（logging_config）
│   └── runs/                # 执行轨迹日志（execution_logger，每次运行一个目录）
├── reports/                 # 生成的分析报告
├── src/
│   ├── agents/              # Agent 实现
│   │   ├── product_info_agent.py  # 产品信息调研
│   │   ├── capability_agent.py    # 能力对比分析
│   │   ├── pricing_agent.py        # 定价分析
│   │   └── summary_agent.py      # 总结
│   ├── tools/               # 工具实现
│   │   ├── mcp_client.py            # MCP 客户端（MultiServerMCPClient）
│   │   ├── mcp_config.py            # MCP server 配置
│   │   └── competitor_tools_server.py  # 竞品分析 MCP server（scrape_page / search）
│   ├── utils/               # 工具函数
│   │   ├── execution_logger.py  # 执行日志系统
│   │   ├── logging_config.py    # 日志配置
│   │   └── state_definition.py  # 状态定义
│   └── main.py              # 主程序
├── tests/                   # 测试
├── .env.example             # 环境变量示例
├── requirements.txt         # 依赖（conda + pip）
└── test_agent_with_real_tools.py  # 真实工具冒烟测试
```

<div align="center">
<img src="https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/rainbow.png" width="100%">
</div>

## ⚠️ 关于 terminal 打印的信息

```bash
Exception ignored in: <function BaseSubprocessTransport.__del__ at 0x...>
RuntimeError: Event loop is closed
```

上述 error 可以忽略，这是 Windows 下异步子进程（MCP stdio）未完全正确关闭所致，不影响系统运行。

<div align="center">
<img src="https://capsule-render.vercel.app/api?type=waving&color=gradient&customColorList=12,15,20,24&section=footer&height=100&animation=fadeIn" />
</div>
