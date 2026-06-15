# -*- coding: utf-8 -*-
"""构建教程 6（真实版）：用真实 Anthropic API + 真实 git worktree 打造一个多智能体软件工程团队。
生成 06_multi_agent_real_project.ipynb。
与教程 1（mock 版）不同：这里每个智能体都真的调用 Claude 模型，程序员在真实 git worktree 里
并行写真实代码，测试员跑真实测试。需要：pip install anthropic + 设置 ANTHROPIC_API_KEY + git。"""
from nb_builder import Notebook

nb = Notebook(title="多智能体编排（真实版）：用真实 Claude API 打造一个会自己写代码的软件团队")

nb.md(r"""
> 这是教程 1《多智能体编排》的**真实版**。教程 1 用 `MockLLM` 把编排骨架讲清楚；本教程把那套骨架
> **接上真实的 Claude 模型和真实的 git 环境**，做成一个**能真正运行、真正写出代码、真正跑测试**的项目。
>
> **它会做什么**：给定一个功能需求（"实现一个 `textkit` 小工具库"），
> - **架构师 (Claude Opus 4.8)** 读需求，拆成若干**子任务**（每个子任务 = 一个函数 + 它的测试）；
> - **多个程序员 (Claude Sonnet 4.6)** 在**各自的 `git worktree`** 里**并行**实现各自的子任务——
>   每个程序员是一个真正的 **agent**：用工具循环（写文件 / 跑测试）反复迭代直到测试通过；
> - **合并协调员**把各分支合并；
> - **审查员 (Claude Opus 4.8)** 审查合并后的代码；
> - **测试员**跑完整测试套件；
> - 最后产出真实的 token / 成本核算。
>
> ⚠️ **这会真实消耗 API 额度（花钱）**。一次完整运行大约几千到几万 token，成本通常在 \$0.05–\$0.5 量级，
> 取决于模型迭代多少轮。下面每一步都有 token/成本统计。
""")

nb.md(r"""
## 0. 前置条件 & 学习目标

**你需要**
1. 安装 SDK：`pip install anthropic`
2. 设置 API key：`export ANTHROPIC_API_KEY="sk-ant-..."`（或在 notebook 里设置环境变量）
3. 本机有 `git`（用于真实的 worktree 并行隔离）

**学习目标**
1. 用**真实 Claude API** 实现架构师/程序员/审查员三种角色（不同模型担任不同角色）。
2. 掌握 **agent 工具循环 (manual agentic loop)**：模型请求工具 → 你执行 → 把结果喂回 → 直到完成。
3. 用**真实 `git worktree`** 做并行隔离，多个程序员 agent 同时写代码互不干扰。
4. 用真实的 `response.usage` 做 **token 与美元成本核算**。

**模型分工**（来自原课程，这里全部用 Claude 系列）

| 角色 | 模型 | 模型 ID | 为什么 |
|---|---|---|---|
| 架构师 Architect | Claude Opus 4.8 | `claude-opus-4-8` | 规划最需要强推理 |
| 程序员 Coder ×N | Claude Sonnet 4.6 | `claude-sonnet-4-6` | 速度/成本/质量平衡，适合并行批量干活 |
| 审查员 Reviewer | Claude Opus 4.8 | `claude-opus-4-8` | 审查要抓细节、宁可严格 |

> 本教程默认使用 Anthropic 官方 Python SDK 与最新模型 Opus 4.8 / Sonnet 4.6。
""")

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. 环境检查

