# -*- coding: utf-8 -*-
"""addition/06 AutoGen 思想：会对话的多智能体。纯标准库，可运行。"""
from nb_builder import Notebook

nb = Notebook(title="AutoGen：让多个智能体互相『对话』来解决问题")

nb.md(r"""
> `addition/` 第 6 课。LangGraph（上一课）用"图"编排明确的流程；**AutoGen** 走另一条路：
> 把每个 agent 做成一个**会对话的角色**，让它们像人开会一样**互相发消息**，在对话中协作解决问题。
> 这一课我们实现一个迷你 AutoGen。
""")

nb.md(r"""
## 0. AutoGen 的核心：可对话智能体 (ConversableAgent)

AutoGen 的世界观：一切皆**对话**。

- 每个 agent 有自己的**人设 (system prompt)** 和一个**回复函数** `generate_reply(消息历史) -> 回复`。
- agent 之间通过 `send` / `receive` **互相发消息**。
- 典型搭配：一个 **AssistantAgent**（出主意/写代码）+ 一个 **UserProxyAgent**（代表用户，
  能执行代码、给反馈）。两者一来一回，直到任务完成或满足**终止条件**。
- 多于两个时，用 **GroupChat + Manager** 来安排谁下一个发言。

学习目标：
1. 实现 `ConversableAgent`（人设 + 回复函数 + 收发消息）。
2. 跑一个"助手 + 评论家"的两人对话，看它们**在对话中收敛**到答案。
3. 实现一个能**执行代码**的 UserProxy（agent 写代码、proxy 真的跑）。
4. 实现 GroupChat 多人轮流发言 + 终止。
""")

nb.code(
    "print('开始。一切皆对话。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. ConversableAgent：会对话的智能体基类

每个 agent 维护自己的消息历史，有一个 `generate_reply`。我们让回复逻辑可插拔
（用一个函数注入），这样不同 agent 行为不同，但收发消息的机制是统一的。
""")

nb.code(
    "class ConversableAgent:\n"
    "    def __init__(self, name, system='', reply_fn=None):\n"
    "        self.name = name\n"
    "        self.system = system\n"
    "        self.history = []                    # 收到/发出的消息\n"
    "        self.reply_fn = reply_fn or (lambda msgs, me: '(无回复逻辑)')\n"
    "    def receive(self, message, sender):\n"
    "        self.history.append({'from': sender.name, 'content': message})\n"
    "    def generate_reply(self):\n"
    "        return self.reply_fn(self.history, self)\n"
    "    def send(self, message, recipient):\n"
    "        print(f'  [{self.name}] -> [{recipient.name}]: {message}')\n"
    "        recipient.receive(message, self)\n"
    "\n"
    "print('ConversableAgent 定义完成。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. 两人对话：助手 + 评论家，在对话中收敛

经典模式：助手提方案，评论家挑毛病，助手改进……直到评论家说"可以了"。
我们用确定性的回复函数模拟（真实里就是各自的大模型）。注意终止信号 `APPROVE`。
""")

nb.code(
    "def assistant_reply(history, me):\n"
    "    # 助手：根据评论家的反馈不断改进方案\n"
    "    feedback_count = sum(1 for m in history if '不够' in m['content'])\n"
    "    versions = ['方案v1：用关键词匹配',\n"
    "                '方案v2：改用语义向量检索',\n"
    "                '方案v3：向量检索+重排序，已覆盖你提的问题']\n"
    "    return versions[min(feedback_count, len(versions)-1)]\n"
    "\n"
    "def critic_reply(history, me):\n"
    "    # 评论家：前两版都说不够好，第三版通过\n"
    "    last = history[-1]['content'] if history else ''\n"
    "    if 'v3' in last:\n"
    "        return 'APPROVE 这版可以了。'\n"
    "    return '还不够：没考虑同义词/排序问题，请改进。'\n"
    "\n"
    "def two_agent_chat(a, b, opener, max_turns=6):\n"
    "    msg = opener\n"
    "    speaker, listener = a, b\n"
    "    for turn in range(max_turns):\n"
    "        speaker.send(msg, listener)\n"
    "        reply = listener.generate_reply()\n"
    "        if 'APPROVE' in reply:\n"
    "            listener.send(reply, speaker)\n"
    "            print('  ✅ 达成一致，对话终止。'); break\n"
    "        speaker, listener = listener, speaker   # 换边\n"
    "        msg = reply\n"
    "\n"
    "assistant = ConversableAgent('助手', reply_fn=assistant_reply)\n"
    "critic = ConversableAgent('评论家', reply_fn=critic_reply)\n"
    "print('开始『助手 vs 评论家』对话：')\n"
    "two_agent_chat(assistant, critic, '请设计一个文档搜索方案')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. UserProxyAgent：会执行代码的"用户代理"

AutoGen 的杀手锏：助手**写代码**，UserProxy **真的执行**它并把结果反馈回去。
这形成"写代码 → 跑 → 看报错 → 改"的闭环。我们实现一个能跑 Python 的 proxy（安全起见只跑受限代码）。
""")

nb.code(
    "import io, contextlib, re\n"
    "\n"
    "def safe_exec(code):\n"
    "    # 教学用：捕获 print 输出。真实 AutoGen 在 Docker 沙箱里执行（见后面的沙箱课）。\n"
    "    if re.search(r'import |open\\(|exec\\(|eval\\(', code):\n"
    "        return '[拒绝执行：包含受限操作]'\n"
    "    buf = io.StringIO()\n"
    "    try:\n"
    "        with contextlib.redirect_stdout(buf):\n"
    "            exec(code, {'__builtins__': {'print': print, 'range': range, 'sum': sum, 'len': len}})\n"
    "        return buf.getvalue().strip() or '(无输出)'\n"
    "    except Exception as e:\n"
    "        return f'[执行错误] {e}'\n"
    "\n"
    "# 助手写一段求和代码\n"
    "code = 'print(sum(range(1, 101)))'\n"
    "print('助手写的代码:', code)\n"
    "print('UserProxy 执行结果:', safe_exec(code))\n"
    "print('危险代码会被拦:', safe_exec('import os'))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. GroupChat：多个 agent + 一个管理者

超过两个 agent 时，需要一个 **Manager** 决定"下一个谁发言"。最简单的策略是**轮流 (round-robin)**，
真实 AutoGen 还能用模型智能地选下一个发言人。我们实现轮流版 + 终止条件。
""")

