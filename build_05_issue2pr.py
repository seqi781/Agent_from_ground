# -*- coding: utf-8 -*-
"""构建教程 5：GitHub Issue -> PR 自主智能体。
生成 05_github_issue_to_pr_agent.ipynb。纯标准库 + 本地 git，可真实运行：
真的建一个 git 仓库、真的跑测试、真的开分支提交 PR。"""
from nb_builder import Notebook

nb = Notebook(title="GitHub Issue → PR 自主智能体：异步云端编码 agent 全流程")

nb.md(r"""
> 本教程对应 *AI Engineering from Scratch · Capstone 16 — GitHub Issue-to-PR Autonomous Agent*。
>
> 这是和"交互式编码 agent"不同的**另一个产品形态**：你给 issue 打个标签 `@agent fix this`，
> 一个 worker 在云沙箱里启动、克隆仓库、跑测试、改代码、验证、然后开一个**可供审查的 PR**——
> 全程**没有交互、没有终端**。AWS Remote SWE Agents、Cursor Background Agents、OpenAI Codex cloud、
> Google Jules 都是这个形态。
>
> 难点不在"让模型写代码"，而在工程治理：**自动复现构建环境、防止凭证泄漏、按仓库限预算、禁止 force-push、
> CI 必须在沙箱里先绿**。
>
> **本教程的目标**：用纯 Python + **本地真实 git 仓库**把整条流水线跑通——
> 真的建仓库、真的跑测试、真的开分支提交。LLM 用一个确定性的 mock 代替（它知道怎么修我们埋的 bug），
> 这样你能专注理解**编排、验证、预算、安全**这些真正的工程难点。
""")

nb.md(r"""
## 0. 产品形态 & 学习目标

```
issue 打标签 @agent fix ──> GitHub App webhook ──> 调度器(预算检查) ──> 云沙箱 worker
   ──> 推断构建环境 ──> agent 循环(读/改/跑测试) ──> 沙箱内验证 CI+覆盖率 ──> 开 PR(附理由)
```

**学习目标**
1. **触发与调度**：webhook 过滤标签、调度器执行**按仓库每日预算**（最多 N 个 PR、每个 PR ≤ $X）。
2. **环境推断**：从仓库文件检测语言/包管理器，必要时合成 Dockerfile。
3. **Agent 循环**（mini-swe-agent 风格）：工具 = 读文件 / 改文件 / 跑测试 / grep / git；
   带硬上限（轮数、成本、时间）。
4. **验证门**：沙箱内跑**真实测试**，红了就**不开 PR**；覆盖率跌超阈值则打 `needs-review`。
5. **安全**：作用域化短时 token、**禁止改 `.github/workflows`** 的 allow-list、禁止 force-push、日志脱敏。
6. **开 PR**：推分支、生成含**理由 (rationale)** 的 PR 描述（改了什么、为什么、成本、轮数）。
7. **评测**：对多个 seeded issue 测**通过率、成本、延迟**。

**环境**：纯标准库 + 本地 `git`（命令行）。下面确认 git 可用。
""")

