"""
竞品分析工具 MCP Server（结合 competitor-hunter 的能力）
====================================================

【改造说明】
- 原 Financial-MCP-Agent 的工具是 a-share-mcp-v2（A股金融数据），
  本项目把工具替换为「竞品分析」工具，供多 Agent 通过 MCP 协议调用。
- 抓取思路复用 competitor-hunter 的 pipeline：
    抓取网页 → 清洗为文本 → （上层 Agent 用 LLM 结构化提取）
  competitor-hunter 用的是 Playwright 抓取（能绕反爬，见
  competitor_hunter/infrastructure/browser/crawler.py），
  这里先用 requests + BeautifulSoup 做轻量实现（本项目的 pyproject 已含
  这两个依赖，无需额外装 Playwright）；后续可替换为 Playwright 版本以绕反爬。

【暴露的工具】
1. scrape_page(url)  —— 抓取指定网页，返回清洗后的正文文本（核心工具，无需 API Key）
2. search(query)     —— 搜索竞品/大模型产品的公开信息（Tavily，需 TAVILY_API_KEY）

【运行方式】
- 由 MultiServerMCPClient 以 stdio 方式启动（见 mcp_config.py）
- 也可单独调试：python src/tools/competitor_tools_server.py
"""
import os
import re
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

# 【修复】MCP stdio 子进程默认只继承 PATH/SYSTEMROOT 等白名单环境变量
# （见 mcp.client.stdio.get_default_environment），不会继承 TAVILY_API_KEY；
# 此外 server 是被单独启动的进程，父进程的 load_dotenv 对它无效。
# 因此在这里主动从项目根目录 .env 加载环境变量。
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_ENV_FILE = _PROJECT_ROOT / ".env"
if _ENV_FILE.exists():
    load_dotenv(dotenv_path=_ENV_FILE, override=False)

# log_level="WARNING"：隐藏 MCP SDK 默认的 INFO 协议日志（如 Processing request of type ...），
# 保留 WARNING/ERROR 级别的重要提示；工具调用轨迹仍由上层 execution_logger 记录。
mcp = FastMCP("Competitor Tools", log_level="WARNING")


@mcp.tool()
def scrape_page(url: str) -> str:
    """抓取指定网页的正文文本，用于提取产品定位、核心功能、定价等信息。

    Args:
        url: 目标网页地址（产品介绍页 / 定价页 / 官方文档）。

    Returns:
        清洗后的正文文本（去掉脚本、样式、导航等噪音），最长截断 8000 字符。
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/120.0 Safari/537.36"
    }
    resp = requests.get(url, headers=headers, timeout=20)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding  # 处理中文编码

    soup = BeautifulSoup(resp.text, "html.parser")
    # 去掉噪音标签：脚本、样式、导航、页脚、页眉
    for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
        tag.decompose()

    text = soup.get_text(separator="\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text)  # 压缩多余空行
    return text[:8000]


@mcp.tool()
def search(query: str) -> str:
    """搜索竞品或大模型产品的公开信息（Tavily，需配置 TAVILY_API_KEY）。

    Args:
        query: 搜索关键词，例如「讯飞星火 大模型 能力 价格」。

    Returns:
        搜索结果摘要（标题 + 链接 + 内容），每条换行分隔。
    """
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        return "未配置 TAVILY_API_KEY，请先在 .env 中设置（Tavily 有免费额度）。"

    resp = requests.post(
        "https://api.tavily.com/search",
        json={"api_key": api_key, "query": query, "max_results": 5},
        timeout=20,
    )
    resp.raise_for_status()
    data = resp.json()
    results = data.get("results", [])
    if not results:
        return "无搜索结果。"

    out = []
    for r in results:
        out.append(
            f"标题: {r.get('title')}\n链接: {r.get('url')}\n摘要: {r.get('content')}\n"
        )
    return "\n".join(out)


if __name__ == "__main__":
    # stdio 传输，供 MultiServerMCPClient 启动调用
    mcp.run()
