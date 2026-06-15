# addition/ —— 学习 Agent 必备的概念与框架教程

这一系列是**入门到进阶**的 agent 学习路径：从"什么是 agent 的核心循环"一路到主流框架。
和上层目录的 5 个 capstone 一样，全部是**中文讲解、纯 Python 标准库、可逐格运行**（无需 GPU / API key / 联网）。
讲解力求**通俗易懂**，Python 基础一般也能跟上。

## 建议学习顺序

| # | 文件 | 主题 | 一句话 |
|---|---|---|---|
| 01 | `01_react_pattern.ipynb` | **ReAct 模式** | 一切 agent 的地基：思考→行动→观察 循环 |
| 02 | `02_tool_calling.ipynb` | **工具调用** | 现代模型用 JSON Schema 结构化地调用工具 |
| 03 | `03_agent_memory.ipynb` | **记忆系统** | 短期记忆、长期记忆、向量语义检索 |
| 04 | `04_autogpt.ipynb` | **AutoGPT 自治智能体** | 给一个目标，自己拆任务、循环执行（含著名翻车演示）|
| 05 | `05_langgraph.ipynb` | **LangGraph** | 用"状态图"编排有分支、有环的复杂流程 |
| 06 | `06_autogen.ipynb` | **AutoGen** | 让多个 agent 像开会一样对话协作 |
| 07 | `07_swe_agent.ipynb` | **SWE-agent / ACI** | 为 agent（而非人类）专门设计的代码操作界面 |
| 08 | `08_sandbox.ipynb` | **沙箱** | 安全执行 agent 生成的代码（真实拦截死循环/内存炸弹）|

## 怎么读

1. **按顺序学**：01-03 是概念地基，04-07 是把地基组装成的框架，08 是执行安全。
2. 每格代码**先读上面的中文讲解，再运行看输出**。
3. 每个 notebook 末尾都有「动手练习」，最后一题通常是"换成真实 Claude API"——这是从玩具到真 agent 的最后一步。

## 和上层 capstone 教程的关系

- 上层 `01-05` 是**完整项目**（多智能体团队、微调、安全、MCP、Issue→PR）。
- 本目录是**拆解出的基本功**：理解了这里的 ReAct / 工具 / 记忆 / 框架 / 沙箱，再回头看那些项目会轻松很多。

> 运行方式见上层目录 README：装 Jupyter Lab，或用 VS Code 打开 `.ipynb`，逐格 `Shift+Enter`。