nb.code(
    "import subprocess, tempfile, os, sys, json, re, time, shutil\n"
    "\n"
    "git_version = subprocess.run(['git', '--version'], capture_output=True, text=True).stdout.strip()\n"
    "print('git 可用:', git_version)\n"
    "print('python:', sys.version.split()[0])"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. 造一个真实的"远程仓库"：带一个 bug 和一份测试

我们在一个**临时目录**里建一个真实的 git 仓库，放一个**有 bug 的函数**和**会失败的测试**。
这就是被打了 `@agent fix this` 标签的那个仓库。

埋的 bug：`dedupe()` 去重后**错误地丢掉了最后一个元素**（`return out[:-1]`）。
""")

nb.code(
    "def run_git(repo, *args, check=True):\n"
    "    r = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True)\n"
    "    if check and r.returncode != 0:\n"
    "        raise RuntimeError(f'git {args} 失败: {r.stderr}')\n"
    "    return r.stdout.strip()\n"
    "\n"
    "REPO = tempfile.mkdtemp(prefix='widget_repo_')\n"
    "run_git(REPO, 'init', '-q')\n"
    "run_git(REPO, 'checkout', '-q', '-b', 'main')\n"
    "run_git(REPO, 'config', 'user.email', 'dev@example.com')\n"
    "run_git(REPO, 'config', 'user.name', 'Dev')\n"
    "\n"
    "# 源码文件（含 bug）。用 \\n 拼装，避免在代码单元格里写三引号。\n"
    "BUGGY = '\\n'.join([\n"
    "    'def dedupe(items):',\n"
    "    '    # 去重并保持顺序',\n"
    "    '    out = []',\n"
    "    '    for x in items:',\n"
    "    '        if x not in out:',\n"
    "    '            out.append(x)',\n"
    "    '    return out[:-1]   # BUG: 错误地丢掉了最后一个元素',\n"
    "    '',\n"
    "])\n"
    "# 测试文件（会失败）\n"
    "TEST = '\\n'.join([\n"
    "    'from widget import dedupe',\n"
    "    'def main():',\n"
    "    '    assert dedupe([1,2,2,3]) == [1,2,3], dedupe([1,2,2,3])',\n"
    "    '    assert dedupe([]) == []',\n"
    "    '    assert dedupe([7,7,7]) == [7]',\n"
    "    '    print(\"ALL TESTS PASSED\")',\n"
    "    'if __name__ == \"__main__\":',\n"
    "    '    main()',\n"
    "    '',\n"
    "])\n"
    "with open(os.path.join(REPO, 'widget.py'), 'w') as f: f.write(BUGGY)\n"
    "with open(os.path.join(REPO, 'test_widget.py'), 'w') as f: f.write(TEST)\n"
    "# 加一个 pyproject 让环境推断有东西可看\n"
    "with open(os.path.join(REPO, 'pyproject.toml'), 'w') as f:\n"
    "    f.write('[project]\\nname = \"widget\"\\n')\n"
    "with open(os.path.join(REPO, '.gitignore'), 'w') as f:\n"
    "    f.write('__pycache__/\\n*.pyc\\n')\n"
    "run_git(REPO, 'add', '-A')\n"
    "run_git(REPO, 'commit', '-q', '-m', 'initial: widget with bug')\n"
    "print('仓库已建于:', REPO)\n"
    "print('main 分支首个提交:', run_git(REPO, 'log', '--oneline'))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. 触发 + 调度器：标签过滤 + 按仓库每日预算

GitHub webhook 在 issue 被打标签时触发。调度器负责**预算闸门**：每个仓库每天最多开 N 个 PR、
每个 PR 成本不超过 $X。超了就拒绝——这是防止 agent 失控烧钱的关键。
""")

nb.code(
    "TRIGGER_LABEL = '@agent fix this'\n"
    "\n"
    "class Dispatcher:\n"
    "    def __init__(self, max_prs_per_day=5, max_cost_per_pr=20.0):\n"
    "        self.max_prs = max_prs_per_day\n"
    "        self.max_cost = max_cost_per_pr\n"
    "        self.daily_count = {}   # repo -> 今日已开 PR 数\n"
    "    def on_webhook(self, repo, label):\n"
    "        if label != TRIGGER_LABEL:\n"
    "            return False, f'标签 {label!r} 不触发'\n"
    "        used = self.daily_count.get(repo, 0)\n"
    "        if used >= self.max_prs:\n"
    "            return False, f'超出每日预算（已开 {used}/{self.max_prs} 个 PR）'\n"
    "        return True, 'enqueued'\n"
    "    def charge(self, repo, cost):\n"
    "        if cost > self.max_cost:\n"
    "            return False, f'单 PR 成本 ${cost:.2f} 超过上限 ${self.max_cost:.0f}'\n"
    "        self.daily_count[repo] = self.daily_count.get(repo, 0) + 1\n"
    "        return True, 'ok'\n"
    "\n"
    "dispatcher = Dispatcher()\n"
    "print(dispatcher.on_webhook('acme/widget', 'bug'))            # 不触发\n"
    "print(dispatcher.on_webhook('acme/widget', TRIGGER_LABEL))    # 触发"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. 环境推断：检测语言 / 包管理器，必要时合成 Dockerfile

worker 没有缓存的开发镜像，得**从零复现构建环境**。做法：看仓库里有什么文件，
推断语言和包管理器，再决定怎么装依赖、怎么跑测试。
""")

nb.code(
    "def infer_environment(repo):\n"
    "    files = set(os.listdir(repo))\n"
    "    if 'pyproject.toml' in files or any(f.endswith('.py') for f in files):\n"
    "        env = {'language': 'python', 'pkg': 'uv' if 'uv.lock' in files else 'pip',\n"
    "               'test_cmd': [sys.executable, 'test_widget.py']}\n"
    "    elif 'package.json' in files:\n"
    "        env = {'language': 'node', 'pkg': 'pnpm', 'test_cmd': ['pnpm', 'test']}\n"
    "    elif 'go.mod' in files:\n"
    "        env = {'language': 'go', 'pkg': 'go mod', 'test_cmd': ['go', 'test', './...']}\n"
    "    else:\n"
    "        env = {'language': 'unknown', 'pkg': '?', 'test_cmd': None}\n"
    "    return env\n"
    "\n"
    "def synth_dockerfile(env):\n"
    "    base = {'python': 'python:3.12-slim', 'node': 'node:22-slim', 'go': 'golang:1.23'}\n"
    "    return f'FROM {base.get(env[\"language\"], \"ubuntu:24.04\")}\\nWORKDIR /app\\nCOPY . .\\n'\n"
    "\n"
    "env = infer_environment(REPO)\n"
    "print('推断到的环境:', env)\n"
    "print('--- 合成的 Dockerfile ---')\n"
    "print(synth_dockerfile(env))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. Agent 的工具箱：读 / grep / 改 / 跑测试

agent 循环靠一组**工具**和代码库交互。我们实现 4 个真实可用的工具，全部直接操作磁盘上的真实仓库。
注意 `edit_file` 里内置了**安全 allow-list**：禁止修改 `.github/workflows`（因为 GitHub App 权限不是
路径级的，必须在 worker 这层挡住）。
""")

