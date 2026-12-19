# 主项目 · mcp_client.py 详解

> 文件路径：`src/tools/mcp_client.py`
> 定位：**MCP 客户端（工具消费方）**。用 `MultiServerMCPClient` 加载 MCP server 暴露的工具，做线程/协程安全的缓存，并按密钥配置过滤工具，供各 Agent 复用。
> 核心概念：`MultiServerMCPClient`、`get_tools()`、模块级缓存、`asyncio.Lock` 防并发重复初始化、工具过滤。

---

## 一、这个文件是谁

三个分析 Agent 都要用工具，但如果每个 Agent 各自去启动一个 MCP server 子进程，会重复且浪费资源。

`mcp_client.py` 封装一个**带缓存和锁的 `get_mcp_tools()`**：

- 第一次调用时用 `MultiServerMCPClient` 加载工具，之后直接返回缓存，全项目共享一份工具列表；
- 用 `asyncio.Lock` 保证三个并行 Agent 同时首次调用时只初始化一次（此前会出现 3 次 `Initializing MultiServerMCPClient`）；
- 未配置 `TAVILY_API_KEY` 时自动移除 `search` 工具，避免 Agent 反复调用一个只会返回「未配置」提示文本的工具而陷入循环。

```
product_info_agent ─┐
capability_agent  ─┼──> get_mcp_tools()  ──> 加锁 + 首次加载 + 缓存，后续直接返回
pricing_agent      ─┘
```

---

## 二、逐块讲解

### 第 1 块：导入与模块级缓存变量（第 1–13 行）

```python
from langchain_mcp_adapters.client import MultiServerMCPClient
from src.utils.logging_config import setup_logger, ...
from src.tools.mcp_config import SERVER_CONFIGS
import asyncio
import json
import os

logger = setup_logger(__name__)

_mcp_client_instance = None    # 缓存的 client 实例
_mcp_tools = None              # 缓存的工具列表
_mcp_lock = None               # 懒创建的 asyncio.Lock，防止并行 Agent 并发重复初始化
```

- `MultiServerMCPClient`：来自 `langchain-mcp-adapters`，把 MCP server 的工具转成 **LangChain 可直接用的 tool**（这样 `create_react_agent` 才能把 MCP 工具绑给模型）。
- 三个模块级变量：client 实例缓存、工具列表缓存、懒创建的锁。下划线前缀表示「模块私有」。

### 第 2 块：`print_tool_details`（第 16–42 行）

```python
def print_tool_details(tools):
    """打印工具的详细信息，用于调试"""
    for i, tool in enumerate(tools, 1):
        logger.info(f"  {i}. 工具名称: {tool.name}")
        ...
        logger.info(f"     所有属性: {dir(tool)}")
```

调试辅助：把每个工具的**名称、描述、参数 schema、全部属性**打出来。输出非常长，`get_mcp_tools()` 中已将该调用注释掉（`# print_tool_details(_mcp_tools)`），仅保留工具名称列表日志，避免刷屏与日志文件膨胀。

### 第 3 块：`get_mcp_tools` — 加锁 + 加载 + 过滤 + 缓存（第 44–111 行）⭐ 核心

```python
async def get_mcp_tools():
    global _mcp_client_instance, _mcp_tools, _mcp_lock

    if _mcp_tools is not None:                 # 已缓存，直接返回
        logger.info(f"{SUCCESS_ICON} Returning cached MCP tools.")
        return _mcp_tools

    # 三个并行 Agent 会同时首次调用本函数：检查缓存 -> await get_tools()
    # 之间存在竞态，会导致重复初始化 3 个 MCP server 子进程。用锁串行化初始化。
    if _mcp_lock is None:
        _mcp_lock = asyncio.Lock()

    async with _mcp_lock:
        if _mcp_tools is not None:             # 二次检查（double-checked）
            return _mcp_tools

        try:
            _mcp_client_instance = MultiServerMCPClient(SERVER_CONFIGS)
            loaded_tools = await _mcp_client_instance.get_tools()

            if not loaded_tools:
                _mcp_tools = []
                return []

            # 未配置 TAVILY_API_KEY 时移除 search 工具，避免 Agent 反复调用
            # 一个只会返回「未配置」提示文本的工具而陷入循环。
            if not os.getenv("TAVILY_API_KEY"):
                if any(getattr(t, "name", None) == "search" for t in loaded_tools):
                    loaded_tools = [t for t in loaded_tools if getattr(t, "name", None) != "search"]
                    logger.warning(...)

            _mcp_tools = loaded_tools
            tool_names = [tool.name for tool in _mcp_tools]
            logger.info(f"工具名称列表: {tool_names}")
            # print_tool_details(_mcp_tools)   # 输出过多，已注释
            return _mcp_tools
        except Exception as e:
            logger.error(...)
            _mcp_tools = []
            return []
```

