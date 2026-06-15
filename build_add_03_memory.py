# -*- coding: utf-8 -*-
"""addition/03 智能体记忆 (Memory)。纯标准库，可运行。"""
from nb_builder import Notebook

nb = Notebook(title="智能体记忆：短期记忆、长期记忆与向量检索")

nb.md(r"""
> `addition/` 第 3 课。模型本身是"无状态"的——它不记得上一次对话。**记忆系统**是让 agent
> 跨步骤、跨会话保持连贯的关键。这一课从零实现三种记忆。
""")

nb.md(r"""
## 0. 为什么 agent 需要记忆？

大模型有个硬限制：**上下文窗口**有限，而且每次调用都是"失忆"的——它只看你这次传给它的内容。
要让 agent 完成长任务、记住用户偏好、利用过去经验，就得自己实现**记忆**：

- **短期记忆 (Short-term)**：当前任务/对话的最近若干条，直接塞进上下文。
- **长期记忆 (Long-term)**：海量历史，存在外部，**用时检索**最相关的几条塞进上下文。
- **向量检索 (Vector / Semantic)**：长期记忆的核心技术——按"语义相似度"找回相关内容，而不是关键词精确匹配。

学习目标：实现这三种记忆，并理解"上下文窗口管理"这个 agent 工程的核心难题。
""")

nb.code(
    "import math, re\n"
    "from collections import deque, Counter\n"
    "print('开始。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. 短期记忆：一个有上限的滑动窗口

最简单的记忆：用一个**固定长度的队列**保存最近 N 条消息。满了就丢掉最旧的。
这直接对应"上下文窗口装不下就得取舍"。
""")

nb.code(
    "class ShortTermMemory:\n"
    "    def __init__(self, max_messages=5):\n"
    "        self.buffer = deque(maxlen=max_messages)   # 自动丢弃最旧的\n"
    "    def add(self, role, content):\n"
    "        self.buffer.append({'role': role, 'content': content})\n"
    "    def context(self):\n"
    "        return list(self.buffer)\n"
    "\n"
    "stm = ShortTermMemory(max_messages=3)\n"
    "for i in range(5):\n"
    "    stm.add('user', f'第 {i} 条消息')\n"
    "print('窗口只保留最近 3 条:')\n"
    "for m in stm.context():\n"
    "    print('  ', m)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. 向量检索的核心：把文字变成数字

长期记忆要"按语义找回"，关键是把每段文字变成一个**向量 (embedding)**，
语义相近的文字向量也相近。真实系统用神经网络做 embedding；这里我们用一个**纯手写的简化版**：
**词频向量 (bag-of-words) + 余弦相似度**。原理和真实向量检索完全一致，只是 embedding 更朴素。
""")

nb.code(
    "def embed(text):\n"
    "    # 把文本变成『词 -> 次数』的向量（真实系统用神经网络，这里用词频近似语义）\n"
    "    words = re.findall(r'[a-z\\u4e00-\\u9fff]+', text.lower())\n"
    "    return Counter(words)\n"
    "\n"
    "def cosine(a, b):\n"
    "    # 余弦相似度：两个向量方向有多接近，范围 0~1\n"
    "    common = set(a) & set(b)\n"
    "    dot = sum(a[w] * b[w] for w in common)\n"
    "    na = math.sqrt(sum(v*v for v in a.values()))\n"
    "    nb_ = math.sqrt(sum(v*v for v in b.values()))\n"
    "    return dot / (na * nb_) if na and nb_ else 0.0\n"
    "\n"
    "print('相似度(猫/狗都是宠物):', round(cosine(embed('我喜欢猫 宠物'), embed('狗 是 宠物')), 3))\n"
    "print('相似度(完全无关):', round(cosine(embed('量子 物理'), embed('烹饪 食谱')), 3))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. 长期记忆：向量库 + 语义检索

把每条记忆 embed 后存起来。检索时，把查询也 embed，找出**相似度最高的 K 条**返回。
这就是所有"向量数据库 (Pinecone/Chroma/FAISS)"在做的事，只是它们更快、能存上亿条。
""")

nb.code(
    "class LongTermMemory:\n"
    "    def __init__(self):\n"
    "        self.store = []   # [(text, vector), ...]\n"
    "    def add(self, text):\n"
    "        self.store.append((text, embed(text)))\n"
    "    def search(self, query, k=2):\n"
    "        qv = embed(query)\n"
    "        scored = [(cosine(qv, v), t) for t, v in self.store]\n"
    "        scored.sort(reverse=True)\n"
    "        return scored[:k]\n"
    "\n"
    "ltm = LongTermMemory()\n"
    "for fact in [\n"
    "    '用户喜欢用 Python 写代码',\n"
    "    '用户住在北京，喜欢吃川菜',\n"
    "    '用户的项目是一个多智能体系统',\n"
    "    '用户不喜欢 Java',\n"
    "]:\n"
    "    ltm.add(fact)\n"
    "\n"
    "print('查询『用户的编程语言偏好』，检索最相关的记忆:')\n"
    "for score, text in ltm.search('用户 编程 语言 偏好 Python', k=2):\n"
    "    print(f'  相似度 {score:.3f}: {text}')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. 把记忆组装进 agent：上下文管理

真正的 agent 在每次调用模型前，会**拼装上下文**：
系统提示 + 检索到的相关长期记忆 + 最近的短期对话 + 当前问题。
这个"拼装"就是 agent 工程里最关键的 **上下文窗口管理 (context management)**。
""")

