# -*- coding: utf-8 -*-
"""addition/04 AutoGPT 式自主智能体。纯标准库，可运行。"""
from nb_builder import Notebook

nb = Notebook(title="AutoGPT：从一个目标到自主完成——自治智能体的解剖")

nb.md(r"""
> `addition/` 第 4 课。AutoGPT 在 2023 年引爆了"自治 agent"的概念：你只给一个**目标**，
> 它自己拆任务、自己调工具、自己循环，直到完成。这一课我们把 AutoGPT 的内核**从零搭一遍**，
> 它其实就是前三课（ReAct 循环 + 工具调用 + 记忆）的组合，再加上**任务规划**和**自我反思**。
""")

nb.md(r"""
## 0. AutoGPT 的解剖

和"你问一句它答一句"的 ReAct 不同，AutoGPT 是**目标驱动 (goal-driven)** 的：

```
给定一个大目标
  │
  ├─ 规划 (Plan)：把目标拆成一串子任务
  │
  └─ 循环：
       取出下一个任务 ──> 思考用什么工具 ──> 执行 ──> 把结果存入记忆
            ──> 反思(Reflect)：完成了吗？需要新增/调整任务吗？
            ──> 直到任务清单空了 / 达到目标 / 触及预算上限
```

它的四大部件：
1. **目标 & 任务队列**：要做什么。
2. **工具**：能做什么（上网、写文件、执行代码……）。
3. **记忆**：记住做过什么、得到了什么。
4. **反思/批判**：自我检查，决定下一步——这是"自治"的灵魂，也是最容易出问题的地方。

学习目标：搭一个能跑的 mini-AutoGPT，并**亲眼看到它著名的失败模式**（兜圈子、卡住、烧钱）。
""")

nb.code(
    "import re\n"
    "from collections import deque\n"
    "print('开始。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. 工具箱

给自治 agent 几个工具。为了能本地跑，全是 mock，但调用方式和真实一致。
""")

nb.code(
    "WORKSPACE = {}   # 模拟一个文件系统（agent 的工作区）\n"
    "\n"
    "def tool_search(q):\n"
    "    kb = {'多智能体框架': 'LangGraph, AutoGen, MetaGPT, CrewAI',\n"
    "          'python 测试库': 'pytest, unittest'}\n"
    "    return kb.get(q.strip(), '未找到')\n"
    "def tool_write_file(arg):\n"
    "    # 格式: 文件名|内容\n"
    "    name, _, content = arg.partition('|')\n"
    "    WORKSPACE[name.strip()] = content\n"
    "    return f'已写入 {name.strip()} ({len(content)} 字符)'\n"
    "def tool_read_file(name):\n"
    "    return WORKSPACE.get(name.strip(), '(文件不存在)')\n"
    "def tool_finish(reason):\n"
    "    return f'FINISH:{reason}'\n"
    "\n"
    "TOOLS = {'search': tool_search, 'write_file': tool_write_file,\n"
    "         'read_file': tool_read_file, 'finish': tool_finish}\n"
    "print('工具:', list(TOOLS))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. 规划器：把目标拆成任务队列

AutoGPT 先让模型把大目标拆成有序子任务。我们用一个 MockLLM 模拟规划。
""")

nb.code(
    "class MockPlannerLLM:\n"
    "    def plan(self, goal):\n"
    "        # 真实模型会理解目标自由拆解；这里针对演示目标返回固定计划\n"
    "        return [\n"
    "            '搜索有哪些多智能体框架',\n"
    "            '把框架列表写入 frameworks.md',\n"
    "            '检查 frameworks.md 内容是否正确',\n"
    "        ]\n"
    "\n"
    "GOAL = '调研多智能体框架并整理成一个文件'\n"
    "tasks = MockPlannerLLM().plan(GOAL)\n"
    "print('目标:', GOAL)\n"
    "print('拆解出的任务队列:')\n"
    "for i, t in enumerate(tasks, 1):\n"
    "    print(f'  {i}. {t}')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. 执行器：每个任务决定用哪个工具（ReAct 风格）

对队列里的每个任务，agent 思考该调用哪个工具。这就是第 1、2 课学的东西。
""")

nb.code(
    "class MockExecutorLLM:\n"
    "    def act(self, task):\n"
    "        # 根据任务内容决定工具调用（真实模型靠语义；这里靠关键词）\n"
    "        if '搜索' in task:\n"
    "            return ('search', '多智能体框架')\n"
    "        if '写入' in task:\n"
    "            content = TOOLS['search']('多智能体框架')   # 用上一步的知识\n"
    "            return ('write_file', f'frameworks.md|常见多智能体框架: {content}')\n"
    "        if '检查' in task:\n"
    "            return ('read_file', 'frameworks.md')\n"
    "        return ('finish', '任务无法识别')\n"
    "\n"
    "ex = MockExecutorLLM()\n"
    "print(ex.act('搜索有哪些多智能体框架'))\n"
    "print(ex.act('把框架列表写入 frameworks.md'))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. 组装 AutoGPT 主循环（含预算上限 + 反思）

把规划、执行、记忆、反思串成主循环。**关键的安全阀**：最大步数 / 预算上限——
没有它，自治 agent 可能永远跑下去烧钱。
""")

