# -*- coding: utf-8 -*-
"""addition/07 SWE-agent 与 ACI（Agent-Computer Interface）。纯标准库，可运行。"""
from nb_builder import Notebook

nb = Notebook(title="SWE-agent：为大模型设计的『人机界面』(ACI)")

nb.md(r"""
> `addition/` 第 7 课。SWE-agent 是让 agent 自己改代码、修 bug 的著名系统。它最重要的洞见不是"用更强的模型"，
> 而是：**给 agent 用的"界面"要专门为 LLM 设计，而不是直接给它人类用的命令行**。
> 这个界面叫 **ACI (Agent-Computer Interface)**。这一课我们亲手设计一套 ACI。
""")

nb.md(r"""
## 0. 为什么需要 ACI？

想象让一个 agent 去改一个 500 行的文件。如果你只给它 Linux 的 `cat`、`vim`、`sed`：
- `cat` 一次吐 500 行，**淹没**上下文，agent 找不到重点。
- `vim` 是给人用的交互式编辑器，agent 根本没法用。
- `sed` 改一行的语法极其容易出错。

**SWE-agent 的核心思想**：人类的工具是给人优化的；要给 agent 设计**专门的命令**，让它
- 一次只看一个**窗口**（比如 100 行），带**行号**；
- 能**滚动**、能**搜索**跳转；
- 用**按行号替换**来编辑，并**立刻反馈**改完的结果和报错。

好的 ACI 能让同一个模型的修 bug 成功率**翻倍**。学习目标：实现 open / scroll / search / edit 这套 ACI，
并用它让 agent 修一个真实 bug。
""")

nb.code(
    "print('开始设计 ACI。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. 一个带 bug 的"文件"

我们在内存里放一个有 bug 的文件（一个 30 行的小程序），第 12 行有错。
""")

nb.code(
    "FILE_LINES = [\n"
    "    'def find_max(nums):',\n"
    "    '    # 返回列表中的最大值',\n"
    "    '    if not nums:',\n"
    "    '        return None',\n"
    "    '    best = nums[0]',\n"
    "    '    for x in nums:',\n"
    "    '        if x < best:        # BUG: 这里应该是 >',\n"
    "    '            best = x',\n"
    "    '    return best',\n"
    "    '',\n"
    "    'def test():',\n"
    "    '    assert find_max([3, 1, 4, 1, 5, 9, 2]) == 9',\n"
    "    '    print(\"PASS\")',\n"
    "]\n"
    "print(f'文件共 {len(FILE_LINES)} 行（第 7 行藏着 bug）。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. 实现 ACI：一个为 agent 优化的"编辑器"

它维护一个**当前窗口**（光标位置 + 窗口大小），每个命令都返回**带行号的、聚焦的**视图——
这正是 SWE-agent 让 agent"看得清、改得准"的关键。
""")

nb.code(
    "class ACI:\n"
    "    def __init__(self, lines, window=8):\n"
    "        self.lines = list(lines)\n"
    "        self.window = window\n"
    "        self.cursor = 0       # 窗口顶端的行索引\n"
    "    def _view(self):\n"
    "        start, end = self.cursor, min(self.cursor + self.window, len(self.lines))\n"
    "        out = [f'(文件共 {len(self.lines)} 行，当前显示 {start+1}-{end})']\n"
    "        for i in range(start, end):\n"
    "            out.append(f'{i+1:>3}| {self.lines[i]}')   # 带行号，对 agent 极重要\n"
    "        return '\\n'.join(out)\n"
    "    def open(self, line=1):\n"
    "        self.cursor = max(0, line - 1)\n"
    "        return self._view()\n"
    "    def scroll_down(self):\n"
    "        self.cursor = min(self.cursor + self.window, max(0, len(self.lines) - 1))\n"
    "        return self._view()\n"
    "    def search(self, keyword):\n"
    "        for i, line in enumerate(self.lines):\n"
    "            if keyword in line:\n"
    "                self.cursor = max(0, i - 1)\n"
    "                return f'在第 {i+1} 行找到 {keyword!r}：\\n' + self._view()\n"
    "        return f'未找到 {keyword!r}'\n"
    "    def edit(self, line_no, new_text):\n"
    "        # 按行号替换，并立刻回显结果（即时反馈，减少 agent 出错）\n"
    "        self.lines[line_no - 1] = new_text\n"
    "        self.cursor = max(0, line_no - 2)\n"
    "        return f'已修改第 {line_no} 行。当前视图：\\n' + self._view()\n"
    "\n"
    "aci = ACI(FILE_LINES)\n"
    "print(aci.open(1))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. 对比：人类工具 vs ACI

感受一下差别。`search` 让 agent 直接跳到可疑位置，而不用把整个文件读进上下文。
""")

nb.code(
    "print('=== agent 用 search 直接定位 bug ===')\n"
    "print(aci.search('BUG'))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. 让 agent 通过 ACI 修 bug

模拟一个 agent 的工作流：搜索 bug → 看清楚 → 按行号修改 → 跑测试验证。
用 MockLLM 产生这套操作（真实里是模型看着 ACI 的返回自己决定下一条命令）。
""")

