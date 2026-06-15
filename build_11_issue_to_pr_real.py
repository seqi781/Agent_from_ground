# -*- coding: utf-8 -*-
"""构建教程 11（真实版）：真实 Claude agent 在真实 git 仓库上读 issue、改代码、跑测试、开 PR。
生成 11_issue_to_pr_real.ipynb。
需要: pip install anthropic + ANTHROPIC_API_KEY（agent 会花钱）；开真 PR 还需 gh + 一个你有权限的远程仓库。
没配也能阅读——每个需要依赖/key 的单元格都会礼貌跳过并提示。"""
from nb_builder import Notebook

nb = Notebook(title="Issue→PR（真实版）：真实 Claude agent 在真实 git 仓库上修 bug 并开 PR")

nb.md(r"""
> 这是教程 5《Issue→PR 异步 agent》的**真实版**。教程 5 用 mock 把流程跑通；本教程接上**真实的 Claude**：
> 一个真正的 **agent**（带工具循环）在一个**真实的 git 仓库**里读取 issue、读代码、**真实地修改文件**、
> **真实地跑测试**验证，然后用真实 `git` 开分支提交，最后用 `gh` **开一个真实的 PR**。
>
> **环境**：`pip install anthropic` + `ANTHROPIC_API_KEY`（agent 修 bug，花钱）。
> 开**真**PR 还需要 `gh`（GitHub CLI）已登录 + 一个你有写权限的远程仓库——没有的话本教程会
> 在一个**本地演示仓库**上完成"修 bug + 提交 + 生成 PR 内容"，并打印开真 PR 的确切命令。
""")

nb.md(r"""
## 0. 依赖 / key / gh 检查
""")

nb.code(
    "import os, json, subprocess, tempfile, shutil\n"
    "READY = False; client = None\n"
    "try:\n"
    "    import anthropic\n"
    "    if os.environ.get('ANTHROPIC_API_KEY'):\n"
    "        client = anthropic.Anthropic(); READY = True\n"
    "        print('✅ anthropic + key 就绪：agent 可真实修 bug。')\n"
    "    else:\n"
    "        print('⚠️ 未设置 ANTHROPIC_API_KEY（agent 部分会跳过）。')\n"
    "except ImportError:\n"
    "    print('⚠️ 未安装 anthropic（agent 部分会跳过）。')\n"
    "\n"
    "def have_gh():\n"
    "    if not shutil.which('gh'):\n"
    "        return False\n"
    "    return subprocess.run(['gh','auth','status'], capture_output=True).returncode == 0\n"
    "HAVE_GH = have_gh()\n"
    "print('gh 已登录:', HAVE_GH, '（开真 PR 需要它 + 一个你有写权限的远程仓库）')\n"
    "MODEL = 'claude-sonnet-4-6'   # 编码 agent 用 Sonnet，性价比高；可改 claude-opus-4-8\n"
    "PRICING = {'claude-opus-4-8':(5.0,25.0),'claude-sonnet-4-6':(3.0,15.0),'claude-haiku-4-5':(1.0,5.0)}\n"
    "_calls = []\n"
    "REPO = None; pr_body = None"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. 建一个真实仓库 + 一个真实的 bug + 失败的测试（模拟被打标签的 issue）

真实场景里这是 GitHub 上一个被打了 `@agent fix` 标签的仓库。这里我们在本地真实地造一个：
`stats.py` 里的 `average()` 在空列表上会崩溃（除零），测试覆盖了这个边界。
""")

nb.code(
    "def git(repo, *a, check=True):\n"
    "    r = subprocess.run(['git','-C',repo,*a], capture_output=True, text=True)\n"
    "    if check and r.returncode!=0: raise RuntimeError(f'git {a} 失败: {r.stderr}')\n"
    "    return r.stdout.strip()\n"
    "\n"
    "ISSUE = '#1 average() 在传入空列表时抛 ZeroDivisionError，应改为返回 0.0。'\n"
    "BUGGY = '\\n'.join([\n"
    "    'def average(nums):',\n"
    "    '    # 计算平均值',\n"
    "    '    return sum(nums) / len(nums)   # BUG: 空列表会除零',\n"
    "    '',\n"
    "])\n"
    "TEST = '\\n'.join([\n"
    "    'from stats import average',\n"
    "    'def main():',\n"
    "    '    assert average([2, 4, 6]) == 4',\n"
    "    '    assert average([]) == 0.0   # 边界: 空列表',\n"
    "    '    print(\"ALL TESTS PASSED\")',\n"
    "    'if __name__ == \"__main__\":',\n"
    "    '    main()',\n"
    "    '',\n"
    "])\n"
    "\n"
    "REPO = tempfile.mkdtemp(prefix='issue2pr_')\n"
    "git(REPO,'init','-q'); git(REPO,'checkout','-q','-b','main')\n"
    "git(REPO,'config','user.email','agent@example.com'); git(REPO,'config','user.name','AI Agent')\n"
    "open(os.path.join(REPO,'stats.py'),'w').write(BUGGY)\n"
    "open(os.path.join(REPO,'test_stats.py'),'w').write(TEST)\n"
    "open(os.path.join(REPO,'.gitignore'),'w').write('__pycache__/\\n*.pyc\\n')\n"
    "git(REPO,'add','-A'); git(REPO,'commit','-q','-m','initial: stats with bug')\n"
    "print('仓库:', REPO)\n"
    "print('Issue:', ISSUE)\n"
    "r = subprocess.run(['python','test_stats.py'], cwd=REPO, capture_output=True, text=True)\n"
    "print('修复前测试:', 'PASS' if r.returncode==0 else 'FAIL ->', r.stderr.strip().splitlines()[-1] if r.returncode else '')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. agent 的真实工具：读文件 / 改文件 / 跑测试

和教程 6 一样，agent 是一个带工具循环的真 agent。工具在我们这边执行（在真实仓库目录里）。
""")