流程要点：

1. **缓存命中**：`_mcp_tools is not None` 直接返回，避免重复启动 server 子进程（性能关键）。
2. **加锁防竞态**：`if _mcp_tools is not None` 判断后到 `await get_tools()` 之间会让出事件循环，三个并行 Agent 可能同时通过第一层检查；`async with _mcp_lock` 内再做一次检查，保证只初始化一次。
3. **工具过滤**：`TAVILY_API_KEY` 未配置时把 `search` 从工具列表中剔除，从源头阻止 Agent 调一个永远只返回提示文本的工具，防止 ReAct 循环超限。
4. **降级兜底**：没工具或加载异常时都**缓存空列表并返回 `[]`**，而不是抛异常——上层 Agent 会检测空列表并优雅报错。
5. `print_tool_details` 已在主流程中注释，保留函数便于需要时手动开启调试。

> 注意 `_mcp_tools = []`（缓存空列表）而非保持 `None`：如果保持 `None`，每次调用都会重试加载，反复启动失败的子进程；缓存空列表则「失败一次，后续直接返回空」，避免雪崩。

### 第 4 块：`test_tool_call`（第 113–151 行）

```python
async def test_tool_call(tool_name, tool_args):
    tools = await get_mcp_tools()
    for tool in tools:
        if tool.name == tool_name:
            target_tool = tool
            break
    ...
    result = await target_tool.ainvoke(tool_args)
    return result
```

调试用：按名称找到某个工具并调用它。`target_tool.ainvoke(tool_args)` 是 LangChain 工具的**异步调用**方式（传参是字典，如 `{"url": "..."}`）。

### 第 5 块：`close_mcp_client_sessions`（第 153–173 行）

```python
async def close_mcp_client_sessions():
    global _mcp_client_instance, _mcp_lock
    if _mcp_client_instance:
        _mcp_client_instance = None
        _mcp_lock = None
        global _mcp_tools
        _mcp_tools = None
```

清理 client 实例与锁，允许下次重新初始化。当前实现较简单（不显式关闭子进程，依赖库管理），注释里也说明了这一点。

---

## 三、数据流（MCP client 视角）

```
get_mcp_tools()
    ↓
缓存命中? ──是──> 直接返回 _mcp_tools
    ↓ 否
获取/创建 asyncio.Lock → 加锁 → 再检查缓存
    ↓
MultiServerMCPClient(SERVER_CONFIGS)
    ↓ fork 子进程（sys.executable + 透传 env）
python competitor_tools_server.py  (FastMCP)
    ↓ JSON-RPC 握手 + list_tools
client.get_tools() → [scrape_page, search]
    ↓ 无 TAVILY_API_KEY 时移除 search
缓存到 _mcp_tools，返回
```

---

## 四、一句话总结

> `get_mcp_tools()` 用 `MultiServerMCPClient` 按 `SERVER_CONFIGS` 启动 MCP server 并加载工具，通过**加锁 + 模块级缓存**让并行 Agent 共享同一份工具列表（只初始化一次），在缺少 `TAVILY_API_KEY` 时过滤 `search`，失败时**降级返回空列表**而非崩溃——是「Agent 通过 MCP 调工具」里「工具消费方」这一半。