下面这格检查 SDK 和 API key。**没有 key 也能打开阅读本 notebook**——后续每个会调用 API 的单元格
都会礼貌跳过并提示你怎么配置；配好 key 后从头重跑即可真正执行。
""")

nb.code(
    "import os, json, subprocess, tempfile, shutil, time, threading\n"
    "from concurrent.futures import ThreadPoolExecutor\n"
    "\n"
    "READY = False\n"
    "client = None\n"
    "try:\n"
    "    import anthropic\n"
    "    if os.environ.get('ANTHROPIC_API_KEY'):\n"
    "        client = anthropic.Anthropic()  # 自动从 ANTHROPIC_API_KEY 读取凭证\n"
    "        READY = True\n"
    "        print('✅ anthropic SDK 已安装，API key 已配置，可以真实运行。')\n"
    "    else:\n"
    "        print('⚠️ 已安装 anthropic，但未设置 ANTHROPIC_API_KEY。')\n"
    "        print('   请先: export ANTHROPIC_API_KEY=\"sk-ant-...\"  然后重启内核重跑。')\n"
    "except ImportError:\n"
    "    print('⚠️ 未安装 anthropic SDK。请先: pip install anthropic  然后重启内核重跑。')\n"
    "\n"
    "# 初始化所有后续单元格会用到的共享变量（保证未配置 key 时也不会 NameError）\n"
    "MODELS = {'architect': 'claude-opus-4-8', 'coder': 'claude-sonnet-4-6', 'reviewer': 'claude-opus-4-8'}\n"
    "PRICING = {  # 每百万 token 的美元价格 (输入, 输出)\n"
    "    'claude-opus-4-8': (5.0, 25.0),\n"
    "    'claude-sonnet-4-6': (3.0, 15.0),\n"
    "    'claude-haiku-4-5': (1.0, 5.0),\n"
    "}\n"
    "plan = None; subtasks = []; REPO = None; coder_results = []; review = None\n"
    "print('使用的模型分工:', MODELS)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. 成本核算器 + 调用封装

每次调用模型都会返回 `response.usage`（输入/输出 token）。我们写一个 `UsageTracker` 把所有调用累加，
按角色和模型分别统计，最后算出真实美元成本。再写一个 `call_claude` 封装单次（非工具循环）调用。
""")

