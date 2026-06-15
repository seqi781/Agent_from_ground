# -*- coding: utf-8 -*-
"""构建教程 10（真实版）：用真实 FastMCP 起一个真 MCP 服务器，并让真实 Claude 调用它的工具。
生成 10_mcp_real.ipynb。
需要: pip install fastmcp anthropic + ANTHROPIC_API_KEY（Claude 部分会花钱）。
FastMCP 协议演示部分只需 fastmcp，不花钱。没装依赖也能阅读。"""
from nb_builder import Notebook

nb = Notebook(title="MCP（真实版）：用 FastMCP 起真服务器 + 真实 Claude 调用其工具")

nb.md(r"""
> 这是教程 4《MCP 服务器》的**真实版**。教程 4 用纯标准库手写 MCP 的 JSON-RPC 协议把机制讲透；
> 本教程改用**真实的 FastMCP**（生产级 Python MCP 框架）：
> - 用 `@mcp.tool` 定义真实工具，起一个**真 MCP 服务器**；
> - 用 FastMCP 的**内存客户端**走**真实的 MCP 协议**（`list_tools` / `call_tool`）——无需子进程，稳定可跑；
> - 把这些 MCP 工具桥接给**真实的 Claude**，让模型自己决定调用哪个工具、传什么参数（真实工具循环）。
>
> **环境**：`pip install fastmcp`（协议演示）+ `pip install anthropic` 与 `ANTHROPIC_API_KEY`（Claude 调用，花钱）。
> 没装也能打开阅读——每个需要依赖/key 的单元格都会礼貌跳过并提示。
""")

nb.md(r"""
## 0. 依赖与 key 检查
""")

nb.code(
    "import os, json, asyncio\n"
    "HAVE_FASTMCP = False; READY = False; client = None\n"
    "try:\n"
    "    from fastmcp import FastMCP, Client\n"
    "    HAVE_FASTMCP = True\n"
    "    print('✅ fastmcp 已安装（可演示真实 MCP 协议）。')\n"
    "except ImportError:\n"
    "    print('⚠️ 未安装 fastmcp。请先 pip install fastmcp 再重启内核重跑。')\n"
    "try:\n"
    "    import anthropic\n"
    "    if os.environ.get('ANTHROPIC_API_KEY'):\n"
    "        client = anthropic.Anthropic(); READY = True\n"
    "        print('✅ anthropic + API key 就绪（可让真实 Claude 调用 MCP 工具）。')\n"
    "    else:\n"
    "        print('⚠️ 未设置 ANTHROPIC_API_KEY（Claude 调用部分会跳过）。')\n"
    "except ImportError:\n"
    "    print('⚠️ 未安装 anthropic（Claude 调用部分会跳过）。')\n"
    "\n"
    "MODEL = 'claude-opus-4-8'\n"
    "mcp = None  # 占位"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. 用 FastMCP 定义真实工具，起一个真 MCP 服务器

`@mcp.tool()` 把一个普通 Python 函数变成 MCP 工具——FastMCP 会**自动**根据类型注解和单行文档字符串
生成工具的参数 schema。这就是生产里写 MCP 服务器的真实方式（比教程 4 手写 JSON-RPC 简单得多）。
""")

nb.code(
    "if not HAVE_FASTMCP:\n"
    "    print('⚠️ 跳过：未安装 fastmcp。')\n"
    "else:\n"
    "    mcp = FastMCP('demo-tools')\n"
    "\n"
    "    @mcp.tool()\n"
    "    def add(a: int, b: int) -> int:\n"
    "        'Add two integers and return the sum.'\n"
    "        return a + b\n"
    "\n"
    "    @mcp.tool()\n"
    "    def word_count(text: str) -> int:\n"
    "        'Count the number of whitespace-separated words in text.'\n"
    "        return len(text.split())\n"
    "\n"
    "    @mcp.tool()\n"
    "    def search_notes(query: str) -> str:\n"
    "        'Search the team notes and return a short matching snippet.'\n"
    "        notes = {'deploy': 'Deploys run nightly at 02:00 UTC via GitHub Actions.',\n"
    "                 'oncall': 'This week oncall is Alice; escalate to Bob after 15 min.'}\n"
    "        for k, v in notes.items():\n"
    "            if k in query.lower():\n"
    "                return v\n"
    "        return 'no matching note found'\n"
    "\n"
    "    print('已定义真实 MCP 服务器 demo-tools，工具: add, word_count, search_notes')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. 走真实的 MCP 协议：`list_tools` 与 `call_tool`

FastMCP 自带**内存客户端** `Client(mcp)`：它通过**真实的 MCP 协议**直接和服务器对话，
不需要起子进程或网络端口，特别适合在 notebook 里演示。下面真实地列出工具、调用工具。
""")