nb.code(
    "TOOLS = [\n"
    "    {'name':'read_file','description':'读取仓库内某文件内容。',\n"
    "     'input_schema':{'type':'object','properties':{'path':{'type':'string'}},'required':['path']}},\n"
    "    {'name':'write_file','description':'把内容写入仓库内某文件（覆盖）。',\n"
    "     'input_schema':{'type':'object','properties':{'path':{'type':'string'},'content':{'type':'string'}},\n"
    "                     'required':['path','content']}},\n"
    "    {'name':'run_tests','description':'运行测试脚本，返回输出与是否通过。',\n"
    "     'input_schema':{'type':'object','properties':{}}},\n"
    "]\n"
    "FORBIDDEN = ('.github/workflows',)   # 安全 allow-list：禁止改 CI 工作流\n"
    "def t_read(repo, path):\n"
    "    return open(os.path.join(repo, path)).read()\n"
    "def t_write(repo, path, content):\n"
    "    if any(path.startswith(f) for f in FORBIDDEN):\n"
    "        return f'安全策略拒绝修改 {path}'\n"
    "    open(os.path.join(repo, path),'w').write(content); return f'已写入 {path}'\n"
    "def t_runtests(repo):\n"
    "    r = subprocess.run(['python','test_stats.py'], cwd=repo, capture_output=True, text=True, timeout=60)\n"
    "    ok = r.returncode==0 and 'ALL TESTS PASSED' in r.stdout\n"
    "    return ok, (r.stdout+r.stderr).strip()[-800:]\n"
    "print('工具已就绪: read_file, write_file, run_tests（含禁改 .github/workflows 的安全闸门）')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. 真实的 agent 工具循环：读 issue → 改代码 → 跑测试

真实的 Claude 在循环里自己决定：读哪个文件、怎么改、何时跑测试。我们把工具结果喂回去，直到测试通过。
""")

nb.code(
    "def fix_agent(repo, issue, max_turns=8):\n"
    "    system = ('你是一名自主修 bug 的编码 agent。读取相关文件，修改实现使测试通过；'\n"
    "              '不要修改测试文件。用 run_tests 验证。完成后用一句话说明你改了什么及原因（理由会进 PR）。')\n"
    "    messages = [{'role':'user','content':f'仓库里有个 issue 需要修复：\\n{issue}\\n请修复并让测试通过。'}]\n"
    "    rationale = ''\n"
    "    for _ in range(max_turns):\n"
    "        resp = client.messages.create(model=MODEL, max_tokens=2000, system=system,\n"
    "                                       tools=TOOLS, messages=messages)\n"
    "        _calls.append((MODEL, resp.usage.input_tokens, resp.usage.output_tokens))\n"
    "        # 收集本轮的文字说明当作 rationale\n"
    "        txt = ' '.join(b.text for b in resp.content if b.type=='text').strip()\n"
    "        if txt: rationale = txt\n"
    "        if resp.stop_reason != 'tool_use':\n"
    "            break\n"
    "        messages.append({'role':'assistant','content':resp.content})\n"
    "        results = []\n"
    "        for b in resp.content:\n"
    "            if b.type != 'tool_use': continue\n"
    "            if b.name=='read_file':\n"
    "                out = t_read(repo, b.input['path'])\n"
    "            elif b.name=='write_file':\n"
    "                out = t_write(repo, b.input['path'], b.input['content'])\n"
    "            elif b.name=='run_tests':\n"
    "                ok, out = t_runtests(repo)\n"
    "                out = f'[{\"通过\" if ok else \"失败\"}]\\n{out}'\n"
    "            results.append({'type':'tool_result','tool_use_id':b.id,'content':out})\n"
    "        messages.append({'role':'user','content':results})\n"
    "    return rationale\n"
    "\n"
    "if not READY:\n"
    "    print('⚠️ 跳过 agent 修复（需要 API key）。')\n"
    "else:\n"
    "    git(REPO,'checkout','-q','-b','agent/fix-issue-1')   # 在新分支上工作（绝不直推 main）\n"
    "    print('🤖 agent 开始修复...')\n"
    "    rationale = fix_agent(REPO, ISSUE)\n"
    "    ok, out = t_runtests(REPO)\n"
    "    print(f'\\n修复后测试: {\"✅ 通过\" if ok else \"❌ 仍失败\"}')\n"
    "    print('agent 的修改说明:', rationale[:200])\n"
    "    print('\\n修改后的 stats.py:')\n"
    "    print(t_read(REPO,'stats.py'))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. 验证门 + 提交 + 生成 PR 内容

测试绿了才提交。生成包含**理由、diff 摘要**的 PR 描述——这是 agent 开 PR 的真实产物。
""")