nb.code(
    "class UsageTracker:\n"
    "    def __init__(self):\n"
    "        self.calls = []          # 每条: (role, model, in_tok, out_tok)\n"
    "        self.lock = threading.Lock()  # 并行程序员会并发记账\n"
    "    def add(self, role, model, usage):\n"
    "        with self.lock:\n"
    "            self.calls.append((role, model,\n"
    "                               getattr(usage, 'input_tokens', 0),\n"
    "                               getattr(usage, 'output_tokens', 0)))\n"
    "    def cost(self):\n"
    "        total = 0.0\n"
    "        for role, model, it, ot in self.calls:\n"
    "            pin, pout = PRICING.get(model, (0, 0))\n"
    "            total += it / 1e6 * pin + ot / 1e6 * pout\n"
    "        return total\n"
    "    def report(self):\n"
    "        by_role = {}\n"
    "        for role, model, it, ot in self.calls:\n"
    "            r = by_role.setdefault(role, {'model': model, 'in': 0, 'out': 0, 'calls': 0})\n"
    "            r['in'] += it; r['out'] += ot; r['calls'] += 1\n"
    "        print(f'{\"角色\":<12}{\"模型\":<20}{\"调用\":<6}{\"输入tok\":<10}{\"输出tok\":<10}')\n"
    "        print('-' * 60)\n"
    "        for role, r in by_role.items():\n"
    "            print(f'{role:<12}{r[\"model\"]:<20}{r[\"calls\"]:<6}{r[\"in\"]:<10}{r[\"out\"]:<10}')\n"
    "        print('-' * 60)\n"
    "        print(f'总调用 {len(self.calls)} 次，估算成本 ≈ ${self.cost():.4f}')\n"
    "\n"
    "usage = UsageTracker()\n"
    "\n"
    "def call_claude(role, system, user, max_tokens=8000, thinking=False, output_schema=None):\n"
    "    # 单次调用封装。thinking=True 时用自适应思考（适合架构/审查这类需要推理的单次调用）。\n"
    "    kwargs = dict(model=MODELS[role], max_tokens=max_tokens,\n"
    "                  system=system, messages=[{'role': 'user', 'content': user}])\n"
    "    if thinking:\n"
    "        kwargs['thinking'] = {'type': 'adaptive'}\n"
    "    if output_schema is not None:\n"
    "        # 结构化输出：保证返回合法 JSON，省去解析烦恼\n"
    "        kwargs['output_config'] = {'format': {'type': 'json_schema', 'schema': output_schema}}\n"
    "    resp = client.messages.create(**kwargs)\n"
    "    usage.add(role, MODELS[role], resp.usage)\n"
    "    text = next((b.text for b in resp.content if b.type == 'text'), '')\n"
    "    return text, resp\n"
    "\n"
    "print('UsageTracker 与 call_claude 已就绪。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. 要交付的项目（功能需求）

我们让这个 AI 团队真实地实现一个小型 Python 工具库 **`textkit`**，包含三个函数：

- `slugify(text)` —— 把字符串转成 URL 友好的 slug（小写、空格变连字符、去掉非字母数字）
- `word_count(text)` —— 统计单词数
- `truncate(text, n)` —— 截断到 n 个字符，超出加 `...`

三个函数放在**互不重叠的文件**里（`textkit/slugify.py` 等），这样多个程序员可以**并行**实现而不冲突。
""")

nb.code(
    "FEATURE_REQUEST = (\n"
    "    '实现一个名为 textkit 的 Python 工具库，包含三个独立函数，每个放在自己的模块文件里：\\n'\n"
    "    '1) slugify(text: str) -> str：转小写，空白和下划线变为连字符 -，去掉非字母数字和连字符的字符，'\n"
    "    '合并连续连字符，去掉首尾连字符。\\n'\n"
    "    '2) word_count(text: str) -> int：返回按空白分割的单词数（空字符串返回 0）。\\n'\n"
    "    '3) truncate(text: str, n: int) -> str：若 len(text) <= n 原样返回；否则返回前 n 个字符再接 \"...\"。'\n"
    ")\n"
    "print(FEATURE_REQUEST)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. 架构师 (Opus 4.8)：把需求拆成带测试的子任务

架构师做一次**结构化输出**调用：返回一个 JSON，里面是子任务列表，每个子任务包含
模块文件名、函数签名、说明、以及一段**可运行的测试代码**（标准库 assert，通过时打印 `ALL TESTS PASSED`）。
程序员稍后要让这段测试通过。
""")

