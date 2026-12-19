# 主项目 · competitor_tools_server.py 详解

> 文件路径：`src/tools/competitor_tools_server.py`
> 定位：**MCP Server（工具提供方）**。用 FastMCP 暴露两个工具 `scrape_page`（抓网页）和 `search`（搜索），供 Agent 通过 MCP 协议调用。
> 核心概念：FastMCP、`@mcp.tool()`、`load_dotenv`、`log_level`、网页抓取、Tavily 搜索 API。

---

## 一、这个文件是谁

如果说 `mcp_client.py` 是「用工具的人」，那这个文件就是「造工具的人」。它把竞品分析需要的两个能力——**抓网页正文**、**搜索公开信息**——封装成两个标准 MCP 工具，通过 stdio 对外提供。

它是改造的核心产物：原金融版的工具是第三方 A 股 server（`a-share-mcp-v2`），本项目换成了自己写的这个 server。抓取思路复用 competitor-hunter 的「抓网页 → 清洗成文本 →（上层 LLM 结构化提取）」，但用轻量的 `requests + BeautifulSoup` 实现，避免额外装 Playwright。

```
Agent (ReAct)  ──MCP 调用──>  scrape_page(url)   → 网页正文文本
                             search(query)       → 搜索结果摘要
```

---

## 二、逐块讲解

### 第 1 块：导入、加载 `.env` 与 FastMCP 实例（第 23–43 行）

```python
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
```

两个关键点：

1. **server 主动读取 `.env`**：父进程的 `load_dotenv` 不影响子进程；MCP stdio 子进程默认只继承极少数系统环境变量。这里再加载一次项目根目录 `.env`，与 `mcp_config.py` 的显式 `env` 透传形成双保险，保证 `search` 能拿到 `TAVILY_API_KEY`。
2. **`log_level="WARNING"`**：FastMCP 默认 `INFO` 会把每次 `ListToolsRequest` / `CallToolRequest` 打印到 stderr（「Processing request of type ...」），控制台非常吵；调到 WARNING 后这些协议 INFO 日志被隐藏，但警告/错误仍保留。
3. `FastMCP`：MCP 官方 Python SDK 提供的高层封装，用装饰器 `@mcp.tool()` 就能把一个普通函数变成 MCP 工具，自动生成工具 schema（参数类型、描述）。

### 第 2 块：`scrape_page` 工具（第 47–73 行）

```python
@mcp.tool()
def scrape_page(url: str) -> str:
    """抓取指定网页的正文文本，用于提取产品定位、核心功能、定价等信息。..."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/120.0 Safari/537.36"
    }
    resp = requests.get(url, headers=headers, timeout=20)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding     # 处理中文编码

    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
        tag.decompose()                        # 去掉噪音标签

    text = soup.get_text(separator="\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text)     # 压缩多余空行
    return text[:8000]
```

逐行要点：

1. **`@mcp.tool()`**：把 `scrape_page` 注册为 MCP 工具。函数的 docstring 会成为工具描述，`url: str` 类型注解会成为参数 schema——LLM 就是靠这两样理解「这个工具干嘛、怎么传参」。
2. **`User-Agent` 请求头**：伪装成浏览器，很多网站会拒绝没有 UA 的请求（简易反爬第一步）。
3. **`timeout=20`**：20 秒超时，防止抓取卡死拖垮整个 Agent。
4. **`resp.raise_for_status()`**：非 2xx 状态码直接抛异常（404/500 等），让上层知道抓取失败。
5. **`resp.encoding = resp.apparent_encoding`**：中文网页编码常不标准（GBK/UTF-8 混用），用 `apparent_encoding` 自动探测，避免中文乱码。
6. **`tag.decompose()`**：把 script/style/nav/footer/header/aside 这些「噪音标签」整块移除——正文提取前先清掉脚本、样式、导航、页脚，否则抓回来一堆无关文字。
7. **`get_text(separator="\n", strip=True)`**：提取纯文本，按换行分隔、去除首尾空白。
8. **`re.sub(r"\n{3,}", "\n\n", text)`**：把连续 3 个以上换行压成 2 个，去掉提取产生的空行。
9. **`return text[:8000]`**：截断到 8000 字符，防止超长网页撑爆 LLM 上下文。

### 第 3 块：`search` 工具（第 76–106 行）

```python
@mcp.tool()
def search(query: str) -> str:
    """搜索竞品或大模型产品的公开信息（Tavily，需配置 TAVILY_API_KEY）。..."""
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
```

要点：

- **`os.getenv("TAVILY_API_KEY")`**：从环境变量读 key，没配就返回友好提示（**不抛异常**，让 Agent 能拿到可读信息继续降级）；同时 `mcp_client` 在无 key 时也会直接把 `search` 从工具列表移除，避免模型反复重试。
- **Tavily**：面向 LLM 的搜索 API，返回已提取好的「标题 + 链接 + 摘要」，比抓搜索引擎 HTML 再解析省事得多。
- **`max_results: 5`**：限制 5 条，控制返回长度。
- **返回格式**：拼成「标题 / 链接 / 摘要」的纯文本，方便 LLM 直接阅读理解。

### 第 4 块：stdio 入口（第 108–110 行）

```python
if __name__ == "__main__":
    # stdio 传输，供 MultiServerMCPClient 启动调用
    mcp.run()
```

`mcp.run()` 以 stdio 传输启动 server，等待 client 通过标准输入/输出发 JSON-RPC 请求。这就是 `mcp_config.py` 里 `"command": sys.executable` + `"args": [本文件]` 所启动的进程。

---

## 三、工具设计要点（面试可讲）

1. **docstring 就是工具说明书**：LLM 靠它决定何时调用、传什么参数，所以描述要写清「什么时候用、参数是什么、返回什么」。
2. **返回纯文本而非复杂结构**：两个工具都返回 `str`，因为下游是 LLM，纯文本最易读。
3. **失败要友好降级**：`search` 没 key 时返回提示文本而非抛异常，避免 Agent 因一次工具失败而整体崩溃。
4. **子进程环境要显式处理**：MCP stdio 子进程不继承父进程全部环境变量，密钥类配置需在 server 侧加载 `.env` 或由 `mcp_config` 的 `env` 显式透传。

---

## 四、一句话总结

> `competitor_tools_server.py` 用 FastMCP 把「抓网页（requests+BeautifulSoup 清洗）」和「搜索（Tavily）」两个能力封装成标准 MCP 工具，通过 stdio 对外提供；它自行从 `.env` 加载 `TAVILY_API_KEY` 并把日志级别设为 WARNING 隐藏协议 INFO 刷屏——是「Agent 通过 MCP 调工具」里「工具提供方」这一半。