nb.code(
    "class MemoryAgent:\n"
    "    def __init__(self):\n"
    "        self.stm = ShortTermMemory(max_messages=4)\n"
    "        self.ltm = LongTermMemory()\n"
    "    def remember(self, fact):\n"
    "        self.ltm.add(fact)\n"
    "    def build_context(self, question):\n"
    "        relevant = self.ltm.search(question, k=2)\n"
    "        ctx = '【系统】你是一个记得用户信息的助手。\\n'\n"
    "        ctx += '【相关长期记忆】\\n'\n"
    "        for score, text in relevant:\n"
    "            ctx += f'  - {text}\\n'\n"
    "        ctx += '【最近对话】\\n'\n"
    "        for m in self.stm.context():\n"
    "            ctx += f'  {m[\"role\"]}: {m[\"content\"]}\\n'\n"
    "        ctx += f'【当前问题】{question}\\n'\n"
    "        return ctx\n"
    "\n"
    "agent = MemoryAgent()\n"
    "for f in ['用户喜欢用 Python', '用户住在北京喜欢川菜', '用户在做多智能体项目']:\n"
    "    agent.remember(f)\n"
    "agent.stm.add('user', '你好')\n"
    "agent.stm.add('assistant', '你好！有什么可以帮你？')\n"
    "\n"
    "print(agent.build_context('推荐一个适合我的编程练习项目'))"
)

nb.md(r"""
注意上面拼出来的上下文：agent **自动**把"用户喜欢 Python""在做多智能体项目"这两条**最相关**的
长期记忆检索了出来塞进上下文，而没有塞"喜欢川菜"（不相关）。
这样模型就能给出**个性化**的回答，而且没浪费宝贵的上下文窗口。
""")

# ---------------------------------------------------------------------------
nb.md(r"""
## 5. 记忆的取舍：总结式压缩

当对话太长，短期记忆窗口也装不下时，常见技巧是**总结 (summarization)**：
把最旧的若干条压成一句摘要，腾出空间。下面演示这个思想。
""")

nb.code(
    "def summarize_old(messages, keep_recent=2):\n"
    "    if len(messages) <= keep_recent:\n"
    "        return messages\n"
    "    old = messages[:-keep_recent]\n"
    "    recent = messages[-keep_recent:]\n"
    "    # 真实系统让模型生成摘要；这里用简单拼接模拟\n"
    "    summary = {'role': 'system', 'content': f'[早前 {len(old)} 条对话摘要] ' +\n"
    "               '; '.join(m['content'][:10] for m in old)}\n"
    "    return [summary] + recent\n"
    "\n"
    "msgs = [{'role': 'user', 'content': f'消息内容 {i}'} for i in range(6)]\n"
    "compressed = summarize_old(msgs)\n"
    "print('压缩前 6 条 -> 压缩后', len(compressed), '条:')\n"
    "for m in compressed:\n"
    "    print('  ', m)"
)

nb.md(r"""
## 6. 动手练习

1. 把 `LongTermMemory` 的 `embed` 换成更好的：加入 2-gram（连续两个词），看检索质量变化。
2. 给 `MemoryAgent` 加一个"自动记忆"：每次对话后，自动把用户透露的新事实存进长期记忆。
3. 实现"记忆遗忘"：给每条长期记忆加时间戳和访问次数，检索时对很久没用到的记忆降权。
4. 把 `embed` 换成真实的 embedding 模型（如 `sentence-transformers` 或 Anthropic/OpenAI 的 embedding API），
   对比检索质量。这就是从玩具到生产向量库的关键升级。

> 🔑 一句话总结 agent 记忆：**短期记忆 = 塞进上下文的最近内容；长期记忆 = 存在外部、用时按语义检索。**
> 二者都服务于同一个目标：在有限的上下文窗口里，放进最有用的信息。
""")

nb.save("addition/03_agent_memory.ipynb")