nb.code(
    "ARCHITECT_SCHEMA = {\n"
    "    'type': 'object',\n"
    "    'properties': {\n"
    "        'subtasks': {\n"
    "            'type': 'array',\n"
    "            'items': {\n"
    "                'type': 'object',\n"
    "                'properties': {\n"
    "                    'name': {'type': 'string'},\n"
    "                    'module_file': {'type': 'string', 'description': '如 textkit/slugify.py'},\n"
    "                    'function_signature': {'type': 'string'},\n"
    "                    'description': {'type': 'string'},\n"
    "                    'test_file': {'type': 'string', 'description': '如 tests/test_slugify.py'},\n"
    "                    'test_code': {'type': 'string',\n"
    "                                  'description': '完整可运行的测试脚本；末尾 print(\"ALL TESTS PASSED\")'},\n"
    "                },\n"
    "                'required': ['name', 'module_file', 'function_signature',\n"
    "                             'description', 'test_file', 'test_code'],\n"
    "                'additionalProperties': False,\n"
    "            },\n"
    "        }\n"
    "    },\n"
    "    'required': ['subtasks'],\n"
    "    'additionalProperties': False,\n"
    "}\n"
    "\n"
    "ARCHITECT_SYSTEM = (\n"
    "    '你是一名软件架构师。把功能需求拆成可并行实现的子任务，每个子任务对应一个独立模块文件，'\n"
    "    '文件之间不重叠以便并行开发。为每个子任务写一段独立可运行的测试脚本：'\n"
    "    'from textkit.<mod> import <fn> 后用 assert 覆盖正常与边界情况，全部通过时 print(\"ALL TESTS PASSED\")。'\n"
    ")\n"
    "\n"
    "if not READY:\n"
    "    print('⚠️ 未配置 API key，跳过架构师调用。配置后重跑即可看到真实拆解结果。')\n"
    "else:\n"
    "    text, _ = call_claude('architect', ARCHITECT_SYSTEM, FEATURE_REQUEST,\n"
    "                          output_schema=ARCHITECT_SCHEMA)\n"
    "    plan = json.loads(text)\n"
    "    subtasks = plan['subtasks']\n"
    "    print(f'架构师产出 {len(subtasks)} 个子任务:')\n"
    "    for st in subtasks:\n"
    "        print(f\"  • {st['name']:<12} -> {st['module_file']:<22} 测试: {st['test_file']}\")\n"
    "        print(f\"      签名: {st['function_signature']}\")"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 5. 建立真实 git 仓库，写入架构师产出的测试

我们建一个真实的本地 git 仓库，放好包结构 `textkit/__init__.py` 和架构师写的测试文件。
随后每个程序员会在**自己的 worktree** 里只实现自己那个模块文件。
""")

nb.code(
    "def git(repo, *args, check=True):\n"
    "    r = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True)\n"
    "    if check and r.returncode != 0:\n"
    "        raise RuntimeError(f'git {args} 失败: {r.stderr}')\n"
    "    return r.stdout.strip()\n"
    "\n"
    "if not READY or not subtasks:\n"
    "    print('⚠️ 跳过仓库初始化（需要先完成架构师拆解）。')\n"
    "else:\n"
    "    REPO = tempfile.mkdtemp(prefix='textkit_repo_')\n"
    "    git(REPO, 'init', '-q'); git(REPO, 'checkout', '-q', '-b', 'main')\n"
    "    git(REPO, 'config', 'user.email', 'team@example.com')\n"
    "    git(REPO, 'config', 'user.name', 'AI Team')\n"
    "    os.makedirs(os.path.join(REPO, 'textkit'), exist_ok=True)\n"
    "    os.makedirs(os.path.join(REPO, 'tests'), exist_ok=True)\n"
    "    open(os.path.join(REPO, 'textkit', '__init__.py'), 'w').close()\n"
    "    open(os.path.join(REPO, '.gitignore'), 'w').write('__pycache__/\\n*.pyc\\n')\n"
    "    for st in subtasks:\n"
    "        tp = os.path.join(REPO, st['test_file'])\n"
    "        os.makedirs(os.path.dirname(tp), exist_ok=True)\n"
    "        with open(tp, 'w') as f:\n"
    "            f.write(st['test_code'])\n"
    "    git(REPO, 'add', '-A'); git(REPO, 'commit', '-q', '-m', 'scaffold: package + tests from architect')\n"
    "    print('仓库已建于:', REPO)\n"
    "    print('首个提交:', git(REPO, 'log', '--oneline'))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 6. 程序员的工具：写文件 + 跑测试

每个程序员是一个真正的 **agent**：它能调用两个**工具**。我们用 Anthropic 的工具用法定义它们，
工具的**执行**在我们这边（在该程序员的 worktree 目录里）完成。
""")

