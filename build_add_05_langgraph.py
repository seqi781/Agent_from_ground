# -*- coding: utf-8 -*-
"""addition/05 LangGraph 思想：用状态图编排 agent。纯标准库，可运行。"""
from nb_builder import Notebook

nb = Notebook(title="LangGraph：用『状态图』编排智能体（自己实现一个迷你版）")

nb.md(r"""
> `addition/` 第 5 课。当 agent 逻辑变复杂（要分支、要循环、要多个角色协作），
> 用 if/else 手写会乱成一团。**LangGraph** 提出用**状态图 (state graph)** 来组织：
> 把每个步骤画成图上的**节点**，把流转画成**边**。这一课我们**亲手实现一个迷你 LangGraph**，
> 你就彻底懂了它的心智模型。
""")

nb.md(r"""
## 0. LangGraph 的核心概念

| 概念 | 是什么 | 类比 |
|---|---|---|
| **State（状态）** | 一个共享的字典，贯穿整个流程 | 流水线上传递的"工件" |
| **Node（节点）** | 一个函数：读状态 → 干活 → 更新状态 | 流程图里的一个方框 |
| **Edge（边）** | 节点之间的固定流转 | 箭头 |
| **Conditional Edge（条件边）** | 根据状态决定下一步去哪 | 菱形判断框 |
| **Cycle（环）** | 边可以指回去，形成循环 | "不满意就重做" |
| **END** | 特殊终点 | 流程结束 |

**为什么需要它？** ReAct 是一个写死的循环；但真实 agent 常常要"先规划，若信息不足就检索，
检索后反思，不满意就再来一轮，满意就输出"——这是一张**有分支有环的图**，用图来描述最自然。

学习目标：实现一个能跑的图引擎（节点+条件边+环），并用它搭一个"研究→反思→重试"的 agent。
""")

nb.code(
    "print('开始。我们要造一个迷你 LangGraph。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. 实现图引擎

引擎其实很简单：
- 注册一堆**节点**（函数 `state -> state`）。
- 注册**边**：普通边固定指向下一个节点；条件边给一个"路由函数"，根据状态返回下一个节点名。
- 从入口节点开始，不断执行当前节点、按边找下一个，直到到达 `END`。
""")

nb.code(
    "END = '__end__'\n"
    "\n"
    "class StateGraph:\n"
    "    def __init__(self):\n"
    "        self.nodes = {}       # name -> function(state)->state\n"
    "        self.edges = {}       # name -> 下一个节点名（普通边）\n"
    "        self.cond_edges = {}  # name -> 路由函数(state)->下一个节点名\n"
    "        self.entry = None\n"
    "    def add_node(self, name, fn):\n"
    "        self.nodes[name] = fn\n"
    "    def add_edge(self, src, dst):\n"
    "        self.edges[src] = dst\n"
    "    def add_conditional_edge(self, src, router):\n"
    "        self.cond_edges[src] = router\n"
    "    def set_entry(self, name):\n"
    "        self.entry = name\n"
    "    def run(self, state, max_steps=20, verbose=True):\n"
    "        node = self.entry\n"
    "        for _ in range(max_steps):\n"
    "            if node == END:\n"
    "                break\n"
    "            if verbose:\n"
    "                print(f'  ▶ 执行节点: {node}')\n"
    "            state = self.nodes[node](state)        # 执行节点，更新状态\n"
    "            if node in self.cond_edges:            # 条件边优先\n"
    "                node = self.cond_edges[node](state)\n"
    "            elif node in self.edges:\n"
    "                node = self.edges[node]\n"
    "            else:\n"
    "                node = END\n"
    "        return state\n"
    "\n"
    "print('图引擎就绪（约 30 行，这就是 LangGraph 的内核）。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. 定义节点：研究 → 反思 → （可能重试）→ 总结

我们搭一个 agent：它要回答一个问题，但第一次"研究"得到的信息可能不够好，
**反思**节点会判断质量，不够好就**回到研究节点再来一轮**（这就是环），够好才去**总结**。
""")

