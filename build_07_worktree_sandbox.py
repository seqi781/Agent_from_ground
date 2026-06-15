# -*- coding: utf-8 -*-
"""构建教程 7：git worktree 与 sandbox 沙箱机制。
生成 07_worktree_and_sandbox.ipynb。纯标准库 + 真实 git + 真实 Linux 资源限制，可本地运行。
这是 AI agent 基础设施课：教程 6 用到的『并行隔离 + 受限执行』在这里讲透。"""
from nb_builder import Notebook

nb = Notebook(title="git worktree 与 sandbox 沙箱：AI agent 的隔离与安全执行基础")

nb.md(r"""
> 这是一门**基础设施课**，支撑前面的多智能体 / Issue→PR 教程。那些教程里反复出现两件东西：
> **`git worktree`**（让多个 agent 并行改同一个仓库而互不踩脚）和 **sandbox 沙箱**
> （让 agent 写的、来路不明的代码"能跑但跑不坏你的机器"）。本教程把这两样**真实地**讲透、跑通。
>
> **你将真实地**：
> - 用真实的 `git worktree` 开多个隔离工作区，并行在不同分支上改代码，亲眼看到互不干扰；
> - 用真实的 Linux 资源限制（`resource` 模块 + `subprocess`）做一个 `run_in_sandbox()`，
>   把**死循环**、**内存炸弹**、**超大文件写入**统统挡住；
> - 理解 rlimit **能挡什么、不能挡什么**，从而明白为什么生产系统要用 Daytona / E2B / gVisor / 容器。
>
> **环境**：纯标准库 + 本机 `git`。资源限制部分依赖 **Linux**（`resource` 模块）。
""")

nb.md(r"""
## 0. 为什么 agent 需要 worktree 和 sandbox

一个会自己写代码、跑命令的 AI agent，带来两个工程问题：

1. **并行隔离**：你想让 4 个 agent 同时在一个仓库上干活。如果它们共用一个工作目录，
   就会互相覆盖文件、抢 `git` 分支。→ **`git worktree`**：一个仓库，多个独立工作目录，各自一个分支。
2. **安全执行**：agent 生成的代码可能有 bug（死循环、吃光内存）甚至恶意。你不能直接在自己机器上裸跑。
   → **sandbox**：在受限环境里执行，限制 CPU、内存、磁盘、文件系统、网络，跑坏了也炸不到宿主。

**学习目标**
1. 掌握 `git worktree` 的 add / list / remove / prune，并用它做并行隔离。
2. 用 `resource.setrlimit` + `subprocess` 亲手写一个能挡住资源滥用的沙箱。
3. 清楚 rlimit 的**边界**：它管不了文件系统和网络隔离——那需要命名空间/容器。
4. 把"worktree + sandbox"组合成"给每个 agent 一个隔离代码空间 + 受限执行环境"。
""")

nb.code(
    "import subprocess, os, sys, tempfile, shutil, signal, time, threading\n"
    "print('Python', sys.version.split()[0])\n"
    "print('git   ', subprocess.run(['git','--version'],capture_output=True,text=True).stdout.strip())\n"
    "print('平台  ', sys.platform, '（资源限制部分需要 Linux）')"
)

# ===========================================================================
nb.md(r"""
# 第一部分：git worktree

## 1. 什么是 worktree

普通用法里，一个 git 仓库只有**一个**工作目录，同一时刻只能 checkout 一个分支。
**`git worktree`** 让同一个仓库**额外**关联多个工作目录，每个目录 checkout 不同分支，
共享同一份 `.git` 历史。这正是"多个 agent 并行改代码"需要的：各自一个目录、一个分支，互不干扰。

先建一个真实仓库。
""")

nb.code(
    "def git(repo, *args, check=True):\n"
    "    r = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True)\n"
    "    if check and r.returncode != 0:\n"
    "        raise RuntimeError(f'git {args} 失败: {r.stderr}')\n"
    "    return r.stdout.strip()\n"
    "\n"
    "REPO = tempfile.mkdtemp(prefix='wt_demo_')\n"
    "git(REPO, 'init', '-q'); git(REPO, 'checkout', '-q', '-b', 'main')\n"
    "git(REPO, 'config', 'user.email', 'a@b.c'); git(REPO, 'config', 'user.name', 'demo')\n"
    "with open(os.path.join(REPO, 'app.py'), 'w') as f:\n"
    "    f.write('def main():\\n    return 1\\n')\n"
    "git(REPO, 'add', '-A'); git(REPO, 'commit', '-q', '-m', 'init')\n"
    "print('主仓库:', REPO)\n"
    "print('当前分支:', git(REPO, 'branch', '--show-current'))"
)

