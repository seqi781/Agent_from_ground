# -*- coding: utf-8 -*-
"""addition/08 沙箱：安全地执行 agent 生成的代码。用 setrlimit+subprocess 真实拦截，可运行(Linux)。"""
from nb_builder import Notebook

nb = Notebook(title="沙箱 (Sandbox)：安全地执行智能体生成的代码")

nb.md(r"""
> `addition/` 第 8 课。当 agent 会**写代码并执行**（AutoGPT、SWE-agent、Code Interpreter 都会），
> 一个致命问题来了：**这些代码不可信**——可能死循环、吃光内存、写满磁盘、删你文件、偷偷联网。
> **沙箱**就是把它关进一个"受限的笼子"里跑。这一课我们用 Linux 的资源限制**真的造一个沙箱**，
> 并亲眼看它拦下死循环和内存炸弹。

> ⚠️ 本课的真实执行演示依赖 Linux 的 `resource`/`setrlimit`（在 Linux 上跑；Windows 不支持）。
""")

nb.md(r"""
## 0. 为什么 agent 必须有沙箱？

大模型生成的代码 = **不可信代码**。直接 `exec()` 它，等于让陌生人在你电脑上为所欲为。常见灾难：

| 威胁 | 后果 | 沙箱怎么防 |
|---|---|---|
| 死循环 `while True` | 占满 CPU，永不返回 | **CPU 时间上限** + 超时杀进程 |
| 内存炸弹 `x = "a"*10**10` | 吃光内存，拖垮机器 | **内存上限 (RLIMIT_AS)** |
| 写满磁盘 | 磁盘爆满 | **文件大小上限 (RLIMIT_FSIZE)** |
| 删文件 / 读密钥 / 联网 | 数据泄漏、破坏 | **隔离的文件系统 + 禁网**（需容器级隔离）|

学习目标：
1. 用 `subprocess`（独立进程）+ `resource.setrlimit`（资源上限）+ 超时，搭一个真正能拦截的沙箱。
2. 亲手触发死循环、内存炸弹、超大文件，看沙箱把它们一一拦下。
3. **诚实地认识边界**：进程级 rlimit 不是完整安全方案，生产要用容器 (E2B/Daytona/gVisor)。
""")

nb.code(
    "import subprocess, sys, resource, tempfile, os, textwrap\n"
    "print('Linux 资源限制可用。开始造沙箱。')\n"
    "print('当前内存软限制(RLIMIT_AS):', resource.getrlimit(resource.RLIMIT_AS))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. 沙箱核心：在子进程里设资源上限再执行

思路：
- 不在主进程 `exec`（否则把自己搞死），而是**另起一个 Python 子进程**跑代码。
- 在子进程启动瞬间（`preexec_fn`，fork 之后、运行代码之前）调用 `setrlimit` 设好
  **CPU 时间、内存、文件大小**的硬上限。
- 再加一个 `timeout` 作为总超时兜底。
""")

nb.code(
    "def _set_limits(cpu_sec, mem_bytes, fsize_bytes):\n"
    "    # 这个函数在子进程里、执行代码之前运行\n"
    "    resource.setrlimit(resource.RLIMIT_CPU, (cpu_sec, cpu_sec))        # CPU 秒数\n"
    "    resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))     # 地址空间(内存)\n"
    "    resource.setrlimit(resource.RLIMIT_FSIZE, (fsize_bytes, fsize_bytes))  # 单文件大小\n"
    "\n"
    "def run_in_sandbox(code, cpu_sec=1, mem_mb=256, fsize_kb=8, timeout=5):\n"
    "    workdir = tempfile.mkdtemp(prefix='sandbox_')   # 隔离的临时工作目录\n"
    "    try:\n"
    "        proc = subprocess.run(\n"
    "            [sys.executable, '-c', code],\n"
    "            cwd=workdir,\n"
    "            capture_output=True, text=True, timeout=timeout,\n"
    "            preexec_fn=lambda: _set_limits(cpu_sec, mem_mb*1024*1024, fsize_kb*1024),\n"
    "        )\n"
    "        rc = proc.returncode\n"
    "        reason = 'ok' if rc == 0 else _decode_signal(rc, proc.stderr)\n"
    "        return {'ok': rc == 0, 'reason': reason,\n"
    "                'stdout': proc.stdout.strip(), 'stderr': proc.stderr.strip()[-200:]}\n"
    "    except subprocess.TimeoutExpired:\n"
    "        return {'ok': False, 'reason': '超时被杀(timeout)', 'stdout': '', 'stderr': ''}\n"
    "    finally:\n"
    "        import shutil; shutil.rmtree(workdir, ignore_errors=True)\n"
    "\n"
    "def _decode_signal(rc, stderr):\n"
    "    if rc < 0:\n"
    "        sig = -rc\n"
    "        names = {24: 'CPU 超限(SIGXCPU)', 25: '文件超大(SIGXFSZ)', 9: '被强杀(SIGKILL)'}\n"
    "        return names.get(sig, f'被信号 {sig} 杀死')\n"
    "    if 'MemoryError' in stderr:\n"
    "        return '内存超限(MemoryError)'\n"
    "    if 'File too large' in stderr:\n"
    "        return '文件超限(File too large)'\n"
    "    return f'退出码 {rc}（代码报错）'\n"
    "\n"
    "print('沙箱函数就绪。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. 正常代码：顺利通过

先跑一段无害代码，确认沙箱不影响正常程序。
""")