nb.code(
    "class MiniAutoGPT:\n"
    "    def __init__(self, max_steps=10, budget=2.0, cost_per_step=0.2):\n"
    "        self.planner = MockPlannerLLM()\n"
    "        self.executor = MockExecutorLLM()\n"
    "        self.memory = []          # 记住做过的每一步\n"
    "        self.max_steps = max_steps\n"
    "        self.budget = budget\n"
    "        self.cost_per_step = cost_per_step\n"
    "    def run(self, goal):\n"
    "        tasks = deque(self.planner.plan(goal))\n"
    "        cost = 0.0\n"
    "        for step in range(1, self.max_steps + 1):\n"
    "            if not tasks:\n"
    "                print('✅ 任务队列已清空，目标完成。'); break\n"
    "            cost += self.cost_per_step\n"
    "            if cost > self.budget:\n"
    "                print(f'⛔ 触及预算上限 ${self.budget}，停止。'); break\n"
    "            task = tasks.popleft()\n"
    "            tool, arg = self.executor.act(task)\n"
    "            result = TOOLS[tool](arg)\n"
    "            self.memory.append({'task': task, 'tool': tool, 'result': result})\n"
    "            print(f'[步{step}] 任务: {task}')\n"
    "            print(f'        调用 {tool} -> {result}')\n"
    "            if result.startswith('FINISH:'):\n"
    "                print('🏁 agent 主动结束。'); break\n"
    "            # 反思：这里可以新增任务（真实 AutoGPT 的自我批判）\n"
    "        print(f'\\n总成本 ≈ ${cost:.1f}，记忆里共 {len(self.memory)} 条记录')\n"
    "\n"
    "WORKSPACE.clear()\n"
    "MiniAutoGPT().run(GOAL)\n"
    "print('\\n工作区最终文件:', dict(WORKSPACE))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 5. 亲眼看看 AutoGPT 的"翻车"：兜圈子

AutoGPT 最有名的问题就是**陷入循环**：反思后不断给自己加重复的任务，永远停不下来。
下面故意造一个"会自我繁殖任务"的执行器，看预算上限怎么救了我们。
""")

nb.code(
    "class LoopyExecutor:\n"
    "    def act(self, task):\n"
    "        return ('search', '多智能体框架')   # 永远在搜，从不收敛\n"
    "\n"
    "class LoopyAutoGPT(MiniAutoGPT):\n"
    "    def run(self, goal):\n"
    "        tasks = deque(['不断研究'])\n"
    "        cost = 0.0\n"
    "        for step in range(1, self.max_steps + 1):\n"
    "            cost += self.cost_per_step\n"
    "            if cost > self.budget:\n"
    "                print(f'⛔ 预算上限 ${self.budget} 触发，强行停止——否则会无限烧钱。'); break\n"
    "            tool, arg = LoopyExecutor().act('不断研究')\n"
    "            TOOLS[tool](arg)\n"
    "            tasks.append('继续研究')   # 反思阶段不断给自己加任务 -> 兜圈子\n"
    "            print(f'[步{step}] 又搜了一次……队列长度={len(tasks)}（在兜圈子）')\n"
    "\n"
    "LoopyAutoGPT(max_steps=20, budget=1.0).run(GOAL)\n"
    "print('\\n教训：自治 agent 必须有硬性的预算/步数/时间上限，否则会失控。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 6. AutoGPT 教给我们的工程经验

| AutoGPT 的问题 | 生产 agent 的对策 |
|---|---|
| 陷入循环、不收敛 | 硬性上限（步数/预算/时间）+ 检测重复行动 |
| 任务拆得太天真 | 更强的规划模型 + 人在环 (human-in-the-loop) 审核计划 |
| 烧钱（每步都调贵模型） | 分级模型（便宜模型做简单步）+ 成本核算 |
| 记忆膨胀、上下文爆炸 | 向量检索 + 总结压缩（见第 3 课） |
| 行动不可控/有风险 | 工具权限、沙箱执行（见后续沙箱课）、危险操作需审批 |

**核心结论**：AutoGPT 证明了"全自治"很诱人但很脆弱。2026 年的主流是**有边界的自治**——
agent 自己干活，但有预算、有权限、有验证、有时人来把关。前面五个 capstone 教程里的
"预算闸门、审查员、人工审批、CVSS、验证门"，都是为了解决 AutoGPT 暴露出的这些问题。

## 7. 动手练习

1. 给 `MiniAutoGPT` 加**真正的反思**：每步后用一个 `ReflectLLM` 判断"目标是否达成"，达成就提前停。
2. 加**重复检测**：如果连续 3 步调用了相同的 (tool, arg)，自动判定卡住并停止。
3. 加**分级模型**：规划用"贵模型"、执行用"便宜模型"，分别记不同的 cost。
4. 把三个 MockLLM 换成真实 Claude API，给它一个真实目标（比如"整理我的待办"），观察它的真实行为。
""")

nb.save("addition/04_autogpt.ipynb")
