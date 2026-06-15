# -*- coding: utf-8 -*-
"""构建教程 1：多智能体软件工程团队（多智能体编排）。
运行后生成 01_multi_agent_orchestration.ipynb。代码全部使用 Python 标准库，可本地运行。"""
from nb_builder import Notebook

nb = Notebook(title="多智能体编排实战：从零搭一个 AI 软件工程团队")

nb.md(r"""
> 本教程对应 *AI Engineering from Scratch · Capstone 10 — Multi-Agent Software Engineering Team*。
>
> 原课程描述的是 2026 年的工业级形态：一个 **架构师(Architect)** 做规划，**N 个程序员(Coder)** 在各自的
> `git worktree` 里并行写代码，一个 **审查员(Reviewer)** 把关，一个 **测试员(Tester)** 验证。
> 真实版本用 LangGraph + 多个付费大模型 + Daytona 沙箱 + K8s。
>
> **本教程的目标**：你不需要 GPU、不需要任何 API key、不需要联网。我们用纯 Python 标准库
> 把这套"工厂"的**编排骨架**完整搭一遍，用一个**确定性的假大模型 (MockLLM)** 代替真实模型。
> 你将真正理解：角色怎么分、任务怎么交接、并行怎么做、交接在哪里会断、token 成本怎么算。
""")

nb.md(r"""
## 0. 你将学到什么 / 怎么用这个 notebook

**学习目标**
1. 理解"为什么单个 agent 不够"——上下文瓶颈。
2. 掌握多智能体的 5 个核心角色：Architect / Coder / Merge Coordinator / Reviewer / Tester。
3. 亲手实现一个**任务板 (Task Board)** 作为智能体之间的通信总线。
4. 用 `concurrent.futures` 模拟"并行 worktree"，把墙上时间换成吞吐。
5. 把所有角色串成一个 **Orchestrator**，端到端跑通一个例子。
6. 理解 **交接失败 (handoff failure)** 与 **token 放大 (token amplification)**——多智能体真正的成本。

**怎么用**：从上到下，逐个单元格运行（按 `Shift+Enter`）。每段代码前都有中文讲解。
代码里出现的 Python 语法（`dataclass`、`Enum`、线程池等）都会顺带解释，**Python 基础一般也能跟上**。

**环境**：只用标准库，零安装。下面这格先确认你的 Python 版本（建议 3.9+）。
""")

nb.code(
    "import sys\n"
    "print('Python 版本:', sys.version.split()[0])\n"
    "assert sys.version_info >= (3, 8), '建议使用 Python 3.8 以上'\n"
    "print('环境 OK，可以开始。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. 问题：为什么一个 agent 不够？

一个很强的编码 agent，在处理**大任务**时也会撞墙。原因不是它笨，而是**上下文窗口装不下**：
一个 20 万 token 的上下文，没办法同时塞进
"架构计划 + 4 份并行的代码切片 + 审查意见 + 测试输出"。

多智能体"工厂"的思路是**分而治之**：

| 角色 | 职责 | 原课程用的模型 | 本教程用 |
|---|---|---|---|
| Architect 架构师 | 读 issue，产出计划 + 拆子任务 | Opus 4.7 | MockLLM |
| Coder 程序员 ×N | 各自实现一个子任务（并行） | Sonnet 4.7 | MockLLM |
| Merge Coordinator 合并协调 | 三方合并 + 冲突解决 | 自定义 | 纯 Python |
| Reviewer 审查员 | 看合并后的 diff，批准或打回 | GPT-5.4 | MockLLM |
| Tester 测试员 | 跑测试，报告通过/失败 | Gemini 2.5 Pro | 纯 Python |

**关键洞察**：真正的失败面是**交接 (handoff)**——任何一条消息从一个角色的上下文跨到另一个角色。
架构师计划得太模糊、程序员产生冲突的 diff、审查员批准了一个幻觉修复、测试员和还在写的程序员抢跑……
这些都是交接出的问题。我们这套代码会把每一次交接都记录下来。
""")

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. 先造一个"假大模型" (MockLLM)

教学时用真实大模型有三个坏处：要花钱、要联网、结果**不确定**（每次跑都不一样，没法讲解）。

所以我们写一个 `MockLLM`：它接受一个 `role`（角色）和一个 `prompt`（提示词），返回一段
**确定性**的、看起来合理的回答。它内部只是按角色查表 + 一点简单逻辑。

> 💡 **设计思想**：在真实系统里，你只要把 `MockLLM.complete(...)` 换成对 Anthropic / OpenAI 的
> 真实 API 调用，**其余编排代码一行都不用改**。这就是"把模型当成可替换的部件"。
""")