nb.code(
    "def node_research(state):\n"
    "    # 每多研究一轮，信息『质量』提高（模拟逐步收集到更多资料）\n"
    "    state['round'] = state.get('round', 0) + 1\n"
    "    state['quality'] = state['round'] * 0.4   # 第1轮0.4, 第2轮0.8...\n"
    "    state['notes'] = state.get('notes', []) + [f'第{state[\"round\"]}轮研究资料']\n"
    "    print(f'      研究第 {state[\"round\"]} 轮，信息质量={state[\"quality\"]:.1f}')\n"
    "    return state\n"
    "\n"
    "def node_reflect(state):\n"
    "    state['good_enough'] = state['quality'] >= 0.7   # 质量阈值\n"
    "    print(f'      反思：信息够好了吗？{state[\"good_enough\"]}')\n"
    "    return state\n"
    "\n"
    "def node_summarize(state):\n"
    "    state['answer'] = '综合 ' + str(len(state['notes'])) + ' 份资料得出的最终答案'\n"
    "    print('      总结成最终答案。')\n"
    "    return state\n"
    "\n"
    "print('三个节点定义完成。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. 用条件边把它们连成图

关键在 `reflect` 节点后面的**条件边**：
- 如果信息还不够好 → 回到 `research`（形成**环**，再研究一轮）
- 如果够好了 → 去 `summarize`

```
   research → reflect → (够好?) ──否──> 回到 research
                          └──是──> summarize → END
```
""")

nb.code(
    "g = StateGraph()\n"
    "g.add_node('research', node_research)\n"
    "g.add_node('reflect', node_reflect)\n"
    "g.add_node('summarize', node_summarize)\n"
    "\n"
    "g.set_entry('research')\n"
    "g.add_edge('research', 'reflect')           # 研究完一定去反思\n"
    "g.add_conditional_edge('reflect',           # 反思后看情况\n"
    "    lambda s: 'summarize' if s['good_enough'] else 'research')\n"
    "g.add_edge('summarize', END)\n"
    "\n"
    "print('开始运行状态图：')\n"
    "final = g.run({'question': '多智能体怎么协作？'})\n"
    "print('\\n最终状态:')\n"
    "print('  研究轮数:', final['round'])\n"
    "print('  答案:', final['answer'])"
)

nb.md(r"""
看到了吗？图自己"研究→反思→不够好→再研究→反思→够好→总结"地跑完了。
**你没有写一行 if/else 控制流**——流程完全由图的结构决定。这就是 LangGraph 的威力：
**把复杂的控制逻辑变成一张可读、可改、可视化的图。**
""")

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. 多角色编排：在图里跑一个"作家+评论家"

LangGraph 常用来编排**多个角色**。下面用同一个引擎搭一个"作家写 → 评论家评 → 不合格就重写"的环。
这正是前面 capstone 教程里"程序员-审查员"循环的图版本。
""")

nb.code(
    "def node_write(state):\n"
    "    state['draft_v'] = state.get('draft_v', 0) + 1\n"
    "    state['score'] = state['draft_v'] * 3   # 每改一版质量+3\n"
    "    print(f'      ✍️ 作家写出第 {state[\"draft_v\"]} 版（评分预期 {state[\"score\"]}）')\n"
    "    return state\n"
    "def node_critic(state):\n"
    "    state['pass'] = state['score'] >= 6\n"
    "    print(f'      🔍 评论家打分 {state[\"score\"]} -> {\"通过\" if state[\"pass\"] else \"打回\"}')\n"
    "    return state\n"
    "\n"
    "g2 = StateGraph()\n"
    "g2.add_node('write', node_write)\n"
    "g2.add_node('critic', node_critic)\n"
    "g2.set_entry('write')\n"
    "g2.add_edge('write', 'critic')\n"
    "g2.add_conditional_edge('critic', lambda s: END if s['pass'] else 'write')\n"
    "\n"
    "print('运行『作家-评论家』图：')\n"
    "res = g2.run({})\n"
    "print(f'\\n最终：第 {res[\"draft_v\"]} 版通过。')"
)

nb.md(r"""
## 5. LangGraph vs 手写循环 vs 其它框架

- **手写 if/else 循环**：简单逻辑够用，但分支一多就成"意大利面条"。
- **LangGraph**：逻辑 = 图结构，清晰、可视化、好维护，支持环、支持检查点(断点续跑)、支持人在环。
- **AutoGen**（下一课）：偏"多 agent 自由对话"，LangGraph 偏"明确的图流程"。两者常配合用。

> 🔑 真实 LangGraph 还提供：状态的类型定义、并行节点、持久化检查点、流式输出、human-in-the-loop 中断。
> 但**心智模型就是你刚实现的这个**：节点改状态，边决定流转，条件边和环让它能分支和循环。

## 6. 动手练习

1. 给"研究"图加一个**最大轮数保护**：研究超过 3 轮就强制去 summarize（即使质量没达标）。
2. 加一个并行：让两个研究节点 `research_web` 和 `research_db` 各自产出，再有个 `merge` 节点合并。
3. 把节点函数里的 mock 逻辑换成真实 Claude API 调用（research 节点真的让模型检索/推理）。
4. 给图加"检查点"：每个节点执行后把 state 存起来，支持从中间某步恢复运行。
""")

nb.save("addition/05_langgraph.ipynb")