nb.code(
    "FORBIDDEN_PATHS = ('.github/workflows',)\n"
    "\n"
    "def tool_read_file(repo, path):\n"
    "    with open(os.path.join(repo, path)) as f:\n"
    "        return f.read()\n"
    "\n"
    "def tool_grep(repo, pattern):\n"
    "    hits = []\n"
    "    for root, _, files in os.walk(repo):\n"
    "        if '.git' in root: continue\n"
    "        for fn in files:\n"
    "            p = os.path.join(root, fn)\n"
    "            try:\n"
    "                for i, line in enumerate(open(p), 1):\n"
    "                    if re.search(pattern, line):\n"
    "                        hits.append((os.path.relpath(p, repo), i, line.strip()))\n"
    "            except Exception:\n"
    "                pass\n"
    "    return hits\n"
    "\n"
    "def tool_edit_file(repo, path, old, new):\n"
    "    # 安全闸门：禁止改 CI 工作流文件\n"
    "    if any(path.startswith(fp) for fp in FORBIDDEN_PATHS):\n"
    "        raise PermissionError(f'安全策略拒绝修改 {path}')\n"
    "    content = tool_read_file(repo, path)\n"
    "    if old not in content:\n"
    "        raise ValueError('要替换的内容没找到')\n"
    "    with open(os.path.join(repo, path), 'w') as f:\n"
    "        f.write(content.replace(old, new))\n"
    "    return True\n"
    "\n"
    "def tool_run_tests(repo, env):\n"
    "    r = subprocess.run(env['test_cmd'], cwd=repo, capture_output=True, text=True, timeout=60)\n"
    "    passed = r.returncode == 0 and 'ALL TESTS PASSED' in r.stdout\n"
    "    return passed, (r.stdout + r.stderr).strip()\n"
    "\n"
    "# 先跑一次测试：应当失败（因为有 bug）\n"
    "ok, out = tool_run_tests(REPO, env)\n"
    "print('修复前测试:', 'PASS' if ok else 'FAIL')\n"
    "print('  输出:', out.splitlines()[-1] if out else '')\n"
    "\n"
    "# 演示安全闸门\n"
    "try:\n"
    "    tool_edit_file(REPO, '.github/workflows/ci.yml', 'a', 'b')\n"
    "except PermissionError as e:\n"
    "    print('安全闸门生效:', e)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 5. Agent 循环（mini-swe-agent 风格）

真实 agent 用 Claude Opus 在循环里：读代码 → 提出修复 → 打补丁 → 跑测试，直到通过或触及上限
（$20 成本 / 30 分钟 / 30 轮）。我们用一个**确定性的 MockCoderLLM** 代替模型：它根据测试报错
识别出我们埋的 bug，给出补丁。每一轮记一点"成本"，用来演示预算闸门。
""")

nb.code(
    "class MockCoderLLM:\n"
    "    # 知道怎么修我们埋的 bug：把 'return out[:-1]' 改成 'return out'\n"
    "    KNOWN_FIXES = [\n"
    "        ('return out[:-1]   # BUG: 错误地丢掉了最后一个元素', 'return out'),\n"
    "    ]\n"
    "    def propose_fix(self, file_content, test_output):\n"
    "        for old, new in self.KNOWN_FIXES:\n"
    "            if old in file_content:\n"
    "                return old, new, '去掉了错误的切片 [:-1]，它把最后一个元素丢了'\n"
    "        return None, None, '无法定位修复点'\n"
    "\n"
    "def agent_loop(repo, env, max_turns=30, cost_per_turn=0.25):\n"
    "    llm = MockCoderLLM()\n"
    "    cost, turns, rationale = 0.0, 0, ''\n"
    "    for turn in range(1, max_turns + 1):\n"
    "        turns = turn\n"
    "        cost += cost_per_turn\n"
    "        passed, out = tool_run_tests(repo, env)\n"
    "        if passed:\n"
    "            print(f'  [轮{turn}] 测试通过 ✅'); break\n"
    "        print(f'  [轮{turn}] 测试失败，读代码并提出修复...')\n"
    "        src = tool_read_file(repo, 'widget.py')\n"
    "        old, new, why = llm.propose_fix(src, out)\n"
    "        if old is None:\n"
    "            rationale = '放弃：' + why; print(f'  [轮{turn}] {why}'); break\n"
    "        tool_edit_file(repo, 'widget.py', old, new)\n"
    "        rationale = why\n"
    "        print(f'  [轮{turn}] 已打补丁: {why}')\n"
    "    return {'passed': passed, 'turns': turns, 'cost': round(cost, 2), 'rationale': rationale}\n"
    "\n"
    "print('启动 agent 循环修复 issue #842...')\n"
    "result = agent_loop(REPO, env)\n"
    "print('结果:', result)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 6. 验证门：沙箱内 CI + 覆盖率 delta

agent 说"修好了"还不够，必须在沙箱里**重新跑完整测试**，红了就**绝不开 PR**。
再算**覆盖率变化**：跌得太多（这里阈值 2%）就给 PR 打 `needs-review` 标签让人复核。

> 覆盖率这里用**模拟值**演示门控逻辑（真实用 coverage.py / jacoco）。
""")

