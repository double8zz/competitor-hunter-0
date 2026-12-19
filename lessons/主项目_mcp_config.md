# 主项目 · mcp_config.py 详解

> 文件路径：`src/tools/mcp_config.py`
> 定位：**MCP server 连接配置**。告诉 `MultiServerMCPClient` 用哪个解释器、什么环境、以什么传输方式启动哪个 MCP server。
> 核心概念：MCP 的 stdio 传输、`MultiServerMCPClient` 的 server 配置结构、MCP stdio 子进程的环境变量继承规则。

---

## 一、这个文件是谁

MCP（Model Context Protocol）里，Agent 是 **client**，工具是 **server**。client 要连 server，需要知道：**启动命令、参数、传输协议、工作目录，以及子进程环境变量**。

`mcp_config.py` 负责构造配置字典 `SERVER_CONFIGS`，被 `mcp_client.py` 导入后直接传给 `MultiServerMCPClient`。当前实现还解决了一个常见的踩坑点：**父进程 `.env` 里的 `TAVILY_API_KEY` 无法自动被子进程读到**。

---

## 二、逐块讲解

### 第 1 块：模块说明与加载 `.env`（第 1–25 行）

```python
"""
MCP 服务器配置模块
...
- transport 用 stdio：MultiServerMCPClient 会以子进程方式启动该 server，
  并通过 JSON-RPC 加载它暴露的工具（scrape_page / search）。

【修复说明：TAVILY_API_KEY 透传】
MCP 的 stdio 客户端默认不会把父进程全部环境变量传给子进程（只继承
PATH/SYSTEMROOT 等白名单变量，见 mcp.client.stdio.get_default_environment）。
因此这里显式构造子进程环境，把搜索工具需要的 TAVILY_API_KEY 透传过去；
同时 server 端也会自行加载项目根目录 .env，形成双保险。
"""
import os
import sys
from pathlib import Path
from dotenv import load_dotenv

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_ENV_FILE = _PROJECT_ROOT / ".env"
if _ENV_FILE.exists():
    load_dotenv(dotenv_path=_ENV_FILE, override=False)
```

- 这份注释本身就是「client 视角」的说明：client 通过 MCP 协议去调工具，而不是把 Agent 封装成 server——面试要讲清的关键点。
- `Path(__file__).resolve().parents[2]` 从 `src/tools/mcp_config.py` 向上两级拿到项目根目录，再加载根目录 `.env`。
- `override=False`：系统环境变量优先于 `.env`，便于部署时覆盖。

### 第 2 块：构造子进程环境（第 27–47 行）

```python
# 子进程运行所需的基础系统变量（MCP stdio 默认白名单的子集）
_PASSTHROUGH_ENV_VARS = (
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC",
    "HOMEDRIVE", "HOMEPATH", "USERPROFILE", "USERNAME",
    "APPDATA", "LOCALAPPDATA", "TEMP", "TMP",
    "PROCESSOR_ARCHITECTURE",
    # 代理 / 证书相关：国内网络访问 Tavily 常见依赖，避免子进程丢失代理设置
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "all_proxy", "no_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
)


def _build_child_env():
    """构造 MCP server 子进程环境：基础系统变量 + 工具所需业务密钥。"""
    env = {k: os.environ[k] for k in _PASSTHROUGH_ENV_VARS if k in os.environ}
    env["PYTHONIOENCODING"] = "utf-8"
    tavily_key = os.getenv("TAVILY_API_KEY")
    if tavily_key:
        env["TAVILY_API_KEY"] = tavily_key
    return env
```

为什么要自己构造环境？MCP SDK 的 `stdio_client` 在未显式传入 `env` 时只传 `get_default_environment()` 的白名单（`PATH`、`SYSTEMROOT` 等），**`TAVILY_API_KEY` 不在其中**，会导致 server 里 `os.getenv("TAVILY_API_KEY")` 永远为 `None`、`search` 工具一直报「未配置」。

### 第 3 块：`SERVER_CONFIGS`（第 50–63 行）

```python
SERVER_CONFIGS = {
    "competitor_tools": {
        # 用当前主程序所在的解释器启动 server：避免 PATH 里的 python 指向
        # 别的环境（如 base 3.13 缺少依赖）导致 server 启动失败
        "command": sys.executable,
        "args": [
            os.path.join(os.path.dirname(__file__), "competitor_tools_server.py")
        ],
        "transport": "stdio",
        "cwd": str(_PROJECT_ROOT),
        "env": _build_child_env(),
    }
}
```

结构拆解：

| 键 | 值 | 含义 |
|----|----|----|
| 外层键 `"competitor_tools"` | 一个 server 配置 | 给这个 server 起的名字（日志里会显示） |
| `"command"` | `sys.executable` | 用主程序同一个 Python 解释器启动 server，避免 PATH 解析到错误环境 |
| `"args"` | `[server 脚本绝对路径]` | 传给解释器的参数，即运行 `<python> competitor_tools_server.py` |
| `"transport"` | `"stdio"` | 传输方式：通过**标准输入输出** + JSON-RPC 通信 |
| `"cwd"` | `str(_PROJECT_ROOT)` | 子进程工作目录固定为项目根目录，便于读取 `.env` 与相对路径一致 |
| `"env"` | `_build_child_env()` | 透传系统变量 + 代理配置 + `TAVILY_API_KEY` |

**关键细节**：

- `os.path.dirname(__file__)` 取本文件所在目录（`src/tools/`），再拼 `competitor_tools_server.py` 得到**绝对路径**——不管从哪个目录启动主程序，都能正确找到 server 脚本。
- `"command": sys.executable` 而非 `"python"` 或 `"uv"`：原金融版用 `uv run --directory ...` 启动第三方 server；现在 server 在本项目里，用主程序解释器最稳，不依赖 shell 的 PATH 或 conda 激活状态。

---

## 三、stdio 传输原理

`"transport": "stdio"` 意味着：`MultiServerMCPClient` 会 `subprocess` 起一个子进程跑 `competitor_tools_server.py`，然后通过**子进程的标准输入/输出**用 JSON-RPC 协议收发消息。

```
MultiServerMCPClient
    │  fork 子进程（command=sys.executable, env=_build_child_env, cwd=项目根）
    ▼
competitor_tools_server.py   ← 启动 FastMCP server
    │  stdout: JSON-RPC 响应
    │  stdin:  JSON-RPC 请求
    ▼
加载到 scrape_page / search 两个工具
```

> MCP 另一种常见传输是 **SSE**（Server-Sent Events，走 HTTP），适合远程 server；stdio 适合**本地子进程**场景，本项目正是后者。

---

## 四、一句话总结

> `SERVER_CONFIGS` 告诉 MCP 客户端：用 `sys.executable` 以 stdio 方式、在项目根目录、带着透传的 `TAVILY_API_KEY` 和代理环境启动本项目的 `competitor_tools_server.py`，从而加载它暴露的 `scrape_page` / `search` 两个工具——是「Agent 通过 MCP 调工具」这一 client 视角的配置落点。