nb.md(r"""
## 2. `git worktree add`：开多个隔离工作区

`git worktree add <路径> -b <新分支> <起点>` 会在 `<路径>` 创建一个新工作目录并切到新分支。
我们给 3 个"程序员"各开一个 worktree。
""")

nb.code(
    "worktrees = []\n"
    "for name in ['alice', 'bob', 'carol']:\n"
    "    wt = REPO + '__' + name           # worktree 目录放在仓库旁边\n"
    "    branch = 'feat-' + name\n"
    "    git(REPO, 'worktree', 'add', '-q', '-b', branch, wt, 'main')\n"
    "    worktrees.append((name, branch, wt))\n"
    "    print(f'  为 {name} 创建 worktree -> {os.path.basename(wt)} (分支 {branch})')\n"
    "\n"
    "print('\\ngit worktree list（一个仓库，多个工作区）:')\n"
    "print(git(REPO, 'worktree', 'list'))"
)

nb.md(r"""
## 3. 并行修改，互不干扰

每个 worktree 是**独立的工作目录**。alice 改 app.py 不会影响 bob 的工作目录。
下面让三个人各自在自己的 worktree 里改同一个文件名 `app.py`，然后看三份内容互不相同。
""")

nb.code(
    "def edit_in_worktree(name, branch, wt):\n"
    "    # 模拟一个 agent：在自己的 worktree 里改文件并提交\n"
    "    with open(os.path.join(wt, 'app.py'), 'w') as f:\n"
    "        f.write(f'# 由 {name} 编写\\ndef main():\\n    return \"{name}\"\\n')\n"
    "    git(wt, 'add', '-A'); git(wt, 'commit', '-q', '-m', f'{name} 的修改')\n"
    "    return name, open(os.path.join(wt, 'app.py')).read()\n"
    "\n"
    "from concurrent.futures import ThreadPoolExecutor\n"
    "with ThreadPoolExecutor(max_workers=3) as pool:\n"
    "    results = list(pool.map(lambda t: edit_in_worktree(*t), worktrees))\n"
    "\n"
    "print('三个工作区的 app.py 内容互不相同（隔离成功）:')\n"
    "for name, content in results:\n"
    "    print(f'  --- {name} 的 app.py ---')\n"
    "    print('   ', content.strip().replace(chr(10), chr(10)+'    '))\n"
    "\n"
    "print('主仓库的 app.py 没被任何人动到:')\n"
    "print('   ', open(os.path.join(REPO, 'app.py')).read().strip())"
)

nb.md(r"""
## 4. 合并与清理：`merge` / `worktree remove` / `prune`

各分支干完活后，回主仓库把它们合并；然后**移除** worktree 释放磁盘，`prune` 清理悬挂记录。
""")

nb.code(
    "# 把 alice 的分支合并到 main（演示一个即可）\n"
    "print('合并 feat-alice 到 main:')\n"
    "print('  ', git(REPO, 'merge', '--no-edit', 'feat-alice'))\n"
    "print('  main 的 app.py 现在是:', open(os.path.join(REPO, 'app.py')).read().split(chr(10))[0])\n"
    "\n"
    "# 移除所有 worktree\n"
    "for name, branch, wt in worktrees:\n"
    "    git(REPO, 'worktree', 'remove', wt, '--force')\n"
    "git(REPO, 'worktree', 'prune')\n"
    "print('\\n清理后 worktree list（只剩主仓库）:')\n"
    "print(git(REPO, 'worktree', 'list'))\n"
    "shutil.rmtree(REPO, ignore_errors=True)\n"
    "print('已删除演示仓库。')"
)

nb.md(r"""
**小结**：`git worktree` = 一个仓库 + 多个隔离工作目录。这正是教程 6 里"N 个程序员 agent 并行写代码"
的隔离底座——每个 agent 一个 worktree + 分支，互不踩脚，最后合并。
""")

