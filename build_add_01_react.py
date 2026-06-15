# -*- coding: utf-8 -*-
"""addition/01 ReAct 模式：智能体的核心循环。纯标准库，可运行。"""
from nb_builder import Notebook

nb = Notebook(title="ReAct 模式：智能体最核心的『思考-行动-观察』循环")

nb.md(r"""
> 这是 `addition/` 系列的第 1 课，也是**理解一切 agent 的地基**。
> 学完你会明白：所谓"智能体 (agent)"，本质就是一个**让大模型边想边动手的循环**。

**为什么先学这个？** AutoGPT、LangGraph、AutoGen……所有花哨的框架，内核都是这一个循环。
吃透它，再看任何框架都是"换皮"。
""")

nb.md(r"""
## 0. 什么是 ReAct？

**ReAct = Reasoning（推理）+ Acting（行动）**。来自论文 *ReAct: Synergizing Reasoning and Acting*。

一个普通大模型只会"一口气说完答案"，它不能查资料、不能算数、说错了也不知道。
ReAct 让模型在循环里交替做三件事：

```
Thought（思考）：我现在该干什么？
Action（行动）：调用某个工具，比如 search[爱因斯坦出生年]
Observation（观察）：工具返回的结果
... 重复，直到 ...
Final Answer（最终答案）
```

把"想"和"做"交织起来，模型就能：查到自己不知道的事实、用计算器算准数字、根据中间结果调整方向。
**这就是 agent 和"聊天机器人"的本质区别。**

学习目标：
1. 看懂 Thought / Action / Observation 这个循环。
2. 亲手实现一个**真正能跑**的 ReAct 引擎（解析模型输出、调用工具、回填观察）。
3. 理解为什么"交替思考与行动"能减少幻觉、解决多步问题。
""")

nb.code(
    "import re\n"
    "print('纯标准库，开始。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. 准备工具（Tools）

工具就是 agent 能调用的"外部能力"。我们给它两个：一个**搜索**（查一个小知识库）、一个**计算器**。
真实世界里工具可以是搜索引擎、数据库、代码执行、调用别的 API——但调用方式都一样。
""")

nb.code(
    "# 一个迷你知识库，search 工具在里面查\n"
    "KB = {\n"
    "    '爱因斯坦出生年': '1879',\n"
    "    '相对论发表年': '1905',\n"
    "}\n"
    "def tool_search(query):\n"
    "    return KB.get(query.strip(), '未找到相关信息')\n"
    "\n"
    "def tool_calculator(expr):\n"
    "    # 只允许数字和基本运算符，防止执行危险代码\n"
    "    if not re.fullmatch(r'[\\d\\s+\\-*/().]+', expr):\n"
    "        return '非法表达式'\n"
    "    try:\n"
    "        return str(eval(expr))\n"
    "    except Exception as e:\n"
    "        return f'计算错误: {e}'\n"
    "\n"
    "TOOLS = {'search': tool_search, 'calculator': tool_calculator}\n"
    "print('search[爱因斯坦出生年] =>', tool_search('爱因斯坦出生年'))\n"
    "print('calculator[1905-1879] =>', tool_calculator('1905-1879'))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. 大模型怎么"说出"一个行动？

真实的大模型会按我们教它的格式输出文本，比如：

```
Thought: 我需要先查爱因斯坦的出生年。
Action: search[爱因斯坦出生年]
```

我们的引擎要**解析**这段文本，提取出"调用哪个工具、传什么参数"。
为了不花钱不联网，这里用一个**确定性的 MockLLM**：它根据当前对话脚本输出下一步。
（把它换成真实 API，引擎其它部分完全不用改。）
""")