nb.code(
    "good = 'print(sum(range(1, 101)))'\n"
    "print('运行正常代码:', run_in_sandbox(good))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. 死循环：被 CPU 上限 / 超时拦下

`while True: pass` 会永远占着 CPU。沙箱的 CPU 上限和超时会把它杀掉，**而不会卡死你的电脑**。
""")

nb.code(
    "infinite = 'while True:\\n    pass'\n"
    "print('运行死循环:', run_in_sandbox(infinite, cpu_sec=1, timeout=4))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. 内存炸弹：被内存上限拦下

试图申请超大内存。沙箱把进程内存限制在 256MB，于是它申请失败（MemoryError）而不是吃光你的内存。
""")

nb.code(
    "bomb = 'x = bytearray(2_000_000_000)  # 想要 2GB\\nprint(len(x))'\n"
    "print('运行内存炸弹:', run_in_sandbox(bomb, mem_mb=256))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 5. 写超大文件：被文件大小上限拦下

试图写一个很大的文件。沙箱把单文件限制在 8KB，写超了就被拦。
""")

nb.code(
    "huge_write = 'f = open(\"big.bin\", \"wb\")\\nf.write(b\"A\" * 10_000_000)\\nf.close()\\nprint(\"wrote\")'\n"
    "print('运行超大写入:', run_in_sandbox(huge_write, fsize_kb=8))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 6. 一张对照表：沙箱拦截效果
""")

nb.code(
    "cases = {\n"
    "    '正常代码': ('print(2**10)', {}),\n"
    "    '死循环': ('while True: pass', {'cpu_sec': 1, 'timeout': 4}),\n"
    "    '内存炸弹': ('bytearray(2_000_000_000)', {'mem_mb': 256}),\n"
    "    '超大文件': ('open(\"b\",\"wb\").write(b\"A\"*10_000_000)', {'fsize_kb': 8}),\n"
    "}\n"
    "print(f'{\"场景\":<10}{\"是否通过\":<10}{\"原因\"}')\n"
    "print('-' * 40)\n"
    "for name, (code, kw) in cases.items():\n"
    "    r = run_in_sandbox(code, **kw)\n"
    "    print(f'{name:<10}{(\"✅通过\" if r[\"ok\"] else \"⛔拦截\"):<10}{r[\"reason\"]}')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 7. 诚实地讲清楚边界（很重要！）

我们这个 `setrlimit` + 子进程沙箱能挡住**资源滥用**（CPU/内存/磁盘），但它**不是完整的安全隔离**：

- ❌ 挡不住**联网**（代码还能发 HTTP 请求、外联）。
- ❌ 挡不住**读系统文件**（比如读 `~/.ssh`、环境变量里的密钥）。
- ❌ 挡不住**系统调用层面**的各种花招。

要做到**真正的隔离**，必须上**容器/虚拟化级**的方案：

| 方案 | 隔离强度 | 代表 |
|---|---|---|
| 进程 + rlimit（本课） | 弱（只防资源滥用）| —— |
| 容器 (Docker) + seccomp | 中 | 大多数 CI |
| 用户态内核 | 强 | **gVisor**、**Firecracker** |
| 托管沙箱服务 | 强 + 开箱即用 | **E2B**、**Daytona**（前面 capstone 教程里 agent 用的就是它们）|

> 🔑 结论：**任何会执行 LLM 生成代码的 agent，都必须在沙箱里跑**。本课让你理解沙箱"限制资源"的核心机制；
> 生产环境再叠加容器隔离 + 禁网 + 只读文件系统，才安全。

## 8. 动手练习

1. 把沙箱接到第 6 课 AutoGen 的 `UserProxyAgent`：agent 写的代码全部丢进 `run_in_sandbox` 执行。
2. 加一个"禁网"演示：在 `code` 里尝试 `urllib` 联网，并讨论为什么 rlimit 拦不住它（需要容器/seccomp）。
3. 加"只读文件系统"：把工作目录设为只读，验证代码无法写文件。
4. 给沙箱加**输出长度上限**：截断超长 stdout，防止 agent 被海量输出淹没（呼应上一课 ACI 的思想）。
""")

nb.save("addition/08_sandbox.ipynb")