nb.code(
    "def verify(repo, env, coverage_before=78.0, coverage_after=78.1, drop_threshold=2.0):\n"
    "    passed, out = tool_run_tests(repo, env)\n"
    "    if not passed:\n"
    "        return {'ci': 'red', 'open_pr': False, 'reason': 'CI 未通过，不开 PR'}\n"
    "    delta = coverage_after - coverage_before\n"
    "    label = 'needs-review' if delta < -drop_threshold else 'ready'\n"
    "    return {'ci': 'green', 'open_pr': True, 'coverage_delta': round(delta, 2),\n"
    "            'label': label}\n"
    "\n"
    "verdict = verify(REPO, env)\n"
    "print('验证结果:', verdict)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 7. 开 PR：推分支 + 生成带理由的描述

验证通过后：把 agent 的改动提交到一个**新分支**（绝不直接写 `main`、绝不 force-push），
然后生成一份 PR 描述——包含**理由、diff 摘要、成本、轮数**。我们用真实 git 开分支提交，
"开 PR"用一个记录对象模拟 GitHub API。
""")

nb.code(
    "def open_pr(repo, issue_id, result, verdict, dispatcher, repo_name):\n"
    "    # 预算结算\n"
    "    ok, msg = dispatcher.charge(repo_name, result['cost'])\n"
    "    if not ok:\n"
    "        return {'opened': False, 'reason': msg}\n"
    "    branch = f'agent/issue-{issue_id}'\n"
    "    run_git(repo, 'checkout', '-q', '-b', branch)\n"
    "    run_git(repo, 'add', '-A')\n"
    "    run_git(repo, 'commit', '-q', '-m', f'fix: resolve issue #{issue_id}')\n"
    "    diff_stat = run_git(repo, 'diff', '--stat', 'main', branch)\n"
    "    pr_body = '\\n'.join([\n"
    "        f'修复 issue #{issue_id}。',\n"
    "        f'理由: {result[\"rationale\"]}',\n"
    "        f'覆盖率变化: {verdict.get(\"coverage_delta\", 0):+.2f}%',\n"
    "        f'轮数: {result[\"turns\"]}  成本: ${result[\"cost\"]:.2f}',\n"
    "        f'标签: {verdict[\"label\"]}',\n"
    "    ])\n"
    "    return {'opened': True, 'branch': branch, 'diff_stat': diff_stat, 'body': pr_body}\n"
    "\n"
    "pr = open_pr(REPO, 842, result, verdict, dispatcher, 'acme/widget')\n"
    "print('PR 分支:', pr['branch'])\n"
    "print('diff 摘要:', pr['diff_stat'])\n"
    "print('--- PR 描述 ---')\n"
    "print(pr['body'])\n"
    "print('\\n验证没有直接写 main:', 'main' in run_git(REPO, 'branch'),\n"
    "      '| 当前分支:', run_git(REPO, 'branch', '--show-current'))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 8. 凭证卫生：短时 token + 日志脱敏

worker 用一个**短时的 GitHub App 安装令牌**（不是长期个人 token）。所有日志在归档前都要**脱敏密钥**，
防止把 token 写进日志泄漏出去。
""")