nb.code(
    "from dataclasses import dataclass, field\n"
    "import time, itertools\n"
    "\n"
    "# @dataclass 是 Python 的语法糖：自动帮你生成 __init__ 等方法，少写样板代码。\n"
    "@dataclass\n"
    "class LLMResponse:\n"
    "    text: str          # 模型的文字回答\n"
    "    prompt_tokens: int # 输入花了多少 token（这里用词数粗略估算）\n"
    "    output_tokens: int # 输出花了多少 token\n"
    "    model: str         # 哪个模型产生的\n"
    "\n"
    "def _count_tokens(s: str) -> int:\n"
    "    # 真实 token 化很复杂；教学里用『词数 * 1.3』粗略近似就够了。\n"
    "    return max(1, int(len(s.split()) * 1.3))\n"
    "\n"
    "class MockLLM:\n"
    "    def __init__(self, model='mock-model'):\n"
    "        self.model = model\n"
    "        self.calls = 0\n"
    "    def complete(self, prompt: str, system: str = '') -> LLMResponse:\n"
    "        self.calls += 1\n"
    "        time.sleep(0.05)  # 假装在『思考』，让并行效果更明显\n"
    "        text = self._fake_logic(prompt, system)\n"
    "        return LLMResponse(text=text,\n"
    "                           prompt_tokens=_count_tokens(prompt + system),\n"
    "                           output_tokens=_count_tokens(text),\n"
    "                           model=self.model)\n"
    "    def _fake_logic(self, prompt, system):\n"
    "        # 默认实现：原样回显。各角色会在子类里覆盖这个方法。\n"
    "        return f'[{self.model}] 收到，提示词长度={len(prompt)}'\n"
    "\n"
    "print('MockLLM 定义完成。试一下：')\n"
    "llm = MockLLM('demo')\n"
    "r = llm.complete('你好，世界')\n"
    "print(r)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. 任务板 (Task Board)：智能体之间的"消息总线"

智能体之间**不直接互相调用**，而是把消息丢到一个**共享任务板**上，需要的角色再去认领。
这种"解耦"是多智能体系统的核心——和真实世界里用 Redis / 文件队列是一回事。

原课程用的是 file-backed JSONL（每行一条 JSON 消息）。我们做一个**内存版**，更方便在 notebook 里观察。

每条消息有一个**类型 (type)**，比如：
`plan_request`（要规划）、`subtask`（一个子任务）、`diff_ready`（代码写好了）、
`review_needed`（要审查）、`approved`（批准）、`rejected`（打回）、`test_needed`（要测试）等。
""")

nb.code(
    "from enum import Enum\n"
    "import uuid\n"
    "\n"
    "# Enum（枚举）：给一组固定取值起名字，避免到处写容易拼错的字符串。\n"
    "class MsgType(str, Enum):\n"
    "    PLAN_REQUEST = 'plan_request'\n"
    "    SUBTASK      = 'subtask'\n"
    "    DIFF_READY   = 'diff_ready'\n"
    "    REVIEW_NEEDED= 'review_needed'\n"
    "    APPROVED     = 'approved'\n"
    "    REJECTED     = 'rejected'\n"
    "    TEST_NEEDED  = 'test_needed'\n"
    "    TEST_PASSED  = 'test_passed'\n"
    "    TEST_FAILED  = 'test_failed'\n"
    "\n"
    "@dataclass\n"
    "class Message:\n"
    "    type: MsgType\n"
    "    sender: str               # 哪个角色发的\n"
    "    payload: dict             # 消息内容\n"
    "    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])\n"
    "    tokens: int = 0           # 这条交接携带了多少 token（用于成本核算）\n"
    "\n"
    "class TaskBoard:\n"
    "    def __init__(self):\n"
    "        self.messages = []          # 所有历史消息\n"
    "        self.handoff_log = []       # 每一次『跨角色交接』的记录\n"
    "    def post(self, msg: Message):\n"
    "        self.messages.append(msg)\n"
    "        self.handoff_log.append((msg.sender, msg.type.value, msg.tokens))\n"
    "        print(f'  📨 [{msg.sender:>16}] -> {msg.type.value:<13} (id={msg.id}, {msg.tokens} tok)')\n"
    "        return msg\n"
    "    def consume(self, msg_type: MsgType):\n"
    "        # 取出所有该类型的消息（教学版：简单地按类型筛选）。\n"
    "        return [m for m in self.messages if m.type == msg_type]\n"
    "\n"
    "board = TaskBoard()\n"
    "board.post(Message(MsgType.PLAN_REQUEST, sender='user', payload={'issue': 'demo'}, tokens=10))\n"
    "print('任务板就绪。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. Architect 架构师：把一个 issue 拆成子任务

架构师读 GitHub issue，产出一份**计划**：把大任务切成若干**子任务**，每个子任务都要写清楚
**接口契约**（碰哪些文件、暴露哪些函数、影响哪些测试）。这样下游的程序员们才能**独立并行**地干活，
而不会互相踩脚。

我们让 `ArchitectLLM` 继承 `MockLLM` 并覆盖 `_fake_logic`：根据 issue 的关键词，确定性地拆出子任务。
""")