# ===========================================================================
nb.md(r"""
# 第二部分：sandbox 沙箱

## 5. 威胁模型：agent 的代码凭什么能信？

agent 生成的代码可能：跑**死循环**（吃 CPU、永不返回）、开**内存炸弹**（`[0]*10**10`）、
写**超大文件**塞满磁盘、读你的 `~/.ssh`、把数据**发到外网**。

沙箱的思路是**最小权限**：只给它完成任务所需的资源，其余一律限制。我们从 Linux 内核提供的
**资源限制 (`setrlimit`)** 开始——这是最轻量的一层，纯标准库就能用。
""")

nb.code(
    "import resource\n"
    "print('可用的资源限制:')\n"
    "for name in ['RLIMIT_CPU', 'RLIMIT_AS', 'RLIMIT_FSIZE', 'RLIMIT_NPROC']:\n"
    "    print(f'  {name:<14} -> 有' if hasattr(resource, name) else f'  {name}: 无')\n"
    "print('\\nRLIMIT_CPU=CPU秒数  RLIMIT_AS=地址空间(内存)  RLIMIT_FSIZE=单文件大小  RLIMIT_NPROC=进程数')"
)

nb.md(r"""
## 6. 写一个 `run_in_sandbox()`

思路：把不可信代码丢到一个**子进程**里跑，并在子进程 `exec` 之前（`preexec_fn`）调用 `setrlimit`
给它套上 CPU、内存、文件大小的硬上限；再用**临时目录**当工作区、**最小环境变量**、**墙上时间超时**兜底。

> `python -I`（隔离模式）让子进程忽略用户的环境与 site 包，更干净。
> `os.setsid()` 把子进程放进新会话，超时后我们能一次性杀掉整个进程组。
""")

nb.code(
    "def _make_limits(mem_bytes, cpu_s, fsize_bytes):\n"
    "    def _apply():\n"
    "        os.setsid()  # 新会话，便于整组杀掉\n"
    "        resource.setrlimit(resource.RLIMIT_CPU,   (cpu_s, cpu_s))\n"
    "        resource.setrlimit(resource.RLIMIT_AS,    (mem_bytes, mem_bytes))\n"
    "        resource.setrlimit(resource.RLIMIT_FSIZE, (fsize_bytes, fsize_bytes))\n"
    "    return _apply\n"
    "\n"
    "def run_in_sandbox(code, mem_mb=300, cpu_s=2, fsize_kb=512, timeout=5, allow_env=None):\n"
    "    box = tempfile.mkdtemp(prefix='sandbox_')        # 独立工作目录\n"
    "    env = {'PATH': '/usr/bin:/bin', 'HOME': box, 'TMPDIR': box}  # 最小环境（不泄露宿主变量）\n"
    "    if allow_env: env.update(allow_env)\n"
    "    try:\n"
    "        p = subprocess.Popen([sys.executable, '-I', '-c', code],\n"
    "                cwd=box, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,\n"
    "                preexec_fn=_make_limits(mem_mb*1024*1024, cpu_s, fsize_kb*1024))\n"
    "        try:\n"
    "            out, err = p.communicate(timeout=timeout)\n"
    "            status = 'ok' if p.returncode == 0 else 'error'\n"
    "            rc = p.returncode\n"
    "        except subprocess.TimeoutExpired:\n"
    "            try: os.killpg(p.pid, signal.SIGKILL)  # 杀掉整个进程组\n"
    "            except Exception: p.kill()\n"
    "            out, err = p.communicate()\n"
    "            status, rc = 'timeout', -9\n"
    "        return {'status': status, 'rc': rc, 'stdout': (out or '').strip(),\n"
    "                'stderr': (err or '').strip()[-400:]}\n"
    "    finally:\n"
    "        shutil.rmtree(box, ignore_errors=True)\n"
    "\n"
    "# 先跑一段正常代码\n"
    "print(run_in_sandbox('print(\"hello from sandbox\", 6*7)'))"
)

nb.md(r"""
## 7. 沙箱挡住资源滥用（真实演示）

下面四段都是"恶意/失控"的代码，沙箱应当把它们**安全地拦下**而不影响你的机器。
""")