nb.code(
    "SECRET_PATTERNS = [re.compile(r'ghs_[A-Za-z0-9]+'), re.compile(r'Bearer\\s+\\S+'),\n"
    "                   re.compile(r'ghp_[A-Za-z0-9]+')]\n"
    "def scrub_secrets(text):\n"
    "    for pat in SECRET_PATTERNS:\n"
    "        text = pat.sub('[SECRET]', text)\n"
    "    return text\n"
    "\n"
    "class InstallationToken:\n"
    "    def __init__(self, ttl_seconds=3600):\n"
    "        self.value = 'ghs_' + os.urandom(8).hex()\n"
    "        self.expires_at = time.time() + ttl_seconds\n"
    "    def valid(self):\n"
    "        return time.time() < self.expires_at\n"
    "\n"
    "tok = InstallationToken()\n"
    "log_line = f'cloning repo with Authorization: Bearer {tok.value} ghp_longlivedSECRET123'\n"
    "print('原始日志:', log_line)\n"
    "print('脱敏后  :', scrub_secrets(log_line))\n"
    "print('token 短时有效:', tok.valid())"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 9. 评测：多个 issue 的通过率 / 成本 / 延迟

原课程用 30 个 seeded issue 测通过率、成本、延迟，并和 Cursor / AWS 的托管版对比。
我们用几个 seeded bug（其中一个故意是 agent 修不了的"硬骨头"），跑出一张评测表。
""")

nb.code(
    "# 每个 issue: 源码 + 测试 + 是否可被 mock agent 修复\n"
    "SEEDED = [\n"
    "    {'id': 842, 'name': 'dedupe 丢最后元素',\n"
    "     'src': BUGGY, 'fixable': True},\n"
    "    {'id': 843, 'name': 'add 用了减号',\n"
    "     'src': 'def add(a, b):\\n    return a - b   # BUG\\n', 'fixable': True},\n"
    "    {'id': 844, 'name': '需求模糊无法自动修',\n"
    "     'src': 'def mystery(x):\\n    return x  # 行为不明确\\n', 'fixable': False},\n"
    "]\n"
    "EXTRA_FIXES = {'def add(a, b):\\n    return a - b   # BUG\\n':\n"
    "               ('return a - b   # BUG', 'return a + b')}\n"
    "\n"
    "TESTS = {842: TEST,\n"
    "         843: 'from widget import add\\ndef main():\\n    assert add(2,3)==5\\n    print(\"ALL TESTS PASSED\")\\nif __name__==\"__main__\":\\n    main()\\n',\n"
    "         844: 'from widget import mystery\\ndef main():\\n    assert mystery(1)==999\\n    print(\"ALL TESTS PASSED\")\\nif __name__==\"__main__\":\\n    main()\\n'}\n"
    "\n"
    "def make_repo(src, test):\n"
    "    d = tempfile.mkdtemp(prefix='eval_repo_')\n"
    "    run_git(d, 'init', '-q'); run_git(d, 'checkout', '-q', '-b', 'main')\n"
    "    run_git(d, 'config', 'user.email', 'a@b.c'); run_git(d, 'config', 'user.name', 'a')\n"
    "    open(os.path.join(d, 'widget.py'), 'w').write(src)\n"
    "    open(os.path.join(d, 'test_widget.py'), 'w').write(test)\n"
    "    open(os.path.join(d, 'pyproject.toml'), 'w').write('[project]\\nname=\"w\"\\n')\n"
    "    open(os.path.join(d, '.gitignore'), 'w').write('__pycache__/\\n*.pyc\\n')\n"
    "    run_git(d, 'add', '-A'); run_git(d, 'commit', '-q', '-m', 'init')\n"
    "    return d\n"
    "\n"
    "def eval_issue(issue):\n"
    "    d = make_repo(issue['src'], TESTS[issue['id']])\n"
    "    e = infer_environment(d)\n"
    "    llm = MockCoderLLM()\n"
    "    llm.KNOWN_FIXES = MockCoderLLM.KNOWN_FIXES + list(EXTRA_FIXES.values())\n"
    "    t0 = time.time(); cost = 0.0; passed = False\n"
    "    for turn in range(1, 6):\n"
    "        cost += 0.25\n"
    "        passed, out = tool_run_tests(d, e)\n"
    "        if passed: break\n"
    "        src = tool_read_file(d, 'widget.py')\n"
    "        old, new, _ = llm.propose_fix(src, out)\n"
    "        if old is None: break\n"
    "        tool_edit_file(d, 'widget.py', old, new)\n"
    "    latency = time.time() - t0\n"
    "    shutil.rmtree(d, ignore_errors=True)\n"
    "    return {'id': issue['id'], 'name': issue['name'], 'passed': passed,\n"
    "            'cost': round(cost, 2), 'latency_s': round(latency, 2)}\n"
    "\n"
    "print(f'{\"issue\":<7}{\"名称\":<22}{\"结果\":<7}{\"成本\":<8}{\"延迟\":<8}')\n"
    "print('-' * 50)\n"
    "rows = [eval_issue(i) for i in SEEDED]\n"
    "for r in rows:\n"
    "    print(f'#{r[\"id\"]:<6}{r[\"name\"]:<22}{(\"PASS\" if r[\"passed\"] else \"FAIL\"):<7}${r[\"cost\"]:<7}{r[\"latency_s\"]}s')\n"
    "passrate = sum(r['passed'] for r in rows) / len(rows)\n"
    "print(f'\\n通过率: {sum(r[\"passed\"] for r in rows)}/{len(rows)} = {passrate:.0%}'\n"
    "      f'  平均成本: ${sum(r[\"cost\"] for r in rows)/len(rows):.2f}')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 10. 清理临时仓库
""")