nb.code(
    "CODER_TOOLS = [\n"
    "    {'name': 'write_file', 'description': '把内容写入工作区里的某个文件（覆盖）。',\n"
    "     'input_schema': {'type': 'object',\n"
    "        'properties': {'path': {'type': 'string', 'description': '相对工作区的路径，如 textkit/slugify.py'},\n"
    "                       'content': {'type': 'string'}},\n"
    "        'required': ['path', 'content']}},\n"
    "    {'name': 'run_tests', 'description': '运行本子任务的测试脚本，返回 stdout/stderr 与是否通过。',\n"
    "     'input_schema': {'type': 'object', 'properties': {}}},\n"
    "]\n"
    "\n"
    "def exec_write_file(workdir, path, content):\n"
    "    full = os.path.join(workdir, path)\n"
    "    os.makedirs(os.path.dirname(full), exist_ok=True)\n"
    "    with open(full, 'w') as f:\n"
    "        f.write(content)\n"
    "    return f'已写入 {path}（{len(content)} 字符）'\n"
    "\n"
    "def exec_run_tests(workdir, test_file):\n"
    "    r = subprocess.run(['python', test_file], cwd=workdir, capture_output=True, text=True, timeout=60)\n"
    "    passed = r.returncode == 0 and 'ALL TESTS PASSED' in r.stdout\n"
    "    out = (r.stdout + r.stderr).strip()[-1500:]\n"
    "    return passed, f'[{\"通过\" if passed else \"失败\"}]\\n{out}'\n"
    "\n"
    "print('程序员工具已定义: write_file, run_tests')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 7. 程序员 agent 的工具循环 (manual agentic loop)

核心模式：调用模型 → 若 `stop_reason == 'tool_use'`，执行它请求的工具，把**全部** `response.content`
追加回消息历史，再把 `tool_result` 作为新的 user 消息追加 → 循环，直到测试通过或达到上限。

> 这就是"自主 agent"的本质：模型决定下一步用什么工具，你的代码负责执行并把结果还给它。
""")

nb.code(
    "def coder_agent(workdir, subtask, max_turns=8):\n"
    "    name = subtask['name']\n"
    "    system = (\n"
    "        '你是一名 Python 程序员。只实现指定的模块文件，使其测试通过。'\n"
    "        '先用 write_file 写实现，再用 run_tests 验证；若失败，读报错、修正、再试。'\n"
    "        '不要修改测试文件。完成后简短说明你做了什么。'\n"
    "    )\n"
    "    user = (\n"
    "        f\"子任务: {name}\\n模块文件: {subtask['module_file']}\\n\"\n"
    "        f\"函数签名: {subtask['function_signature']}\\n说明: {subtask['description']}\\n\"\n"
    "        f\"测试文件: {subtask['test_file']}（已存在，运行 run_tests 即可）。请实现并让测试通过。\"\n"
    "    )\n"
    "    messages = [{'role': 'user', 'content': user}]\n"
    "    passed = False\n"
    "    for turn in range(max_turns):\n"
    "        resp = client.messages.create(model=MODELS['coder'], max_tokens=4000,\n"
    "                                       system=system, tools=CODER_TOOLS, messages=messages)\n"
    "        usage.add(f'coder:{name}', MODELS['coder'], resp.usage)\n"
    "        if resp.stop_reason != 'tool_use':\n"
    "            break  # 模型不再调用工具，认为它完成了\n"
    "        messages.append({'role': 'assistant', 'content': resp.content})  # 必须含全部内容\n"
    "        tool_results = []\n"
    "        for block in resp.content:\n"
    "            if block.type != 'tool_use':\n"
    "                continue\n"
    "            if block.name == 'write_file':\n"
    "                out = exec_write_file(workdir, block.input['path'], block.input['content'])\n"
    "                tool_results.append({'type': 'tool_result', 'tool_use_id': block.id, 'content': out})\n"
    "            elif block.name == 'run_tests':\n"
    "                ok, out = exec_run_tests(workdir, subtask['test_file'])\n"
    "                passed = passed or ok\n"
    "                tool_results.append({'type': 'tool_result', 'tool_use_id': block.id,\n"
    "                                     'content': out, 'is_error': not ok})\n"
    "        messages.append({'role': 'user', 'content': tool_results})\n"
    "        if passed:\n"
    "            # 再让模型收个尾（可选），然后跳出\n"
    "            break\n"
    "    # 最终以实际测试结果为准\n"
    "    final_ok, _ = exec_run_tests(workdir, subtask['test_file'])\n"
    "    return {'name': name, 'passed': final_ok, 'workdir': workdir, 'module_file': subtask['module_file']}\n"
    "\n"
    "print('coder_agent 工具循环已就绪。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 8. 并行执行：每个程序员一个真实 git worktree

`git worktree add` 为每个程序员开一个**独立的工作目录 + 分支**，彼此完全隔离。
我们用线程池让多个程序员 agent **真正并行**地各写各的模块。
""")