nb.code(
    "import io, contextlib\n"
    "\n"
    "def run_tests(lines):\n"
    "    src = '\\n'.join(lines) + '\\ntest()\\n'\n"
    "    buf = io.StringIO()\n"
    "    try:\n"
    "        with contextlib.redirect_stdout(buf):\n"
    "            exec(src, {})\n"
    "        return 'PASS' in buf.getvalue(), buf.getvalue().strip()\n"
    "    except Exception as e:\n"
    "        return False, f'{type(e).__name__}: {e}'\n"
    "\n"
    "# 修复前\n"
    "ok, msg = run_tests(aci.lines)\n"
    "print('修复前测试:', 'PASS' if ok else f'FAIL ({msg})')\n"
    "\n"
    "# agent 的操作序列（真实里由模型逐步生成）\n"
    "print('\\n--- agent 通过 ACI 操作 ---')\n"
    "aci.search('BUG')                                   # 1. 定位\n"
    "fixed_line = '        if x > best:        # 已修复'  # 2. 想好怎么改\n"
    "print(aci.edit(7, fixed_line))                       # 3. 按行号改\n"
    "\n"
    "ok, msg = run_tests(aci.lines)                       # 4. 验证\n"
    "print('\\n修复后测试:', 'PASS' if ok else f'FAIL ({msg})')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 5. ACI 设计的几条黄金法则（SWE-agent 论文的经验）

1. **限制每次输出量**：一次只给一个窗口（带行号），别让整个文件淹没上下文。
2. **即时、简洁的反馈**：编辑后立刻回显改动处 + 语法是否出错，让 agent 当场知道对不对。
3. **防止无效操作**：比如编辑后自动做语法检查，错了就拒绝并提示——避免 agent 把文件改坏。
4. **命令要"对 agent 友好"**：`search`、`goto 行号`、`edit 起-止 行` 这种，比 `sed`/`vim` 好用得多。
5. **引导而非自由**：好的 ACI 会"推着" agent 走正确流程，减少它犯低级错误。

> 🔑 一句话：**模型的能力是一回事，它能不能用好工具是另一回事。SWE-agent 证明了——
> 把界面为 agent 设计好，弱一点的模型也能修对 bug。** 这是 agent 工程里被低估的一课。

## 6. 动手练习

1. 给 ACI 加一个 `edit` 的**语法检查**：改完后用 `compile()` 检查，语法错就回滚并报错。
2. 加 `goto(line)` 和 `scroll_up()` 命令，让 agent 上下自由移动。
3. 加 `create_file` / `list_files`，把 ACI 扩展成能操作多文件的工作区。
4. 把"agent 的操作序列"换成真实 Claude API：把 ACI 的返回喂给模型，让它自己输出下一条命令。
   对比"给它原始 `cat`/`sed`" vs "给它 ACI" 的修复成功率。
""")

nb.save("addition/07_swe_agent.ipynb")