nb.code(
    "class ArchitectLLM(MockLLM):\n"
    "    def _fake_logic(self, prompt, system):\n"
    "        # 真实情况下这里是 Opus 在读 issue 写计划；我们按关键词假装拆解。\n"
    "        # 返回一个『计划』文本，下面的 Architect 角色会把它解析成结构化子任务。\n"
    "        return 'PLAN: parser | cache | api | migration'\n"
    "\n"
    "@dataclass\n"
    "class Subtask:\n"
    "    name: str\n"
    "    files: list           # 该子任务允许碰的文件（接口契约的一部分）\n"
    "    description: str\n"
    "\n"
    "class Architect:\n"
    "    def __init__(self, board, llm=None):\n"
    "        self.board = board\n"
    "        self.llm = llm or ArchitectLLM('opus-architect')\n"
    "        self.name = 'architect'\n"
    "    def plan(self, issue: str):\n"
    "        print(f'[架构师] 读取 issue: {issue!r}')\n"
    "        resp = self.llm.complete(f'拆解这个 issue 成并行子任务: {issue}')\n"
    "        # 解析计划：演示用，固定切成 4 个文件互不重叠的子任务（互斥 => 可并行无冲突）\n"
    "        names = [s.strip() for s in resp.text.replace('PLAN:', '').split('|')]\n"
    "        subtasks = [Subtask(name=n, files=[f'src/{n}.py'],\n"
    "                            description=f'实现 {n} 模块') for n in names]\n"
    "        for st in subtasks:\n"
    "            self.board.post(Message(MsgType.SUBTASK, sender=self.name,\n"
    "                                    payload={'subtask': st}, tokens=resp.output_tokens // len(subtasks)))\n"
    "        print(f'[架构师] 产出 {len(subtasks)} 个子任务: {[s.name for s in subtasks]}')\n"
    "        return subtasks\n"
    "\n"
    "board = TaskBoard()  # 重新开一块干净的板\n"
    "architect = Architect(board)\n"
    "subtasks = architect.plan('给 widget 服务加上 LRU 缓存和数据库迁移')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 5. Coder 程序员：并行实现子任务（模拟 worktree）

原课程里每个程序员在自己的 `git worktree` + Daytona 沙箱里写代码，**互不干扰**。
我们用 Python 的 **线程池** (`concurrent.futures.ThreadPoolExecutor`) 来模拟"N 个程序员同时干活"。

> 🧵 **关于并行**：`ThreadPoolExecutor` 让多个函数"同时"运行。因为我们的 `MockLLM` 里有
> `time.sleep`（模拟思考），并行就能把总时间从"4 个人挨个干"压缩到"4 个人一起干"——
> 这正是原课程说的"把墙上时间换成吞吐 (throughput)"。

每个程序员产出一个 `diff_ready` 消息：包含它写的"补丁 (patch)"。我们故意让 **cache 模块**
里藏一点小问题，方便后面演示审查员怎么把关。
""")

nb.code(
    "from concurrent.futures import ThreadPoolExecutor\n"
    "\n"
    "class CoderLLM(MockLLM):\n"
    "    def _fake_logic(self, prompt, system):\n"
    "        return 'def impl(): return 42  # generated'\n"
    "\n"
    "@dataclass\n"
    "class Diff:\n"
    "    subtask: str\n"
    "    file: str\n"
    "    code: str\n"
    "    lines: int\n"
    "    has_bug: bool = False   # 仅用于教学：标记这份代码是否藏了 bug\n"
    "\n"
    "class Coder:\n"
    "    def __init__(self, coder_id, board, llm=None):\n"
    "        self.id = coder_id\n"
    "        self.board = board\n"
    "        self.llm = llm or CoderLLM('sonnet-coder')\n"
    "        self.name = f'coder-{coder_id}'\n"
    "    def implement(self, st: Subtask) -> Diff:\n"
    "        # 在真实系统里：git worktree add -> 在沙箱里写代码 -> 跑本地测试。\n"
    "        resp = self.llm.complete(f'实现子任务 {st.name}，只能碰 {st.files}')\n"
    "        # 教学：故意让 cache 模块带一个 bug，用来演示审查环节\n"
    "        bug = (st.name == 'cache')\n"
    "        code = resp.text + ('\\n    return None  # ← 误加的提前返回(bug)' if bug else '')\n"
    "        diff = Diff(subtask=st.name, file=st.files[0], code=code,\n"
    "                    lines=len(code.splitlines()) + 30, has_bug=bug)\n"
    "        self.board.post(Message(MsgType.DIFF_READY, sender=self.name,\n"
    "                                payload={'diff': diff}, tokens=resp.output_tokens))\n"
    "        print(f'  [{self.name}] 完成子任务 {st.name} -> {diff.lines} 行'\n"
    "              + ('  ⚠️含bug' if bug else ''))\n"
    "        return diff\n"
    "\n"
    "def run_coders_parallel(subtasks, board, n_workers=4):\n"
    "    t0 = time.time()\n"
    "    diffs = []\n"
    "    with ThreadPoolExecutor(max_workers=n_workers) as pool:\n"
    "        # 给每个子任务分配一个程序员，并行提交\n"
    "        futures = []\n"
    "        for i, st in enumerate(subtasks):\n"
    "            coder = Coder(chr(ord('A') + i), board)\n"
    "            futures.append(pool.submit(coder.implement, st))\n"
    "        for f in futures:\n"
    "            diffs.append(f.result())\n"
    "    print(f'[并行] {len(subtasks)} 个子任务并行完成，耗时 {time.time()-t0:.2f}s')\n"
    "    return diffs\n"
    "\n"
    "diffs = run_coders_parallel(subtasks, board)"
)

nb.md(r"""
**小实验**：上面是并行。如果改成**串行**（一个程序员挨个做），耗时会接近 `子任务数 × 单个耗时`。
下面这格量化对比一下——这就是多智能体"并行加速"的直观证据。
""")

nb.code(
    "import time\n"
    "# 串行：复用同一个 coder，挨个做\n"
    "tmp_board = TaskBoard.__new__(TaskBoard); tmp_board.messages=[]; tmp_board.handoff_log=[]\n"
    "t0 = time.time()\n"
    "for i, st in enumerate(subtasks):\n"
    "    Coder('X', tmp_board).implement(st)\n"
    "serial = time.time() - t0\n"
    "\n"
    "tmp_board2 = TaskBoard.__new__(TaskBoard); tmp_board2.messages=[]; tmp_board2.handoff_log=[]\n"
    "t0 = time.time(); run_coders_parallel(subtasks, tmp_board2); parallel = time.time() - t0\n"
    "print(f'\\n串行耗时 ≈ {serial:.2f}s   并行耗时 ≈ {parallel:.2f}s   加速 ≈ {serial/parallel:.1f}x')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 6. Merge Coordinator 合并协调员：三方合并

每个程序员的 diff 来自独立的分支。合并协调员要把 N 个分支合到一起。
因为架构师让每个子任务**只碰互不重叠的文件**，所以这里**不会有冲突**——这是好的设计。

> 🔧 真实系统用 `git merge` 的三方合并；只有当文件级别重叠时才需要 LLM 介入解决冲突。
> 我们这里只做最简单的"按文件拼接"，并检测是否有重叠。
""")