nb.code(
    "def make_worktree(repo, branch):\n"
    "    wt = repo + '__' + branch\n"
    "    git(repo, 'worktree', 'add', '-q', '-b', branch, wt, 'main')\n"
    "    return wt\n"
    "\n"
    "if not READY or not subtasks:\n"
    "    print('⚠️ 跳过并行实现（需要 API key 与架构师拆解）。')\n"
    "else:\n"
    "    worktrees = []\n"
    "    def work(st):\n"
    "        branch = 'feat-' + st['name'].replace('_', '-')\n"
    "        wt = make_worktree(REPO, branch)\n"
    "        worktrees.append((branch, wt))\n"
    "        print(f\"  🧑\\u200d💻 程序员开始: {st['name']}  (worktree {os.path.basename(wt)})\")\n"
    "        res = coder_agent(wt, st)\n"
    "        # 在该 worktree 分支提交实现\n"
    "        git(wt, 'add', '-A')\n"
    "        git(wt, 'commit', '-q', '-m', f\"feat: implement {st['name']}\", check=False)\n"
    "        print(f\"  {'✅' if res['passed'] else '❌'} 程序员完成: {st['name']}  测试{'通过' if res['passed'] else '未过'}\")\n"
    "        return res\n"
    "    t0 = time.time()\n"
    "    with ThreadPoolExecutor(max_workers=len(subtasks)) as pool:\n"
    "        coder_results = list(pool.map(work, subtasks))\n"
    "    print(f'\\n并行实现完成，耗时 {time.time()-t0:.1f}s；通过 '\n"
    "          f\"{sum(r['passed'] for r in coder_results)}/{len(coder_results)}\")"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 9. 合并协调员：把各分支合并到 main

因为每个程序员只碰自己的模块文件（互不重叠），合并是干净的。
""")

nb.code(
    "if not READY or not coder_results:\n"
    "    print('⚠️ 跳过合并。')\n"
    "else:\n"
    "    for branch, wt in worktrees:\n"
    "        out = git(REPO, 'merge', '--no-edit', branch, check=False)\n"
    "        print(f'  合并 {branch}: {\"冲突!\" if \"CONFLICT\" in out else \"OK\"}')\n"
    "    print('\\n合并后 textkit 目录内容:')\n"
    "    for f in sorted(os.listdir(os.path.join(REPO, 'textkit'))):\n"
    "        print('  textkit/' + f)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 10. 审查员 (Opus 4.8)：审查合并后的真实代码

审查员读合并后的全部实现代码，用**自适应思考**审查：指出问题或给出批准。这是一次真实的 Opus 调用。
""")