nb.code(
    "print('① 死循环（应被墙上时间超时杀掉）:')\n"
    "print('  ', run_in_sandbox('while True: pass', cpu_s=10, timeout=2))  # 让墙钟先触发\n"
    "\n"
    "print('\\n② 内存炸弹（应被 RLIMIT_AS 拦下 -> MemoryError）:')\n"
    "r = run_in_sandbox('x = [0] * (10**9)  # 想吃 ~8GB', mem_mb=256)\n"
    "print('   status=', r['status'], '| 末行:', r['stderr'].splitlines()[-1] if r['stderr'] else '')\n"
    "\n"
    "print('\\n③ 超大文件写入（应被 RLIMIT_FSIZE 拦下）:')\n"
    "bomb = 'open(\"big.bin\",\"wb\").write(b\"x\"*50*1024*1024)  # 想写 50MB'\n"
    "r = run_in_sandbox(bomb, fsize_kb=256)\n"
    "print('   status=', r['status'], '| 末行:', r['stderr'].splitlines()[-1] if r['stderr'] else '(被信号终止)')\n"
    "\n"
    "print('\\n④ CPU 时间炸弹（RLIMIT_CPU 兜底，即便没有墙上超时也会被杀）:')\n"
    "r = run_in_sandbox('i=0\\nwhile True: i+=1', cpu_s=1, timeout=10)\n"
    "print('   status=', r['status'], '| rc=', r['rc'], '（被 CPU 限制/超时终止）')"
)

nb.md(r"""
## 8. 环境隔离：子进程看不到宿主的密钥

沙箱用的是我们给的**最小环境变量**。哪怕宿主进程里有 `SECRET_TOKEN`，子进程也读不到——
这能防止 agent 代码顺手把你的密钥读出来发走。
""")

nb.code(
    "os.environ['SECRET_TOKEN'] = 'sk-super-secret-123'   # 宿主里有个密钥\n"
    "probe = 'import os; print(\"子进程看到的 SECRET_TOKEN =\", os.environ.get(\"SECRET_TOKEN\"))'\n"
    "print(run_in_sandbox(probe)['stdout'])\n"
    "print('→ 子进程拿到 None，说明密钥没有泄露进沙箱。')\n"
    "del os.environ['SECRET_TOKEN']"
)

nb.md(r"""
## 9. rlimit 的**边界**：它管不了文件系统和网络

诚实地说清楚：`setrlimit` 限制的是**量**（CPU/内存/文件大小），**不是访问范围**。
沙箱里的代码**仍然能读宿主的文件**（比如 `/etc/passwd`），因为我们没有做**文件系统隔离**。
""")

nb.code(
    "leak = 'print(open(\"/etc/hostname\").read().strip()[:40])'\n"
    "r = run_in_sandbox(leak)\n"
    "print('沙箱内读取 /etc/hostname 的结果:', repr(r['stdout']))\n"
    "print('→ 居然读到了！说明仅靠 rlimit 并不能隔离文件系统。')\n"
    "\n"
    "# 真正的文件系统/网络隔离需要 Linux 命名空间（namespaces）。检测一下本机是否可用：\n"
    "ns = subprocess.run(['unshare', '-Urm', 'echo', 'ok'], capture_output=True, text=True)\n"
    "if ns.returncode == 0:\n"
    "    print('\\n本机支持用户命名空间：unshare -Urm 可用（可进一步做 mount/网络隔离）。')\n"
    "else:\n"
    "    print('\\n本机用户命名空间被限制:', ns.stderr.strip().splitlines()[-1] if ns.stderr else '')\n"
    "    print('→ 这正是为什么生产环境直接用容器/虚拟机级沙箱，而不是手搓 namespace。')"
)

nb.md(r"""
**沙箱分层心智模型**（从弱到强，按"被攻破的代价"递增）：

| 层级 | 机制 | 挡得住 | 挡不住 |
|---|---|---|---|
| L0 临时目录 + 最小 env | `tempfile` + 干净环境变量 | 顺手读宿主环境变量 | 读系统文件、联网 |
| L1 资源限制 | `setrlimit`（本教程） | CPU/内存/磁盘 滥用 | 文件系统、网络访问 |
| L2 命名空间 | Linux namespaces（`unshare`） | 文件系统、网络、PID 隔离 | 内核漏洞逃逸 |
| L3 容器 | Docker / containerd | 大部分逃逸 | 共享内核的 0-day |
| L4 微虚机 | gVisor / Firecracker / Kata | 内核级逃逸 | 物理侧信道（极端） |

**生产里的 Daytona、E2B 用的就是 L3/L4**：每个 agent 任务一个一次性容器/微虚机，
跑完即焚。本教程的 `run_in_sandbox`（L1）足够你理解机制、本地安全地跑 agent 生成的代码。
""")

