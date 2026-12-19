"""
MCP 服务器配置模块
=================
【改造说明】
- 原配置连接 A股数据服务器 a-share-mcp-v2，本项目替换为「竞品分析工具」服务器
  competitor_tools（即本目录下的 competitor_tools_server.py）。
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


# 服务器配置，用于初始化 MCP 客户端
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