nb.code(
    "if not READY or not coder_results:\n"
    "    print('⚠️ 跳过审查。')\n"
    "else:\n"
    "    # 收集合并后的实现代码\n"
    "    code_blobs = []\n"
    "    for f in sorted(os.listdir(os.path.join(REPO, 'textkit'))):\n"
    "        if f.endswith('.py') and f != '__init__.py':\n"
    "            p = os.path.join(REPO, 'textkit', f)\n"
    "            code_blobs.append(f'# === textkit/{f} ===\\n' + open(p).read())\n"
    "    merged_code = '\\n\\n'.join(code_blobs)\n"
    "    REVIEW_SYSTEM = ('你是一名资深代码审查员。审查这些函数实现：正确性、边界情况、清晰度。'\n"
    "                     '简明指出任何问题；如果没有严重问题，回复以 APPROVED 开头。')\n"
    "    review, _ = call_claude('reviewer', REVIEW_SYSTEM, merged_code, thinking=True)\n"
    "    print('—— 审查意见 ——')\n"
    "    print(review)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 11. 测试员：在 main 上跑完整测试套件

合并后在主分支真实运行所有测试，这是开 PR 前的最后一道门。
""")

nb.code(
    "if not READY or not coder_results:\n"
    "    print('⚠️ 跳过最终测试。')\n"
    "else:\n"
    "    all_pass = True\n"
    "    for st in subtasks:\n"
    "        ok, out = exec_run_tests(REPO, st['test_file'])\n"
    "        all_pass = all_pass and ok\n"
    "        print(f\"  {'✅' if ok else '❌'} {st['test_file']}\")\n"
    "        if not ok:\n"
    "            print('     ', out.splitlines()[-1] if out else '')\n"
    "    print('\\n' + ('🎉 全部测试通过——可以开 PR 了！' if all_pass else '⛔ 有测试未通过。'))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 12. 真实的 token 与成本核算

这才是多智能体的关键问题——它每花一块钱赢不赢得过单 agent。下面用真实 `usage` 出一张账单。
""")

nb.code(
    "if not usage.calls:\n"
    "    print('⚠️ 还没有任何真实 API 调用（未配置 key 或未运行上面的步骤）。')\n"
    "else:\n"
    "    usage.report()"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 13. 清理临时仓库与 worktree
""")

nb.code(
    "if READY and REPO:\n"
    "    try:\n"
    "        for branch, wt in worktrees:\n"
    "            git(REPO, 'worktree', 'remove', wt, '--force', check=False)\n"
    "        shutil.rmtree(REPO, ignore_errors=True)\n"
    "        print('已清理临时仓库与 worktree。')\n"
    "    except Exception as e:\n"
    "        print('清理时出现小问题（可忽略）:', e)\n"
    "else:\n"
    "    print('无需清理。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 14. 动手扩展

1. **加第四个角色——文档员 (Haiku 4.5)**：审查通过后，让它读最终代码生成 README，计入成本，看是否划算。
2. **修复回路**：当某个程序员的测试最终没过时，把 `run_tests` 的报错连同审查意见再喂给它重试一轮。
3. **加 prompt 缓存**：架构师/审查员的 system 提示加 `cache_control`，多次运行省钱（见 Anthropic 文档）。
4. **真实评测**：把本团队接到一个真实的开源仓库 issue 上，对比单 agent 基线的通过率与 $ 成本。
5. **换模型做消融**：把程序员从 Sonnet 换成 Opus 或 Haiku，测质量与成本的权衡。
""")

nb.md(r"""
## 15. 从这个真实项目到工业级系统

你现在跑的已经是**真实的**多智能体团队了。要进一步工业化：

| 本教程 | 工业级 |
|---|---|
| 本地 `git worktree` + 线程池 | 每个程序员一个 **Daytona / 容器沙箱**，K8s 上每角色一个 Deployment |
| `print` 日志 + `UsageTracker` | **Langfuse** 的 role-tagged span + 每角色 token 核算 |
| 内存里传递子任务 | **A2A 协议**的类型化消息 + 文件/Redis 任务板 |
| textkit 玩具需求 | 真实 GitHub issue；在 **SWE-bench Pro** 上评测 pass@1 与 $/issue |
| 手写工具循环 | SDK 的 tool runner，或 **Managed Agents**（Anthropic 托管 agent 循环 + 沙箱） |

> 关键收获：**角色分工、并行隔离、工具循环、成本核算**——这套真实骨架你已经亲手跑通了。
> 把 `call_claude` 指向不同模型、把 worktree 换成真沙箱，它就能长成生产系统。
""")

nb.save("06_multi_agent_real_project.ipynb")
