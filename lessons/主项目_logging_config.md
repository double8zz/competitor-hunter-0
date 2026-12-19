# 主项目 · logging_config.py 详解

> 文件路径：`src/utils/logging_config.py`
> 定位：**统一日志配置**。提供 `setup_logger` 和三个图标常量，让每个模块拿到「控制台 + 文件」双通道的 logger。
> 核心概念：双 handler（StreamHandler + FileHandler）、级别分层、`propagate`。

---

## 一、这个文件是谁

多 Agent 系统里，多个模块（main、四个 Agent、MCP 客户端）都要打日志。如果各自 `logging.basicConfig`，会互相污染、重复输出。

`logging_config.py` 提供统一的 `setup_logger(name)`：按模块名建 logger，**控制台只显示 WARNING 及以上，文件记录 DEBUG 及以上**。全项目所有模块都调它初始化自己的 logger。

---

## 二、逐块讲解

### 第 1 块：三个图标常量（第 58–61 行）

```python
SUCCESS_ICON = "✓"
ERROR_ICON = "✗"
WAIT_ICON = "🔄"
```

纯装饰性常量，让终端日志可读性更强（成功打 ✓、失败打 ✗、等待打 🔄）。各模块 `from ... import SUCCESS_ICON, ERROR_ICON, WAIT_ICON` 后直接用。

### 第 2 块：`setup_logger` — 初始化（第 7–27 行）

```python
def setup_logger(name: str, log_dir: Optional[str] = None) -> logging.Logger:
    logging.getLogger().setLevel(logging.DEBUG)      # root logger 设为 DEBUG

    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)                   # 本 logger 记录 DEBUG 及以上
    logger.propagate = False                         # 不向父级传播，防止重复打印

    if logger.handlers:                              # 已配置过就复用，避免重复加 handler
        return logger
    ...
```

几个要点：

- **`logger.propagate = False`**：阻止日志向上传播到 root logger。若不设，一条日志会被 root 和自己的 handler 各打一遍，出现重复。
- **`if logger.handlers: return logger`**：`getLogger(name)` 是全局单例，同名 logger 反复调用 `setup_logger` 时，若已加过 handler 就直接返回，避免重复添加 handler 导致日志翻倍。
- `setLevel(DEBUG)`：logger 本身接受 DEBUG 及以上，至于最终打不打，由各 handler 的 level 决定。

### 第 3 块：控制台 handler（第 29–39 行）

```python
console_handler = logging.StreamHandler()
# 控制台只显示 WARNING 及以上，避免大量 INFO 日志刷屏；完整 INFO/DEBUG 仍写入日志文件
console_handler.setLevel(logging.WARNING)
formatter = logging.Formatter(
    '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S')
console_handler.setFormatter(formatter)
```

控制台 level 设 **WARNING**，意味着 INFO/DEBUG 日志只在文件里、不上终端——终端保持清爽，调试细节留在文件里；只有警告和错误会出现在控制台。

> 注意：MCP server 子进程自身的日志（`Processing request of type ...`）不走本文件的 handler，而是 FastMCP 自己配置的 stderr 日志，需要在 `competitor_tools_server.py` 里用 `FastMCP(..., log_level="WARNING")` 单独控制。

### 第 4 块：文件 handler（第 41–55 行）

```python
if log_dir is None:
    log_dir = os.path.join(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))), 'logs', 'app')
os.makedirs(log_dir, exist_ok=True)
log_file = os.path.join(log_dir, f"{name}.log")
file_handler = logging.FileHandler(log_file, encoding='utf-8')
file_handler.setLevel(logging.DEBUG)            # 文件记录 DEBUG 及以上
file_handler.setFormatter(formatter)
```

- 默认日志目录：从本文件向上三级（`src/utils/` → `src/` → 项目根）拼出 `logs/app/` 目录（与 `execution_logger` 的 `logs/runs/` 分开），`os.makedirs(exist_ok=True)` 自动创建。
- 每个模块一个日志文件，命名 `{模块名}.log`（如 `src.agents.product_info_agent.log`）。
- 文件 level 是 **DEBUG**，记录最全；控制台 level 是 **WARNING**，只显示警告和错误。

---

## 三、双通道效果对比

| 通道 | 级别 | 看到的内容 |
|------|------|-----------|
| 控制台 | WARNING+ | 警告、错误等关键问题提示 |
| 文件 | DEBUG+ | 全部细节，含调试信息 |

---

## 四、一句话总结

> `setup_logger(name)` 按模块名返回「控制台(WARNING) + 文件(DEBUG)」双通道 logger，并用 `propagate=False` 和「已配置就复用」两招避免重复输出——是全局统一的日志基础设施。
