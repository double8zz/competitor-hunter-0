# 主项目 · execution_logger.py 详解

> 文件路径：`src/utils/execution_logger.py`
> 定位：**执行日志系统（可观测性）**。为每次运行创建独立日志目录，记录每个 Agent 的开始/结束、LLM 交互、工具调用、最终报告。
> 核心概念：可观测性、每次运行独立目录、JSON 落盘、全局单例。

---

## 一、这个文件是谁

Agent 系统的痛点：**行为不可控**——工具调用会失败、任务拆解会不合理、提取字段会错。要调试和评测，就必须记录「过程」：每个 Agent 输入了什么、LLM 怎么交互、用了哪些工具、耗时多少。

`execution_logger.py` 就是这套可观测性基础设施。每次运行生成一个独立目录（`logs/runs/<execution_id>/`），把全程轨迹落成 JSON 文件。这也是背景文档里「Agent 评测看过程（轨迹、工具调用）」的落地。

---

## 二、逐块讲解

### 第 1 块：`__init__` — 创建执行目录（第 17–50 行）

```python
class ExecutionLogger:
    # 默认 <项目根>/logs/runs
    def __init__(self, base_log_dir: str = str(_DEFAULT_BASE_LOG_DIR)):
        self.execution_id = self._generate_execution_id()
        self.execution_dir = self._create_execution_dir()
        self.start_time = time.time()
        self._log_execution_start()

def _generate_execution_id(self):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    unique_id = str(uuid.uuid4())[:8]
    return f"{timestamp}_{unique_id}"

def _create_execution_dir(self):
    execution_dir = self.base_log_dir / self.execution_id
    execution_dir.mkdir(parents=True, exist_ok=True)
    (execution_dir / "agents").mkdir(exist_ok=True)
    (execution_dir / "llm_interactions").mkdir(exist_ok=True)
    (execution_dir / "tools").mkdir(exist_ok=True)
    (execution_dir / "reports").mkdir(exist_ok=True)
    return execution_dir
```

- **execution_id** = 时间戳 + 8 位 uuid，保证每次运行目录唯一、可追溯。
- 目录结构分四类：`agents/`（Agent 状态）、`llm_interactions/`（LLM 交互）、`tools/`（工具调用）、`reports/`（最终报告）。
- `_log_execution_start` 记录启动信息（Python 版本、工作目录、环境变量脱敏）到 `execution_info.json`。

### 第 2 块：Agent 生命周期日志（第 70–104 行）

```python
def log_agent_start(self, agent_name, input_data): ...   # 写入 agents/<name>_execution.json
def log_agent_complete(self, agent_name, output_data, execution_time, success, error): ...
```

- `log_agent_start`：Agent 开始时记录输入数据、状态 `started`。
- `log_agent_complete`：Agent 结束时**读取之前写的 start 文件，更新**完成信息（耗时、输出、成功/失败）——一个 Agent 一个 JSON，start + complete 合在同一文件，能看到完整生命周期。

### 第 3 块：LLM 交互日志（第 106–145 行）

```python
def log_llm_interaction(self, agent_name, interaction_type, input_messages,
                        output_content, model_config, execution_time,
                        token_usage=None, trajectory=None):
    interaction_id = str(uuid.uuid4())[:8]
    interaction_log = {
        "interaction_id": interaction_id,
        "agent_name": agent_name,
        "interaction_type": interaction_type,   # react_agent / summary_generation
        "model_config": model_config,
        "input": {"messages": input_messages, ...},
        "output": {"content": output_content, ...},
        "performance": {"execution_time_seconds": execution_time, ...},
    }
    if trajectory is not None:
        interaction_log["react_trajectory"] = trajectory
    # 存 JSON + 同时存一份纯文本 .txt 方便直接查看
```

记录**每次 LLM 调用的完整进出**：输入消息、输出内容、模型配置、耗时。新增可选参数 `trajectory`：三个 ReAct Agent 会把 `react_runner` 序列化后的中间消息（思考、`tool_calls`、工具结果）一并落盘为 `react_trajectory`——**即使 ReAct 执行失败或被降级，也有轨迹可复盘**。同时存一份 `.txt` 纯文本版，方便人直接打开看（不用解析 JSON）。

### 第 4 块：工具调用 + 最终报告（第 147–182 行）

```python
def log_tool_usage(self, agent_name, tool_name, tool_input, tool_output, ...):
    # 追加到 tools/<agent>_tools.jsonl（每行一条 JSON）
    self._append_jsonl(tool_log, tools_file)

def log_final_report(self, report_content, report_path):
    # 存 reports/final_report_info.json + reports/final_report.md
```

- 工具调用用 **JSONL**（每行一条 JSON）追加，适合「流式」追加多条记录。
- 工具调用日志由 `src/utils/react_runner.py` 的 `ToolUsageLoggingCallback` 通过 LangChain 回调自动触发（`on_tool_start/end/error`），Agent 本身不需要手动调用。
- 最终报告落两份：`final_report_info.json`（元信息）+ `final_report.md`（报告副本）。

### 第 5 块：`finalize_execution` — 生成摘要（第 187–259 行）

```python
def finalize_execution(self, success, error):
    ...
    summary = self._generate_execution_summary()   # 统计执行的 Agent、LLM 次数、工具次数
    self._generate_readable_summary(execution_info) # 生成 EXECUTION_SUMMARY.md
```

结束时统计「执行了几个 Agent、几次 LLM 交互、几次工具调用」，生成一份可读的 `EXECUTION_SUMMARY.md`——一眼看到本次运行全貌。

> `main.py` 现在会根据上游各模块的 `*_error` 字段计算 `failed_agents` 与 `workflow_success` 传入 `finalize_execution_logger`，所以顶层摘要会真实反映「部分分析模块失败」，同时也会调用 `log_agent_complete("main", ...)` 记录 main 节点状态。

### 第 6 块：全局单例管理（第 330–352 行）

```python
_execution_logger = None

def get_execution_logger():      # 拿单例，没有就建
def initialize_execution_logger(...):  # 显式初始化（main.py 开头调用）
def finalize_execution_logger(...):    # 收尾 + 置 None（main.py 结尾调用）
```

模块级全局变量 + 三个访问函数。`main.py` 流程：开头 `initialize_execution_logger(os.path.join(_PROJECT_ROOT, "logs", "runs"))`（绝对路径，避免从 `src/` 启动时落到 `src/logs/`）→ 各 Agent 用 `get_execution_logger()` 拿同一个实例 → 结尾 `finalize_execution_logger()`。

---

## 三、目录结构示意

```
logs/runs/
└── 20261214_173000_ab12cd34/          ← 一次运行
    ├── execution_info.json            ← 启动信息 + 摘要
    ├── EXECUTION_SUMMARY.md           ← 可读摘要
    ├── agents/
    │   ├── product_info_agent_execution.json
    │   └── ...
    ├── llm_interactions/
    │   ├── product_info_agent_react_agent_xx.json / .txt
    │   └── ...
    ├── tools/
    │   └── *.jsonl
    └── reports/
        ├── final_report_info.json
        └── final_report.md
```

---

## 四、一句话总结

> `ExecutionLogger` 为每次运行创建独立目录，分四类记录 Agent 生命周期、LLM 交互、工具调用、最终报告，收尾时生成摘要——把「Agent 的黑盒行为」变成可回溯的轨迹，是可观测性/评测的基础设施。
