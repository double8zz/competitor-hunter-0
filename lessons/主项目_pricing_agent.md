# 主项目 · pricing_agent.py 详解

> 文件路径：`src/agents/pricing_agent.py`
> 定位：**定价分析 Agent**（三个并行分析 Agent 之一）。用 ReAct + MCP 工具调研目标产品的定价方案、性价比、成本结构，结果写入 `data["pricing_analysis"]`。
> 核心概念：与 `product_info_agent` 完全同构的 ReAct 模式，区别仅在 prompt 与输出字段；统一通过 `run_react_agent` 执行。

---

## 一、这个文件是谁

三个分析 Agent 中负责「定价」维度的一个。同样与 `product_info_agent.py` 结构 100% 相同，几处实质差异：

| 维度 | product_info_agent | pricing_agent |
|------|-------------------|-------------|
| 分析内容 | 产品定位、功能、场景 | 定价方案、性价比、成本结构 |
| 输出字段 | `data["product_info"]` | `data["pricing_analysis"]` |
| 错误字段 | `product_info_error` | `pricing_analysis_error` |
| 完成标记 | `metadata["product_info_agent_executed"]` | `metadata["pricing_agent_executed"]` |
| 降级标记 | `metadata["product_info_agent_degraded"]` | `metadata["pricing_agent_degraded"]` |

> 完整结构讲解见 [主项目_product_info_agent.md](主项目_product_info_agent.md)。

---

## 二、差异 1：ReAct 输入 Prompt（第 130–158 行）

```python
available_tools = ", ".join(tool_names)

agent_input = f"""请调研目标产品/大模型：{product_name} 的定价情况。

当前时间：{current_time_info}
当前日期：{current_date}

当前可用工具：{available_tools}

请进行以下「定价分析」：
1. 用 search 工具搜索该产品的定价方案和价格信息（若 search 不在可用工具中则跳过）
2. 用 scrape_page 工具抓取官方定价页
3. 提取各版本/套餐的价格和包含的功能
4. 与同类产品/模型的定价进行横向对比
5. 分析性价比和成本结构（如 API 按 token 计费的价格、免费额度）
6. 输出定价分析结论

【工具调用约束（必须遵守）】
- 只能使用当前可用工具列表中的工具，不要调用列表外的工具。
- 整个调研过程工具调用总数不超过 8 次。
- 同一 URL 抓取失败或返回无价值内容时，最多换 1 个地址重试，不要反复尝试同一链接。
- 搜索无结果/工具不可用时不要重复调用同一工具；信息足够或达到调用上限时，立即基于已获取的信息输出结论并注明信息缺口。
请使用可用的 MCP 工具获取真实信息，而不是基于假设。"""
```

引导模型抓「官方定价页」，输出「各版本价格 + 横向对比 + 性价比」，并附带工具预算约束。注意第 5 点专门提到「API 按 token 计费 / 免费额度」——这是大模型产品定价分析的特色（不同于普通 SaaS 订阅制）。

## 三、差异 2：调用与结果字段

```python
run_result = await run_react_agent(
    agent, input_data,
    execution_logger=execution_logger,
    agent_name=agent_name,
)

current_data["pricing_analysis"] = final_output
```

- 与 `product_info_agent` 一样通过 `run_react_agent` 执行（`recursion_limit=40`、工具日志回调、超限降级、轨迹记录）。
- 对应场景字段映射：金融版的 `value_analysis`（估值分析）→ 竞品版的 `pricing_analysis`（定价分析）。

## 四、一句话总结

> `pricing_agent` 与 `product_info_agent` 同构，把 prompt 换成「定价分析」指令、输出字段换成 `pricing_analysis`，共用 `run_react_agent` 的执行治理逻辑——第三个并行分析维度，靠同一套 ReAct 执行框架复用实现。