nb.code(
    "class GroupChatManager:\n"
    "    def __init__(self, agents, max_rounds=6):\n"
    "        self.agents = agents\n"
    "        self.max_rounds = max_rounds\n"
    "        self.transcript = []\n"
    "    def run(self, opener):\n"
    "        msg = opener\n"
    "        print(f'  议题: {opener}')\n"
    "        for r in range(self.max_rounds):\n"
    "            speaker = self.agents[r % len(self.agents)]   # 轮流\n"
    "            for a in self.agents:\n"
    "                if a is not speaker:\n"
    "                    a.receive(msg, speaker)\n"
    "            reply = speaker.generate_reply()\n"
    "            print(f'  [{speaker.name}]: {reply}')\n"
    "            self.transcript.append((speaker.name, reply))\n"
    "            if 'DONE' in reply:\n"
    "                print('  ✅ 有人宣布完成，群聊结束。'); break\n"
    "            msg = reply\n"
    "\n"
    "def pm_reply(h, me): return '需求：做一个待办清单 app，要能增删改查。'\n"
    "def eng_reply(h, me): return '我用 Python 实现了 CRUD 四个函数。'\n"
    "def qa_reply(h, me): return '我测了增删改查，都通过。DONE'\n"
    "\n"
    "team = [ConversableAgent('产品', reply_fn=pm_reply),\n"
    "        ConversableAgent('工程师', reply_fn=eng_reply),\n"
    "        ConversableAgent('测试', reply_fn=qa_reply)]\n"
    "print('开始三人群聊：')\n"
    "GroupChatManager(team).run('我们要做什么产品？')"
)

nb.md(r"""
## 5. AutoGen vs LangGraph：什么时候用哪个？

| | LangGraph | AutoGen |
|---|---|---|
| 世界观 | 明确的**状态图**（节点+边） | 自由的**多 agent 对话** |
| 控制流 | 你画死流程，可预测 | 涌现于对话，更灵活但更难控 |
| 适合 | 需要严格流程、审计、断点续跑 | 头脑风暴、角色协作、代码"写-跑-改"闭环 |
| 常见用法 | 生产管线 | 研究/原型/复杂协作 |

实践中**常常组合**：用 LangGraph 画大流程，在某个节点里跑一段 AutoGen 群聊。

> 🔑 记住 AutoGen 的内核：**每个 agent 有人设和回复函数，通过收发消息协作，由终止条件收尾。**
> 你刚实现的两人对话 + UserProxy 执行 + GroupChat，就是 AutoGen 的三大基本盘。

## 6. 动手练习

1. 给两人对话加"最大轮数仍未通过则上报人工"的逻辑。
2. 让 `UserProxyAgent` 把执行报错反馈给助手，助手据此改代码（真正的"写-跑-改"闭环）。
3. 把 GroupChat 的 Manager 从"轮流"改成"让一个模型根据上下文挑下一个发言人"。
4. 把所有 `*_reply` 函数换成真实 Claude API（各 agent 用不同 system prompt），看真实涌现行为。
""")

nb.save("addition/06_autogen.ipynb")