nb.code(
    "if not READY:\n"
    "    print('⚠️ 跳过提交。')\n"
    "else:\n"
    "    ok, _ = t_runtests(REPO)\n"
    "    if not ok:\n"
    "        print('⛔ CI 未通过，按规矩不开 PR。')\n"
    "    else:\n"
    "        git(REPO,'add','-A'); git(REPO,'commit','-q','-m','fix: average() handles empty list (#1)')\n"
    "        diffstat = git(REPO,'diff','--stat','main','agent/fix-issue-1')\n"
    "        pr_body = '\\n'.join([\n"
    "            f'修复 {ISSUE}',\n"
    "            f'理由: {rationale[:300]}',\n"
    "            f'变更: \\n{diffstat}',\n"
    "            '由自主 agent 生成，已在沙箱内通过全部测试。',\n"
    "        ])\n"
    "        print('—— 生成的 PR 描述 ——')\n"
    "        print(pr_body)\n"
    "        print('\\n当前分支:', git(REPO,'branch','--show-current'), '（没有直推 main）')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 5. 开一个真实的 PR（需要 gh + 你自己的远程仓库）

要开**真**PR，需要把分支推到一个你有写权限的 GitHub 仓库，再用 `gh pr create`。
本演示仓库是本地临时仓库、没有远程，所以这里**打印出确切命令**；
当你把流程接到自己的真实仓库时，取消注释即可真正开 PR。
""")

nb.code(
    "if not READY or pr_body is None:\n"
    "    print('⚠️ 跳过开 PR。')\n"
    "else:\n"
    "    has_remote = bool(git(REPO,'remote', check=False))\n"
    "    if HAVE_GH and has_remote:\n"
    "        # 真实开 PR（仅当仓库确有远程时）\n"
    "        git(REPO,'push','-u','origin','agent/fix-issue-1', check=False)\n"
    "        r = subprocess.run(['gh','pr','create','--title','fix: average() handles empty list (#1)',\n"
    "                            '--body', pr_body], cwd=REPO, capture_output=True, text=True)\n"
    "        print(r.stdout or r.stderr)\n"
    "    else:\n"
    "        print('本演示仓库没有远程（或 gh 未登录），不实际开 PR。')\n"
    "        print('在你自己的真实仓库里，开真 PR 的命令是：\\n')\n"
    "        print('  git push -u origin agent/fix-issue-1')\n"
    "        print('  gh pr create --title \"fix: average() handles empty list (#1)\" --body \"<上面的 PR 描述>\"')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 6. 成本 + 清理
""")

nb.code(
    "if _calls:\n"
    "    cost = sum(i/1e6*PRICING[m][0]+o/1e6*PRICING[m][1] for m,i,o in _calls)\n"
    "    print(f'agent 共 {len(_calls)} 次调用，估算成本 ≈ ${cost:.4f}')\n"
    "else:\n"
    "    print('未发生真实 API 调用。')\n"
    "if REPO:\n"
    "    shutil.rmtree(REPO, ignore_errors=True); print('已清理演示仓库。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 7. 动手扩展

1. **接你自己的仓库**：把第 1 节换成 `git clone` 你的一个真实仓库 + 一个真实 issue，让 agent 真修真开 PR。
2. **预算闸门**：给 agent 加每仓库每日 PR 数 / 每 PR 成本上限（对应原课程的调度器预算）。
3. **覆盖率门**：修复后真实计算覆盖率（`coverage.py`），跌超阈值就给 PR 打 `needs-review`。
4. **沙箱执行**：把 `run_tests` 改成经过教程 7 的 `run_in_sandbox` 跑，隔离 agent 生成代码的执行。
5. **webhook 触发**：写一个小 Flask 端点接 GitHub issue webhook，标签匹配就异步触发本流程。
""")

nb.md(r"""
## 8. 从这个真实 agent 到生产

| 本教程 | 生产对应 |
|---|---|
| 本地临时仓库 | 真实 GitHub 仓库 + **GitHub App** 细粒度短时令牌 |
| 手写工具循环 | mini-swe-agent / SWE-agent v2，或 **Managed Agents** |
| `python test_stats.py` | **Daytona/E2B 沙箱**内跑完整 CI + 覆盖率 |
| `gh pr create` | GitHub API 开 PR；分支保护禁 force-push / 禁直推 main |
| 单次修复 | 30 个 seeded issue 的通过率/成本/延迟评测，对比托管方案 |

> 你已经用**真实的 Claude agent + 真实 git** 端到端跑通了"issue → 修复 → 验证 → PR"这条核心链路。
""")

nb.save("11_issue_to_pr_real.ipynb")