nb.code(
    "class MockReActLLM:\n"
    "    # 针对演示问题，脚本化地一步步输出 ReAct 文本。\n"
    "    # 真实模型是『看着 scratchpad 自己生成』；这里我们按步数返回，方便讲解。\n"
    "    SCRIPT = [\n"
    "        'Thought: 我需要先查到爱因斯坦的出生年份。\\nAction: search[爱因斯坦出生年]',\n"
    "        'Thought: 再查相对论发表的年份。\\nAction: search[相对论发表年]',\n"
    "        'Thought: 用发表年减去出生年，就是他发表相对论时的年龄。\\nAction: calculator[1905-1879]',\n"
    "        'Thought: 我已经算出结果是 26。\\nFinal Answer: 爱因斯坦发表相对论时大约 26 岁。',\n"
    "    ]\n"
    "    def __init__(self):\n"
    "        self.step = 0\n"
    "    def generate(self, scratchpad):\n"
    "        out = self.SCRIPT[min(self.step, len(self.SCRIPT)-1)]\n"
    "        self.step += 1\n"
    "        return out\n"
    "\n"
    "print('MockLLM 第一步会输出:')\n"
    "print(MockReActLLM().generate(''))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. 解析器：从文本里抠出 Action

模型输出是纯文本，我们要用正则把 `Action: 工具名[参数]` 解析出来，或者识别出 `Final Answer:`。
**这一步是 agent 工程里最容易出 bug 的地方**——模型有时格式不规范。真实框架会做很多容错。
""")

nb.code(
    "def parse(text):\n"
    "    # 先看有没有最终答案\n"
    "    m = re.search(r'Final Answer:\\s*(.+)', text, re.S)\n"
    "    if m:\n"
    "        return ('final', m.group(1).strip())\n"
    "    # 再找 Action: tool[input]\n"
    "    m = re.search(r'Action:\\s*(\\w+)\\[(.*?)\\]', text, re.S)\n"
    "    if m:\n"
    "        return ('action', (m.group(1), m.group(2)))\n"
    "    return ('none', None)\n"
    "\n"
    "print(parse('Thought: ...\\nAction: search[爱因斯坦出生年]'))\n"
    "print(parse('Final Answer: 26 岁'))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. ReAct 引擎：把循环跑起来

现在组装核心循环。注意 **scratchpad（草稿本）**：它记录了到目前为止所有的 Thought/Action/Observation，
每一轮都把它喂回给模型——这就是模型的"工作记忆"，让它知道自己已经做过什么。
""")

nb.code(
    "def run_react(question, llm, tools, max_steps=8, verbose=True):\n"
    "    scratchpad = f'Question: {question}\\n'\n"
    "    for step in range(1, max_steps + 1):\n"
    "        text = llm.generate(scratchpad)        # 模型基于草稿本生成下一步\n"
    "        scratchpad += text + '\\n'\n"
    "        kind, data = parse(text)\n"
    "        if verbose:\n"
    "            print(f'--- 第 {step} 步 ---')\n"
    "            print(text)\n"
    "        if kind == 'final':\n"
    "            return data\n"
    "        if kind == 'action':\n"
    "            tool_name, tool_input = data\n"
    "            if tool_name in tools:\n"
    "                obs = tools[tool_name](tool_input)\n"
    "            else:\n"
    "                obs = f'没有名为 {tool_name} 的工具'\n"
    "            scratchpad += f'Observation: {obs}\\n'   # 把观察回填进草稿本\n"
    "            if verbose:\n"
    "                print(f'Observation: {obs}\\n')\n"
    "        else:\n"
    "            scratchpad += 'Observation: (无法解析行动，请重试)\\n'\n"
    "    return '（达到最大步数仍未得出答案）'\n"
    "\n"
    "answer = run_react('爱因斯坦发表相对论时多少岁？', MockReActLLM(), TOOLS)\n"
    "print('=' * 40)\n"
    "print('最终答案:', answer)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 5. 看清楚"草稿本"长什么样

agent 的"智能"很大程度来自这个不断增长的草稿本。我们把完整草稿本打出来，
你会直观看到模型是怎么**一步步逼近答案**的。
""")

nb.code(
    "llm = MockReActLLM()\n"
    "scratchpad = 'Question: 爱因斯坦发表相对论时多少岁？\\n'\n"
    "for _ in range(4):\n"
    "    text = llm.generate(scratchpad)\n"
    "    scratchpad += text + '\\n'\n"
    "    kind, data = parse(text)\n"
    "    if kind == 'action':\n"
    "        scratchpad += f'Observation: {TOOLS[data[0]](data[1])}\\n'\n"
    "    if kind == 'final':\n"
    "        break\n"
    "print(scratchpad)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 6. 为什么 ReAct 有用？（重点理解）

| 只会推理 (Chain-of-Thought) | 只会行动 | **ReAct（两者交替）** |
|---|---|---|
| 会"一本正经地胡说"，无法查证 | 不会规划，乱调工具 | 先想清楚再动手，拿到结果再调整 |
| 算数会算错 | —— | 用计算器算准 |
| 不知道最新/私有信息 | —— | 用 search 查到事实 |

**核心洞察**：大模型的强项是"推理和决定下一步做什么"，弱项是"记准事实、算准数字"。
ReAct 让模型专注做它擅长的（决策），把它不擅长的（查证、计算）交给工具。
这就是为什么"会用工具的 agent" 远强于"光会聊天的模型"。

## 7. 动手练习

1. 给 `KB` 加一条新知识，换一个需要"先查再算"的问题，让 agent 解决。
2. 加一个新工具 `wikipedia`（mock 返回一段文字），让 agent 在 search 失败时改用它。
3. 故意让 `MockReActLLM` 输出一个格式错误的 Action，观察引擎怎么容错（看第 4 节的 else 分支）。
4. 把 `MockReActLLM` 换成**真实** Claude API：让模型自己生成 Thought/Action（提示词里告诉它格式和可用工具）。
   这就是从"教学玩具"到"真 agent"的最后一步。
""")

nb.save("addition/01_react_pattern.ipynb")