# ===========================================================================
nb.md(r"""
# 第三部分：组合起来——给每个 agent 一个隔离的代码空间 + 受限执行

把两部分拼起来，就是教程 6 那种多智能体团队的真实底座：
**每个 agent 一个 `git worktree`（隔离的代码空间）**，它写的代码**用 `run_in_sandbox` 执行**（受限、跑坏也不伤宿主）。
""")

nb.code(
    "def agent_workspace(repo, agent_name, generated_code):\n"
    "    # 1) 给 agent 开一个隔离 worktree\n"
    "    wt = repo + '__' + agent_name\n"
    "    branch = 'agent-' + agent_name\n"
    "    git(repo, 'worktree', 'add', '-q', '-b', branch, wt, 'main')\n"
    "    # 2) agent 把代码写进自己的 worktree\n"
    "    with open(os.path.join(wt, 'task.py'), 'w') as f:\n"
    "        f.write(generated_code)\n"
    "    # 3) 在沙箱里安全地运行/验证这段代码\n"
    "    result = run_in_sandbox(open(os.path.join(wt, 'task.py')).read(), timeout=3)\n"
    "    git(wt, 'add', '-A'); git(wt, 'commit', '-q', '-m', f'{agent_name} task', check=False)\n"
    "    git(repo, 'worktree', 'remove', wt, '--force')\n"
    "    return result\n"
    "\n"
    "REPO2 = tempfile.mkdtemp(prefix='combo_')\n"
    "git(REPO2,'init','-q'); git(REPO2,'checkout','-q','-b','main')\n"
    "git(REPO2,'config','user.email','a@b.c'); git(REPO2,'config','user.name','d')\n"
    "open(os.path.join(REPO2,'README.md'),'w').write('# project\\n')\n"
    "git(REPO2,'add','-A'); git(REPO2,'commit','-q','-m','init')\n"
    "\n"
    "# agent A 写了正常代码；agent B 写了失控代码——隔离 + 沙箱让它们都安全收尾\n"
    "print('agent-A:', agent_workspace(REPO2, 'A', 'print(sum(range(100)))'))\n"
    "print('agent-B:', agent_workspace(REPO2, 'B', 'while True: pass  # 失控'))\n"
    "shutil.rmtree(REPO2, ignore_errors=True)\n"
    "print('\\n两个 agent 各自隔离工作、受限执行；失控的 B 被沙箱安全拦下，宿主毫发无伤。')"
)

# ===========================================================================
nb.md(r"""
## 10. 动手练习

1. **加 CPU 墙钟双保险**：给 `run_in_sandbox` 增加 `RLIMIT_NPROC` 演示（提示：在 `_apply` 里加
   `resource.setrlimit(resource.RLIMIT_NPROC, (n, n))`，再让沙箱代码尝试 `os.fork()`，观察被拦）。
   ⚠️ 不要在沙箱外跑 fork 炸弹——`RLIMIT_NPROC` 是按用户计的。
2. **输出大小限制**：截断子进程 stdout 超过 N KB 的部分，防止 agent 用海量输出撑爆你的内存。
3. **worktree 池**：写一个 `WorktreePool`，预先建好 k 个 worktree 循环复用，避免频繁 add/remove 的开销。
4. **真正的文件系统隔离**：如果你的机器允许用户命名空间，用 `unshare -Urm` + `pivot_root`/`mount`
   把沙箱关进一个空目录，验证它再也读不到 `/etc/hostname`。
5. **接入教程 6**：把教程 6 里 `coder_agent` 的 `run_tests` 改成经过 `run_in_sandbox` 执行，
   让 agent 生成的测试也在沙箱里跑。
""")

nb.md(r"""
## 11. 从这里到生产

| 本教程 | 生产对应 |
|---|---|
| `git worktree add/remove` | 同样的命令，外加 worktree 池、按 agent 路由 |
| `run_in_sandbox`（rlimit） | **Daytona devcontainer** / **E2B sandbox**：一次性容器，跑完即焚 |
| 临时目录 + 最小 env | 容器只读根文件系统 + 注入式密钥（永不进沙箱）|
| `unshare` 命名空间 | **gVisor / Firecracker / Kata** 微虚机，抵御内核级逃逸 |
| 墙钟/CPU 超时 | 调度器级的预算与超时（每任务 $ 上限、30 分钟墙钟）|

**一句话**：worktree 解决"并行不打架"，sandbox 解决"跑坏不伤身"。
这两块是所有自主编码 agent（Devin、Cursor Background Agent、本课的多智能体团队）的共同地基。
""")

nb.save("07_worktree_and_sandbox.ipynb")
