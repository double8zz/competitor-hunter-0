# 主项目 · capability_agent.py 详解

> 文件路径：`src/agents/capability_agent.py`
> 定位：**能力对比 Agent**（三个并行分析 Agent 之一）。用 ReAct + MCP 工具对比目标产品的技术能力、性能指标、差异化特点，结果写入 `data["capability_comparison"]`。
> 核心概念：与 `product_info_agent` 完全同构的 ReAct 模式，区别仅在 prompt 与输出字段；统一通过 `run_react_agent` 执行。

---

## 一、这个文件是谁

三个分析 Agent 中负责「能力对比」维度的一个。它和 `product_info_agent.py` **结构 100% 相同**（复制状态 → 校验 → `create_react_agent` → `run_react_agent` → 写回状态），只有几处实质差异：

| 维度 | product_info_agent | capability_agent |
|------|-------------------|-----------------|
| 分析内容 | 产品定位、功能、场景 | 技术能力、性能指标、差异化 |
| 输出字段 | `data["product_info"]` | `data["capability_comparison"]` |
| 错误字段 | `product_info_error` | `capability_comparison_error` |
| 完成标记 | `metadata["product_info_agent_executed"]` | `metadata["capability_agent_executed"]` |
| 降级标记 | `metadata["product_info_agent_degraded"]` | `metadata["capability_agent_degraded"]` |

> 完整结构讲解见 [主项目_product_info_agent.md](主项目_product_info_agent.md)，本文件只讲差异部分。

---

## 二、差异 1：ReAct 输入 Prompt（第 112–140 行）

```python
available_tools = ", ".join(tool_names)

agent_input = f"""请对比分析目标产品/大模型：{product_name} 的能力特点。

当前时间：{current_time_info}
当前日期：{current_date}

当前可用工具：{available_tools}

请进行以下「能力对比」分析：
1. 用 search 工具搜索该产品的技术能力、性能指标、评测结果（若 search 不在可用工具中则跳过）
2. 用 scrape_page 工具抓取官方技术文档或第三方评测文章
3. 梳理核心技术能力（如模型参数、上下文长度、多模态、推理能力等）
4. 与其他同类产品/模型进行横向对比
5. 识别优势、劣势和差异化特点
6. 输出能力评估结论

【工具调用约束（必须遵守）】
- 只能使用当前可用工具列表中的工具，不要调用列表外的工具。
- 整个调研过程工具调用总数不超过 8 次。
- 同一 URL 抓取失败或返回无价值内容时，最多换 1 个地址重试，不要反复尝试同一链接。
- 搜索无结果/工具不可用时不要重复调用同一工具；信息足够或达到调用上限时，立即基于已获取的信息输出结论并注明信息缺口。
请使用可用的 MCP 工具获取真实信息，而不是基于假设。"""
```

Prompt 是三个 Agent 的**唯一业务差异来源**：同样两个工具（search / scrape_page），不同的指令让模型产出不同的分析。这里引导模型抓「技术文档 / 评测文章」，输出「能力评估 + 横向对比」，同时带上与其它 Agent 相同的工具预算约束。

## 三、差异 2：调用与结果字段

```python
run_result = await run_react_agent(
    agent, input_data,
    execution_logger=execution_logger,
    agent_name=agent_name,
)

current_data["capability_comparison"] = final_output
```

- 与 `product_info_agent` 一样通过 `run_react_agent` 执行（`recursion_limit=40`、工具日志回调、超限降级、轨迹记录）。
- 对应场景字段映射：金融版的 `technical_analysis`（技术面分析）→ 竞品版的 `capability_comparison`（能力对比）。

## 四、一句话总结

> `capability_agent` 与 `product_info_agent` 是同构的 ReAct Agent，只是把 prompt 换成「能力对比」指令、输出字段换成 `capability_comparison`，并共用 `run_react_agent` 的执行治理逻辑——体现了「一套执行框架 + 不同 Prompt/字段」复用多个分析维度的设计。