nb.code(
    "async def mcp_protocol_demo():\n"
    "    async with Client(mcp) as c:\n"
    "        tools = await c.list_tools()              # 真实 MCP: tools/list\n"
    "        print('服务器暴露的工具:')\n"
    "        for t in tools:\n"
    "            props = list((t.inputSchema or {}).get('properties', {}))\n"
    "            print(f'  • {t.name}({\", \".join(props)})  — {t.description}')\n"
    "        print('\\n真实调用 add(17, 25):')\n"
    "        res = await c.call_tool('add', {'a': 17, 'b': 25})   # 真实 MCP: tools/call\n"
    "        print('  结果:', getattr(res, 'data', None) if getattr(res, 'data', None) is not None\n"
    "              else res.content[0].text)\n"
    "        res = await c.call_tool('search_notes', {'query': 'who is oncall'})\n"
    "        print('  search_notes 结果:', getattr(res, 'data', None) if getattr(res, 'data', None) is not None\n"
    "              else res.content[0].text)\n"
    "\n"
    "if not HAVE_FASTMCP:\n"
    "    print('⚠️ 跳过协议演示。')\n"
    "else:\n"
    "    asyncio.run(mcp_protocol_demo())"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. 把 MCP 工具桥接给真实 Claude

MCP 工具的 schema 和 Anthropic 工具用法几乎一一对应。我们把每个 MCP 工具转成 Anthropic 的工具定义，
然后跑一个**真实的工具循环**：Claude 决定调用哪个工具 → 我们通过 MCP 客户端**真实执行** → 把结果喂回 →
直到 Claude 给出最终答案。这就是 Claude Code / Cursor 等通过 MCP 用工具的真实链路。
""")

nb.code(
    "async def run_claude_with_mcp(query, max_turns=6):\n"
    "    async with Client(mcp) as mcp_client:\n"
    "        tools = await mcp_client.list_tools()\n"
    "        # MCP 工具 -> Anthropic 工具定义\n"
    "        anthropic_tools = [{'name': t.name, 'description': t.description or '',\n"
    "                            'input_schema': t.inputSchema} for t in tools]\n"
    "        messages = [{'role': 'user', 'content': query}]\n"
    "        for _ in range(max_turns):\n"
    "            resp = client.messages.create(model=MODEL, max_tokens=1000,\n"
    "                                           tools=anthropic_tools, messages=messages)\n"
    "            if resp.stop_reason != 'tool_use':\n"
    "                return next((b.text for b in resp.content if b.type=='text'), '')\n"
    "            messages.append({'role': 'assistant', 'content': resp.content})\n"
    "            results = []\n"
    "            for b in resp.content:\n"
    "                if b.type == 'tool_use':\n"
    "                    r = await mcp_client.call_tool(b.name, b.input)   # 真实 MCP 执行\n"
    "                    val = getattr(r, 'data', None)\n"
    "                    if val is None:\n"
    "                        val = r.content[0].text\n"
    "                    print(f'    🔧 Claude 调用 MCP 工具 {b.name}({b.input}) -> {val}')\n"
    "                    results.append({'type': 'tool_result', 'tool_use_id': b.id, 'content': str(val)})\n"
    "            messages.append({'role': 'user', 'content': results})\n"
    "        return '(达到最大轮数)'\n"
    "\n"
    "if not (HAVE_FASTMCP and READY):\n"
    "    print('⚠️ 跳过 Claude 调用（需要 fastmcp + anthropic + API key）。')\n"
    "else:\n"
    "    q = ('用工具回答：17 加 25 等于多少？另外句子 \"the quick brown fox jumps\" 有几个单词？'\n"
    "         '本周谁值班？')\n"
    "    print('问题:', q, '\\n')\n"
    "    answer = asyncio.run(run_claude_with_mcp(q))\n"
    "    print('\\nClaude 最终回答:\\n', answer)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. 动手扩展

1. **加治理**：仿照教程 4，给每个工具加作用域检查与审计——在桥接层（执行 `call_tool` 前）做拦截。
2. **走真实传输**：把服务器用 `mcp.run(transport='streamable-http', port=8000)` 起在 HTTP 上，
   再用 `Client('http://127.0.0.1:8000/mcp')` 连接（真实网络传输，可横向扩展）。
3. **接入官方 MCP 生态**：用 `anthropic.lib.tools.mcp` 的 `async_mcp_tool` + `client.beta.messages.tool_runner`
   让 SDK 自动处理工具循环（见 claude-api 文档）。
4. **真实第三方 MCP 服务器**：把 `Client` 指向一个真实的远程 MCP 服务器（如 GitHub MCP），让 Claude 用它的工具。
5. **资源与提示**：除了工具，MCP 还能暴露 resources 和 prompts——给服务器加一个 `@mcp.resource`。
""")

nb.md(r"""
## 5. 从这个真实集成到生产

| 本教程 | 生产对应 |
|---|---|
| `@mcp.tool()` + FastMCP | 同样的 FastMCP，外加 OAuth 2.1 作用域、OPA 策略门（见教程 4）|
| 内存 `Client(mcp)` | **StreamableHTTP** 传输 + 负载均衡，无状态横向扩展 |
| 手写工具循环 | SDK `tool_runner` 或 **Managed Agents**（Anthropic 托管循环）|
| 三个玩具工具 | 10+ 内部工具（Postgres/Jira/Datadog…）+ 注册中心 + 审计 |

> 你已经用**真实的 MCP 框架和真实的 Claude** 端到端跑通了"模型通过 MCP 协议调用工具"这条核心链路。
""")

nb.save("10_mcp_real.ipynb")