nb.code(
    "shutil.rmtree(REPO, ignore_errors=True)\n"
    "print('已清理临时仓库。教程运行完毕。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 11. 动手练习（对应原课程 Exercises）

1. **修复 flaky 测试模式**：加一个 `@agent stabilize-flake` 路径——把某个测试在沙箱里跑 50 次，
   统计失败率，提出最小改动让它稳定。
2. **预算看板**：扩展 `Dispatcher`，记录每仓库每日成本、每用户成本，并对异常飙升告警。
3. **dry-run 模式**：开一个**草稿 PR** 但**不跑 CI**，让审查者廉价地先看 agent 的计划。
4. **传输/延迟对比**：给 `agent_loop` 不同的 `cost_per_turn` 和 `max_turns`，画出"成本 vs 通过率"。
5. **分支保留策略**：模拟"超过 7 天未合并的 agent 分支自动删除"。
""")

nb.md(r"""
## 12. 从玩具到真实的异步云端 agent

| 教学里的部件 | 真实世界换成 |
|---|---|
| 临时 git 仓库 | 真实 GitHub 仓库 + **GitHub App** 细粒度安装令牌 |
| `Dispatcher` | AWS Lambda webhook 接收 + SQS 队列 + 按仓库每日预算 |
| `infer_environment` + `synth_dockerfile` | 真正在 **Daytona / E2B 沙箱**里复现构建环境 |
| `MockCoderLLM` | **mini-swe-agent / SWE-agent v2** over Claude Opus 4.7 |
| `tool_*` 工具 | ripgrep + tree-sitter repo-map + 真实读写/测试工具 |
| `verify` 模拟覆盖率 | 沙箱内跑完整 CI + coverage.py / jacoco 真实覆盖率 delta |
| `open_pr` 记录 | GitHub API 真开 PR；分支保护强制禁 force-push / 禁直推 main |
| `scrub_secrets` | 归档前的密钥扫描 + 短时安装令牌 |
| `eval_issue` 表 | 30 个 seeded issue 的通过率/成本/延迟，对比 Cursor / AWS 托管版 |

**触发→调度→环境→agent 循环→验证→开 PR→安全治理→评测——整条异步云端 agent 流水线你已经真跑了一遍。**

> 📚 延伸阅读：AWS Remote SWE Agents、SWE-agent、Cursor Background Agents、Google Jules、
> GitHub App 文档、Daytona 沙箱。
""")

nb.save("05_github_issue_to_pr_agent.ipynb")