nb.code(
    "class MergeCoordinator:\n"
    "    def __init__(self, board):\n"
    "        self.board = board\n"
    "        self.name = 'merge-coordinator'\n"
    "    def merge(self, diffs):\n"
    "        files = {}\n"
    "        conflicts = []\n"
    "        for d in diffs:\n"
    "            if d.file in files:\n"
    "                conflicts.append(d.file)   # 同一文件被两个子任务碰 => 冲突\n"
    "            files[d.file] = d\n"
    "        if conflicts:\n"
    "            print(f'  ⚠️ 检测到文件冲突: {conflicts}（真实系统会调 LLM 解决）')\n"
    "        else:\n"
    "            print(f'  ✅ 三方合并：{len(diffs)} 个分支，0 冲突')\n"
    "        merged = {'files': files, 'diffs': diffs, 'conflicts': conflicts}\n"
    "        return merged\n"
    "\n"
    "merged = MergeCoordinator(board).merge(diffs)\n"
    "print('合并后包含文件:', list(merged['files'].keys()))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 7. Reviewer 审查员：把关（以及"误批准"这个核心难题）

审查员读**合并后的 diff**，决定**批准**还是**打回**并附上具体修改意见。
有两条铁律（来自原课程）：
1. 审查员**不能批准自己写的代码**（避免自我背书）。
2. 审查员最该被衡量的指标是 **误批准率 (false-approval rate)**——把带 bug 的代码批准了。

我们前面故意在 `cache` 模块埋了 bug。看看审查员能不能抓住它。
我们的 `ReviewerLLM` 用一个"能力参数" `catch_rate` 来模拟审查员的强弱。
""")

nb.code(
    "import random\n"
    "\n"
    "class Reviewer:\n"
    "    def __init__(self, board, catch_rate=1.0, seed=0):\n"
    "        self.board = board\n"
    "        self.name = 'reviewer'\n"
    "        self.catch_rate = catch_rate   # 抓到 bug 的概率，1.0=完美审查\n"
    "        self.rng = random.Random(seed)\n"
    "    def review(self, merged):\n"
    "        feedback = []\n"
    "        for d in merged['diffs']:\n"
    "            if d.has_bug and self.rng.random() < self.catch_rate:\n"
    "                feedback.append((d.subtask, '发现可疑的提前 return，请修复'))\n"
    "        if feedback:\n"
    "            for sub, msg in feedback:\n"
    "                self.board.post(Message(MsgType.REJECTED, sender=self.name,\n"
    "                                        payload={'subtask': sub, 'note': msg}, tokens=20))\n"
    "                print(f'  🔍 审查打回 [{sub}]: {msg}')\n"
    "            return False, feedback\n"
    "        else:\n"
    "            self.board.post(Message(MsgType.APPROVED, sender=self.name, payload={}, tokens=10))\n"
    "            # 如果还有未抓到的 bug，这就是一次『误批准』\n"
    "            missed = [d.subtask for d in merged['diffs'] if d.has_bug]\n"
    "            if missed:\n"
    "                print(f'  ❌ 误批准！漏掉了 bug: {missed}')\n"
    "            else:\n"
    "                print('  ✅ 审查通过（无 bug）')\n"
    "            return True, []\n"
    "\n"
    "print('--- 完美审查员 (catch_rate=1.0) ---')\n"
    "ok, fb = Reviewer(board, catch_rate=1.0).review(merged)\n"
    "print('结果:', '通过' if ok else '打回')"
)

nb.md(r"""
**对比实验**：把审查员调弱（`catch_rate=0.3`），跑很多次，统计**误批准率**。
这正是原课程练习 1 的核心——衡量并调优审查员，让误批准率低于 5%。
""")

nb.code(
    "def measure_false_approval(catch_rate, trials=200):\n"
    "    false_approvals = 0\n"
    "    for s in range(trials):\n"
    "        b = TaskBoard.__new__(TaskBoard); b.messages=[]; b.handoff_log=[]\n"
    "        approved, _ = Reviewer(b, catch_rate=catch_rate, seed=s).review(merged)\n"
    "        # merged 里有 bug；如果被 approved，就是误批准\n"
    "        if approved:\n"
    "            false_approvals += 1\n"
    "    return false_approvals / trials\n"
    "\n"
    "for cr in [0.3, 0.6, 0.9, 0.99]:\n"
    "    rate = measure_false_approval(cr)\n"
    "    flag = '✅达标' if rate < 0.05 else '⚠️偏高'\n"
    "    print(f'审查能力 catch_rate={cr:<4} -> 误批准率 {rate:5.1%}  {flag}')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 8. Tester 测试员：在干净环境里验证

测试员在一个**隔离的干净沙箱**里跑测试套件，报告通过/失败。失败要带上堆栈，并**回路**给负责
那个子任务的程序员。我们用一个简单规则模拟：只要某个 diff 还带着 bug，对应测试就失败。
""")

nb.code(
    "class Tester:\n"
    "    def __init__(self, board):\n"
    "        self.board = board\n"
    "        self.name = 'tester'\n"
    "    def run(self, merged):\n"
    "        failed = [d.subtask for d in merged['diffs'] if d.has_bug]\n"
    "        total = 412  # 假装有这么多测试\n"
    "        if failed:\n"
    "            self.board.post(Message(MsgType.TEST_FAILED, sender=self.name,\n"
    "                                    payload={'failed': failed}, tokens=30))\n"
    "            print(f'  🧪 测试失败：模块 {failed} 的测试不通过 -> 回路给对应程序员')\n"
    "            return False, failed\n"
    "        else:\n"
    "            self.board.post(Message(MsgType.TEST_PASSED, sender=self.name,\n"
    "                                    payload={'total': total}, tokens=15))\n"
    "            print(f'  🧪 全部 {total} 个测试通过')\n"
    "            return True, []\n"
    "\n"
    "ok, failed = Tester(board).run(merged)\n"
    "print('测试结果:', '通过' if ok else f'失败 {failed}')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 9. Orchestrator：把所有角色串成一个完整的团队

现在把 5 个角色编排成一个**闭环**：

```
issue -> 架构师拆子任务 -> 程序员并行实现 -> 合并 -> 审查
   -> 若打回则对应程序员修复后重审 -> 测试 -> 若失败则回路 -> 通过则开 PR
```

这就是整个 capstone 的骨架。注意"修复回路"：审查打回或测试失败时，**只**让出问题的程序员重做，
而不是全员重来——这是省 token 的关键。
""")

nb.code(
    "def fix_bug(diff):\n"
    "    \"\"\"模拟程序员根据反馈修复：去掉 bug。\"\"\"\n"
    "    diff.code = diff.code.replace('\\n    return None  # ← 误加的提前返回(bug)', '')\n"
    "    diff.has_bug = False\n"
    "    return diff\n"
    "\n"
    "class Orchestrator:\n"
    "    def __init__(self, n_coders=4, reviewer_catch_rate=1.0):\n"
    "        self.board = TaskBoard()\n"
    "        self.n_coders = n_coders\n"
    "        self.architect = Architect(self.board)\n"
    "        self.merger = MergeCoordinator(self.board)\n"
    "        self.reviewer = Reviewer(self.board, catch_rate=reviewer_catch_rate)\n"
    "        self.tester = Tester(self.board)\n"
    "        self.revisions = 0\n"
    "    def run(self, issue):\n"
    "        print('='*60)\n"
    "        subtasks = self.architect.plan(issue)\n"
    "        diffs = run_coders_parallel(subtasks, self.board, self.n_coders)\n"
    "        for attempt in range(3):  # 最多 3 轮修复\n"
    "            merged = self.merger.merge(diffs)\n"
    "            approved, feedback = self.reviewer.review(merged)\n"
    "            if not approved:\n"
    "                self.revisions += 1\n"
    "                for sub, _ in feedback:        # 只修被打回的子任务\n"
    "                    for d in diffs:\n"
    "                        if d.subtask == sub:\n"
    "                            fix_bug(d); print(f'  🛠️ coder 修复了 {sub}')\n"
    "                continue\n"
    "            passed, failed = self.tester.run(merged)\n"
    "            if passed:\n"
    "                print(f'  🎉 PR 开启！(修复 {self.revisions} 次)')\n"
    "                return True\n"
    "            else:\n"
    "                self.revisions += 1\n"
    "                for sub in failed:\n"
    "                    for d in diffs:\n"
    "                        if d.subtask == sub:\n"
    "                            fix_bug(d)\n"
    "        print('  ⛔ 超过最大修复轮数，放弃')\n"
    "        return False\n"
    "\n"
    "team = Orchestrator(n_coders=4, reviewer_catch_rate=1.0)\n"
    "team.run('给 widget 服务加上 LRU 缓存和数据库迁移')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 10. Token 放大：多智能体真正的成本

原课程反复强调：问题不是"多智能体能不能用"，而是"它每花一块钱赢不赢得过单 agent"。
每多一个角色边界，就多一份"总结提示 + 交接上下文"。一个 40 轮的单 agent 任务，
拆成 4 个角色后可能变成 160 轮。

**Token 放大 = 多智能体总 token / 单 agent 完成同样任务的 token**。

我们的任务板把每一次交接的 token 都记下来了。下面算一算这次运行的放大倍数。
""")

nb.code(
    "def token_report(board, single_agent_baseline=40):\n"
    "    total = sum(tok for _, _, tok in board.handoff_log)\n"
    "    print('每一次交接的 token：')\n"
    "    for sender, mtype, tok in board.handoff_log:\n"
    "        print(f'   {sender:>16} -> {mtype:<13} {tok:>4} tok')\n"
    "    print(f'\\n多智能体总交接 token ≈ {total}')\n"
    "    print(f'单 agent 基线        ≈ {single_agent_baseline}')\n"
    "    print(f'==> token 放大倍数  ≈ {total/single_agent_baseline:.2f}x')\n"
    "    print('\\n解读：放大倍数 > 1 是多智能体的固有开销。只有当它换来的『并行加速』和『更高通过率』')\n"
    "    print('能盖过这份开销时，多智能体才真正划算。')\n"
    "\n"
    "token_report(team.board)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 11. 动手练习（对应原课程 Exercises）

试着自己改代码完成下面几个实验，每个都能加深一层理解：

1. **审查质量调优**：把 `reviewer_catch_rate` 设成 0.3，多跑几次 `Orchestrator`，观察误批准导致的
   测试回路。再用第 7 节的 `measure_false_approval` 找出让误批准率 < 5% 的最小 `catch_rate`。

2. **减少程序员数量**：把 `n_coders` 设成 2（两个子任务交给同一个程序员**串行**做）。
   对比墙上时间和通过率——并行的收益有多大？

3. **制造冲突**：修改 `Architect.plan`，让两个子任务碰**同一个文件**（比如都写 `src/api.py`）。
   观察 `MergeCoordinator` 报冲突。思考：真实系统该怎么用 LLM 解决？

4. **加一个新角色**：仿照 `Tester`，加一个 `Documenter`（文档员），在审查通过后生成一行 changelog，
   并把它的 token 计入放大倍数。它值这个成本吗？

5. **换更弱/更强的"模型"**：给不同角色的 `MockLLM` 设不同的 `time.sleep` 和 token 估算，
   模拟"贵但强"和"便宜但弱"的模型组合，看 token 放大与通过率怎么权衡。
""")

nb.md(r"""
## 12. 从这个玩具到真实系统

你刚搭的骨架，和工业级多智能体工厂是**同构**的。要变成真的，只需替换这些"部件"：

| 教学里的部件 | 真实世界换成 |
|---|---|
| `MockLLM.complete()` | Anthropic / OpenAI / Google 的真实 API 调用 |
| 内存 `TaskBoard` | Redis / 文件 JSONL / 消息队列；用 **A2A 协议**做类型化消息 |
| `ThreadPoolExecutor` | 真正的 `git worktree add` + Daytona/容器 沙箱，每个程序员一个进程 |
| `MergeCoordinator` 拼接 | `git` 三方合并 + LLM 介入解决冲突 |
| `print` 日志 | **Langfuse** 的 role-tagged span + 每角色 token 核算 |
| 单机 | K8s：每个角色是一个 Deployment，按 backlog 自动扩缩容 |

**编排逻辑（谁交接给谁、怎么回路、怎么算成本）一行都不用变**——这正是本教程要你掌握的东西。

> 📚 延伸阅读：MetaGPT、AutoGen v0.4、SWE-AF factory、Google A2A 协议、`git worktree` 文档、SWE-bench Pro。
""")

nb.save("01_multi_agent_orchestration.ipynb")
