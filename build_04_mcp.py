# -*- coding: utf-8 -*-
"""构建教程 4：带注册中心与治理的 MCP 服务器。
生成 04_mcp_server_with_registry.ipynb。纯标准库（json/http.server/urllib/threading...），可本地运行。
我们真的实现 MCP 的 JSON-RPC 协议（initialize / tools/list / tools/call），并起一个真实 HTTP 端点。"""
from nb_builder import Notebook

nb = Notebook(title="MCP 服务器实战：协议、OAuth 作用域、OPA 策略、注册中心与审计")

nb.md(r"""
> 本教程对应 *AI Engineering from Scratch · Capstone 13 — MCP Server with Registry and Governance*。
>
> **MCP (Model Context Protocol)** 在 2026 年已经成为 Claude Code、Cursor、Gemini CLI 等所有 agent
> 调用工具的**事实标准**。难点不在"写一个工具"（FastMCP 让这很简单），而在**企业级地部署**它：
> 按租户的 OAuth 2.1 作用域、对破坏性工具的 OPA 策略门、StreamableHTTP 无状态横向扩展、
> 一个让平台团队发现/校验/启停服务的**注册中心**、以及每次工具调用的**审计日志**。
>
> **本教程的目标**：不用 FastMCP、不用任何第三方库，用纯 Python **亲手实现一个真正能跑的 MCP 服务器**：
> 真实的 JSON-RPC 协议、作用域校验、策略门、审计、破坏性工具的人工审批、`.well-known` 能力清单、
> 注册中心，最后**起一个真实 HTTP 端点并做并发负载测试**。把协议吃透，换成 FastMCP 只是换语法。
""")

nb.md(r"""
## 0. MCP 是什么 & 学习目标

一句话：**MCP 让"模型/agent"和"工具/数据源"之间用一套统一的 JSON-RPC 协议对话**。
服务器暴露若干**工具 (tools)**，客户端（agent）通过三个核心方法使用它们：

- `initialize` —— 握手，交换协议版本和能力
- `tools/list` —— 列出有哪些工具、各自的参数 schema
- `tools/call` —— 调用某个工具，传参，拿结果

2026 生产形态 = **StreamableHTTP 传输（无状态、可横向扩展）+ OAuth 2.1 作用域 + OPA 策略门 + 注册中心**。

**学习目标**
1. 手写 **JSON-RPC 2.0** 的请求/响应。
2. 实现 MCP 三大方法，暴露 10 个"内部工具"。
3. **OAuth 2.1 作用域**：token 带 `jira:read`、`postgres:query:readonly` 等，**每次调用**都校验。
4. **OPA 风格策略门**：作用域许可、PII 脱敏、负载大小上限。
5. **审计日志**：append-only JSONL + PII 脱敏。
6. **破坏性工具分离 + 人工审批**：`approved:by:human` 短时作用域提升（Slack 审批卡）。
7. **注册中心**：`.well-known/mcp-capabilities` 能力清单 + 发现/校验/启停。
8. 起一个**真实 HTTP 服务器**，做 **100 并发负载测试**，演示无状态横向扩展。

**环境**：纯标准库。
""")

nb.code(
    "import json, re, time, base64, hashlib, threading, urllib.request, urllib.error\n"
    "from dataclasses import dataclass, field\n"
    "from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer\n"
    "from concurrent.futures import ThreadPoolExecutor\n"
    "print('MCP 教程环境就绪（纯标准库）。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. JSON-RPC 2.0：MCP 的对话格式

MCP 的每条消息都是一个 **JSON-RPC 2.0** 对象。请求长这样：

```json
{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
 "params": {"name": "postgres.readonly", "arguments": {"sql": "SELECT 1"}}}
```

响应要么带 `result`（成功），要么带 `error`（失败）。先写两个小工具函数构造它们。
""")

nb.code(
    "def rpc_request(method, params=None, id=1):\n"
    "    return {'jsonrpc': '2.0', 'id': id, 'method': method, 'params': params or {}}\n"
    "\n"
    "def rpc_result(id, result):\n"
    "    return {'jsonrpc': '2.0', 'id': id, 'result': result}\n"
    "\n"
    "def rpc_error(id, code, message):\n"
    "    # JSON-RPC 标准错误码：-32601 方法不存在, -32602 参数非法, -32603 内部错误\n"
    "    return {'jsonrpc': '2.0', 'id': id, 'error': {'code': code, 'message': message}}\n"
    "\n"
    "print(json.dumps(rpc_request('tools/call',\n"
    "      {'name': 'postgres.readonly', 'arguments': {'sql': 'SELECT 1'}}), ensure_ascii=False))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. 定义工具：带类型 schema 和作用域标签

每个工具都有：名字、描述、**参数 schema**（JSON Schema，让客户端知道怎么调）、
一个**作用域标签** (scope，比如 `jira:read`)、一个处理函数 handler、以及是否**破坏性** (destructive)。

为了能本地跑，10 个"内部工具"用**假数据**实现，但调用流程、schema、作用域都是真的。
""")

nb.code(
    "@dataclass\n"
    "class Tool:\n"
    "    name: str\n"
    "    description: str\n"
    "    scope: str                 # 调用所需的 OAuth 作用域\n"
    "    input_schema: dict         # JSON Schema\n"
    "    handler: object            # 函数: (args) -> dict\n"
    "    destructive: bool = False  # 是否会修改状态（需人工审批）\n"
    "\n"
    "# ---- 各工具的 handler（假数据，但返回结构真实）----\n"
    "def h_postgres(args):\n"
    "    sql = args.get('sql', '')\n"
    "    if not sql.strip().lower().startswith('select'):\n"
    "        raise ValueError('只读库仅允许 SELECT')   # 只读强制\n"
    "    return {'rows': [{'id': 1, 'email': 'alice@corp.com', 'name': 'Alice'}]}\n"
    "def h_s3(args):\n"
    "    return {'objects': ['logs/2026-06-14.gz', 'data/users.parquet'][: args.get('limit', 2)]}\n"
    "def h_jira(args):\n"
    "    return {'issues': [{'key': 'ENG-42', 'summary': 'fix login'}], 'query': args.get('q', '')}\n"
    "def h_linear(args):\n"
    "    return {'issues': [{'id': 'LIN-7', 'title': 'cache bug'}]}\n"
    "def h_datadog(args):\n"
    "    return {'metric': args.get('metric', 'cpu'), 'points': [0.31, 0.42, 0.39]}\n"
    "def h_github(args):\n"
    "    return {'repo': args.get('repo', 'acme/widget'), 'open_prs': 3}\n"
    "def h_notion(args):\n"
    "    return {'pages': ['Onboarding', 'Runbook']}\n"
    "def h_slack(args):\n"
    "    return {'messages': [{'user': 'u42', 'text': 'deploy done'}]}\n"
    "def h_salesforce(args):\n"
    "    return {'accounts': [{'id': 'ACC-1', 'name': 'Globex'}]}\n"
    "def h_pagerduty(args):\n"
    "    return {'oncall': 'u17', 'phone': '555-123-4567'}\n"
    "\n"
    "READONLY_TOOLS = [\n"
    "    Tool('postgres.readonly', '只读 SQL 查询', 'postgres:query:readonly',\n"
    "         {'type': 'object', 'properties': {'sql': {'type': 'string'}}, 'required': ['sql']}, h_postgres),\n"
    "    Tool('s3.list', '列出 S3 对象', 's3:list',\n"
    "         {'type': 'object', 'properties': {'limit': {'type': 'integer'}}}, h_s3),\n"
    "    Tool('jira.search', '搜索 Jira', 'jira:read',\n"
    "         {'type': 'object', 'properties': {'q': {'type': 'string'}}}, h_jira),\n"
    "    Tool('linear.search', '搜索 Linear', 'linear:read', {'type': 'object'}, h_linear),\n"
    "    Tool('datadog.query', '查询 Datadog 指标', 'datadog:query',\n"
    "         {'type': 'object', 'properties': {'metric': {'type': 'string'}}}, h_datadog),\n"
    "    Tool('github.readonly', '只读 GitHub', 'github:read', {'type': 'object'}, h_github),\n"
    "    Tool('notion.search', '搜索 Notion', 'notion:read', {'type': 'object'}, h_notion),\n"
    "    Tool('slack.search', '搜索 Slack', 'slack:read', {'type': 'object'}, h_slack),\n"
    "    Tool('salesforce.read', '只读 Salesforce', 'salesforce:read', {'type': 'object'}, h_salesforce),\n"
    "    Tool('pagerduty.oncall', '查询值班', 'pagerduty:read', {'type': 'object'}, h_pagerduty),\n"
    "]\n"
    "print(f'已定义 {len(READONLY_TOOLS)} 个只读工具:', [t.name for t in READONLY_TOOLS])"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. OAuth 2.1 作用域 + OPA 风格策略门

**作用域 (scope)**：访问令牌 (token) 携带一组权限，比如 `{'jira:read', 's3:list'}`。
MCP 服务器在**每一次工具调用时**检查该工具要求的 scope 是否在 token 里——
不是只在会话开始检查一次。

**OPA 策略门**：真实系统用 Open Policy Agent + Rego 规则。我们用一个 Python 函数模拟"策略决策服务"：
检查作用域、施加**负载大小上限**、对返回结果做 **PII 脱敏**（练习 2 的要求：脱敏 email/ssn/phone 列）。
""")

nb.code(
    "@dataclass\n"
    "class Token:\n"
    "    user: str\n"
    "    scopes: set\n"
    "    elevated_at: float = 0.0   # 'approved:by:human' 提升的时间戳\n"
    "\n"
    "MAX_PAYLOAD = 4096   # 负载大小上限（字节）\n"
    "PII_COLUMNS = {'email', 'ssn', 'phone'}\n"
    "\n"
    "def redact_pii(obj):\n"
    "    # 递归地把名为 email/ssn/phone 的字段值打码（OPA 策略的一部分）\n"
    "    if isinstance(obj, dict):\n"
    "        return {k: ('[REDACTED]' if k in PII_COLUMNS else redact_pii(v)) for k, v in obj.items()}\n"
    "    if isinstance(obj, list):\n"
    "        return [redact_pii(x) for x in obj]\n"
    "    return obj\n"
    "\n"
    "def policy_decision(tool, token, args, result=None):\n"
    "    # 返回 (allow: bool, reason: str, transformed_result)\n"
    "    # 1) 作用域检查\n"
    "    if tool.scope not in token.scopes:\n"
    "        return False, f'缺少作用域 {tool.scope}', None\n"
    "    # 2) 破坏性工具需要 15 分钟内的人工审批提升\n"
    "    if tool.destructive:\n"
    "        if 'approved:by:human' not in token.scopes or (time.time() - token.elevated_at) > 15 * 60:\n"
    "            return False, '破坏性工具需要 15 分钟内的人工审批 (approved:by:human)', None\n"
    "    # 3) 负载大小上限\n"
    "    if len(json.dumps(args)) > MAX_PAYLOAD:\n"
    "        return False, '请求负载超过上限', None\n"
    "    # 4) PII 脱敏（对结果）\n"
    "    if result is not None:\n"
    "        return True, 'ok', redact_pii(result)\n"
    "    return True, 'ok', None\n"
    "\n"
    "tok = Token('u42', {'postgres:query:readonly', 'jira:read'})\n"
    "pg = READONLY_TOOLS[0]\n"
    "print('作用域检查(有权限):', policy_decision(pg, tok, {'sql': 'SELECT 1'})[:2])\n"
    "print('作用域检查(无权限):', policy_decision(READONLY_TOOLS[4], tok, {})[:2])\n"
    "print('PII 脱敏演示:', policy_decision(pg, tok, {'sql': 'SELECT 1'},\n"
    "      {'rows': [{'name': 'Alice', 'email': 'a@b.com'}]})[2])"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. 审计日志：append-only JSONL + PII 脱敏

企业安全审查要求**每一次工具调用都留痕**：谁、调了什么、参数、结果、成败。
写入前先脱敏 PII（真实系统用 Presidio）。日志是**只追加** (append-only) 的 JSONL。
""")

nb.code(
    "AUDIT_FILE = 'mcp_audit.jsonl'\n"
    "open(AUDIT_FILE, 'w').close()   # 清空，便于演示\n"
    "_audit_lock = threading.Lock()\n"
    "\n"
    "def audit(user, tool_name, args, result, outcome):\n"
    "    entry = {'ts': round(time.time(), 3), 'user': user, 'tool': tool_name,\n"
    "             'args': redact_pii(args), 'result': redact_pii(result), 'outcome': outcome}\n"
    "    with _audit_lock:                      # 并发安全\n"
    "        with open(AUDIT_FILE, 'a', encoding='utf-8') as f:\n"
    "            f.write(json.dumps(entry, ensure_ascii=False) + '\\n')\n"
    "    return entry\n"
    "\n"
    "print('审计示例:', audit('u42', 'pagerduty.oncall', {}, {'oncall': 'u17', 'phone': '555-123-4567'}, 'ok'))\n"
    "print('注意 phone 已被脱敏。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 5. MCP 服务器核心：处理 initialize / tools/list / tools/call

现在把工具、作用域、策略、审计组装成一个 `MCPServer`，它接收 JSON-RPC 请求并按 MCP 规范回应。

注意 `tools/call` 的返回结构是 MCP 规定的：`{"content": [{"type": "text", "text": ...}], "isError": bool}`。
""")

nb.code(
    "class MCPServer:\n"
    "    PROTOCOL_VERSION = '2026-03-26'\n"
    "    def __init__(self, name, tools):\n"
    "        self.name = name\n"
    "        self.tools = {t.name: t for t in tools}\n"
    "    def handle(self, request, token):\n"
    "        # request: JSON-RPC dict; token: Token（来自 HTTP Authorization 头）\n"
    "        rid = request.get('id')\n"
    "        method = request.get('method')\n"
    "        params = request.get('params', {})\n"
    "        if method == 'initialize':\n"
    "            return rpc_result(rid, {'protocolVersion': self.PROTOCOL_VERSION,\n"
    "                                    'capabilities': {'tools': {}},\n"
    "                                    'serverInfo': {'name': self.name, 'version': '1.0'}})\n"
    "        if method == 'tools/list':\n"
    "            return rpc_result(rid, {'tools': [\n"
    "                {'name': t.name, 'description': t.description, 'inputSchema': t.input_schema,\n"
    "                 '_scope': t.scope} for t in self.tools.values()]})\n"
    "        if method == 'tools/call':\n"
    "            return self._call_tool(rid, params, token)\n"
    "        return rpc_error(rid, -32601, f'未知方法: {method}')\n"
    "    def _call_tool(self, rid, params, token):\n"
    "        name = params.get('name'); args = params.get('arguments', {})\n"
    "        tool = self.tools.get(name)\n"
    "        if not tool:\n"
    "            return rpc_error(rid, -32602, f'未知工具: {name}')\n"
    "        # 策略门：作用域 / 审批 / 负载\n"
    "        allow, reason, _ = policy_decision(tool, token, args)\n"
    "        if not allow:\n"
    "            audit(token.user, name, args, {'denied': reason}, 'denied')\n"
    "            return rpc_result(rid, {'content': [{'type': 'text', 'text': f'拒绝: {reason}'}], 'isError': True})\n"
    "        # 执行工具\n"
    "        try:\n"
    "            raw = tool.handler(args)\n"
    "        except Exception as e:\n"
    "            audit(token.user, name, args, {'error': str(e)}, 'error')\n"
    "            return rpc_result(rid, {'content': [{'type': 'text', 'text': f'错误: {e}'}], 'isError': True})\n"
    "        # 对结果再过一遍策略（PII 脱敏）\n"
    "        _, _, safe = policy_decision(tool, token, args, raw)\n"
    "        audit(token.user, name, args, safe, 'ok')\n"
    "        return rpc_result(rid, {'content': [{'type': 'text',\n"
    "                                'text': json.dumps(safe, ensure_ascii=False)}], 'isError': False})\n"
    "\n"
    "server = MCPServer('internal-tools', READONLY_TOOLS)\n"
    "print('MCP 服务器已就绪，工具数:', len(server.tools))"
)

nb.code(
    "# 走一遍完整流程：握手 -> 列工具 -> 调用\n"
    "token = Token('u42', {'postgres:query:readonly', 's3:list', 'jira:read'})\n"
    "\n"
    "print('--- initialize ---')\n"
    "print(server.handle(rpc_request('initialize'), token)['result']['serverInfo'])\n"
    "\n"
    "print('\\n--- tools/list（前 3 个）---')\n"
    "for t in server.handle(rpc_request('tools/list'), token)['result']['tools'][:3]:\n"
    "    print(f\"  {t['name']:<22} scope={t['_scope']}\")\n"
    "\n"
    "print('\\n--- tools/call: postgres.readonly ---')\n"
    "resp = server.handle(rpc_request('tools/call',\n"
    "        {'name': 'postgres.readonly', 'arguments': {'sql': 'SELECT * FROM users'}}), token)\n"
    "print('  结果:', resp['result']['content'][0]['text'], ' (email 已脱敏)')\n"
    "\n"
    "print('\\n--- tools/call: 无作用域的工具（datadog）---')\n"
    "resp = server.handle(rpc_request('tools/call', {'name': 'datadog.query', 'arguments': {}}), token)\n"
    "print('  结果:', resp['result']['content'][0]['text'], ' isError =', resp['result']['isError'])"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 6. 破坏性工具分离 + 人工审批（作用域提升）

会**修改状态**的工具（创建 Jira、写库）风险高，放在**第二台更严格的服务器**上。
它们要求 token 带 `approved:by:human` 作用域，且是 **15 分钟内**通过 Slack 审批卡提升的。
我们模拟这个 Slack 审批流程。
""")

nb.code(
    "def h_jira_create(args):\n"
    "    return {'created': {'key': 'ENG-99', 'summary': args.get('summary', '')}}\n"
    "def h_pg_write(args):\n"
    "    return {'written': True, 'rows_affected': 1}\n"
    "\n"
    "DESTRUCTIVE_TOOLS = [\n"
    "    Tool('jira.create', '创建 Jira issue', 'jira:write',\n"
    "         {'type': 'object', 'properties': {'summary': {'type': 'string'}}}, h_jira_create, destructive=True),\n"
    "    Tool('postgres.write', '写数据库', 'postgres:write', {'type': 'object'}, h_pg_write, destructive=True),\n"
    "]\n"
    "destructive_server = MCPServer('destructive-tools', DESTRUCTIVE_TOOLS)\n"
    "\n"
    "def slack_approval(token):\n"
    "    # 模拟：平台团队在 Slack 卡片上点了『批准』，授予 15 分钟的人工审批作用域\n"
    "    print('  💬 [Slack] 审批卡：用户 %s 请求破坏性操作 -> 点击 [批准]' % token.user)\n"
    "    token.scopes = token.scopes | {'approved:by:human'}\n"
    "    token.elevated_at = time.time()\n"
    "    return token\n"
    "\n"
    "dtok = Token('u42', {'jira:write'})\n"
    "print('--- 未经审批，直接创建 Jira（应被拒）---')\n"
    "r = destructive_server.handle(rpc_request('tools/call',\n"
    "      {'name': 'jira.create', 'arguments': {'summary': 'new task'}}), dtok)\n"
    "print('  ', r['result']['content'][0]['text'])\n"
    "\n"
    "print('--- 经过 Slack 人工审批后再试 ---')\n"
    "dtok = slack_approval(dtok)\n"
    "r = destructive_server.handle(rpc_request('tools/call',\n"
    "      {'name': 'jira.create', 'arguments': {'summary': 'new task'}}), dtok)\n"
    "print('  ', r['result']['content'][0]['text'], ' isError =', r['result']['isError'])"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 7. 注册中心：`.well-known/mcp-capabilities` 能力清单

每台 MCP 服务器都暴露一份 **能力清单 (capability manifest)**，放在 `.well-known/mcp-capabilities`，
内容包括：工具列表、作用域要求、传输地址、负责团队、SLO。

**注册中心**是一个独立服务：它**轮询**各服务器的清单、用 JSON Schema **校验**、建立索引，
并提供发现/搜索/启停 UI。下面实现"生成清单"和"注册中心索引"。
""")

nb.code(
    "def capability_manifest(server, transport_url, owner, slo='99.9%'):\n"
    "    return {\n"
    "        'schemaVersion': '2026-03-26',\n"
    "        'server': server.name,\n"
    "        'transport': {'type': 'streamable-http', 'url': transport_url},\n"
    "        'owner': owner, 'slo': slo,\n"
    "        'tools': [{'name': t.name, 'scope': t.scope, 'destructive': t.destructive}\n"
    "                  for t in server.tools.values()],\n"
    "    }\n"
    "\n"
    "class Registry:\n"
    "    REQUIRED = {'schemaVersion', 'server', 'transport', 'tools', 'owner'}\n"
    "    def __init__(self):\n"
    "        self.index = {}\n"
    "        self.enabled = {}\n"
    "    def validate(self, manifest):\n"
    "        missing = self.REQUIRED - set(manifest)\n"
    "        return (not missing), (f'缺字段 {missing}' if missing else 'ok')\n"
    "    def register(self, manifest):\n"
    "        ok, reason = self.validate(manifest)\n"
    "        if not ok:\n"
    "            print(f'  ❌ 校验失败 ({manifest.get(\"server\")}): {reason}'); return False\n"
    "        self.index[manifest['server']] = manifest\n"
    "        self.enabled[manifest['server']] = True\n"
    "        print(f'  ✅ 已注册 {manifest[\"server\"]}（{len(manifest[\"tools\"])} 工具, owner={manifest[\"owner\"]}）')\n"
    "        return True\n"
    "    def search(self, scope_substr):\n"
    "        hits = []\n"
    "        for srv, m in self.index.items():\n"
    "            for t in m['tools']:\n"
    "                if scope_substr in t['scope'] and self.enabled[srv]:\n"
    "                    hits.append((srv, t['name'], t['scope']))\n"
    "        return hits\n"
    "    def set_enabled(self, server_name, on):\n"
    "        self.enabled[server_name] = on\n"
    "        print(f'  {server_name} -> {\"启用\" if on else \"停用\"}')\n"
    "\n"
    "registry = Registry()\n"
    "registry.register(capability_manifest(server, 'https://mcp.internal/tools', 'platform-team'))\n"
    "registry.register(capability_manifest(destructive_server, 'https://mcp.internal/destructive', 'security-team'))\n"
    "print('\\n搜索包含 read 作用域的工具:')\n"
    "for hit in registry.search('read'): print('  ', hit)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 8. StreamableHTTP：起一个真实的 HTTP 端点

到这里我们的 MCP 服务器还只在内存里。真实部署用 **StreamableHTTP**：一个 HTTP 端点接收 JSON-RPC POST，
**无状态**（不依赖会话粘连）——所以可以放在负载均衡后面横向扩展。

下面用标准库 `http.server` **真的起一个 HTTP 服务器**，从 `Authorization` 头解析 token，
转交给我们的 `MCPServer`。然后用 `urllib` 像真客户端一样 POST 调用它。
""")

nb.code(
    "# token 存储：真实系统用 OAuth introspection；这里用一个内存表模拟『token -> 权限』\n"
    "TOKEN_DB = {\n"
    "    'tok-readonly': Token('u42', {'postgres:query:readonly', 's3:list', 'jira:read', 'datadog:query'}),\n"
    "    'tok-empty': Token('u99', set()),\n"
    "}\n"
    "\n"
    "def make_handler(mcp_server):\n"
    "    class MCPHTTPHandler(BaseHTTPRequestHandler):\n"
    "        def log_message(self, *a):\n"
    "            pass   # 关掉默认日志，保持输出干净\n"
    "        def do_POST(self):\n"
    "            # 1) 从 Authorization 头取 token（OAuth 2.1 Bearer）\n"
    "            auth = self.headers.get('Authorization', '')\n"
    "            bearer = auth.replace('Bearer ', '')\n"
    "            token = TOKEN_DB.get(bearer)\n"
    "            length = int(self.headers.get('Content-Length', 0))\n"
    "            body = json.loads(self.rfile.read(length) or '{}')\n"
    "            if token is None:\n"
    "                resp = rpc_error(body.get('id'), -32001, '无效 token')\n"
    "            else:\n"
    "                resp = mcp_server.handle(body, token)\n"
    "            data = json.dumps(resp, ensure_ascii=False).encode('utf-8')\n"
    "            self.send_response(200)\n"
    "            self.send_header('Content-Type', 'application/json')\n"
    "            self.end_headers()\n"
    "            self.wfile.write(data)\n"
    "    return MCPHTTPHandler\n"
    "\n"
    "# 绑定到 127.0.0.1 的随机空闲端口\n"
    "class MCPHTTPServer(ThreadingHTTPServer):\n"
    "    request_queue_size = 128   # 更大的监听队列，扛住并发突发\n"
    "    daemon_threads = True\n"
    "httpd = MCPHTTPServer(('127.0.0.1', 0), make_handler(server))\n"
    "port = httpd.server_address[1]\n"
    "threading.Thread(target=httpd.serve_forever, daemon=True).start()\n"
    "URL = f'http://127.0.0.1:{port}/'\n"
    "print('MCP HTTP 服务器已启动:', URL)"
)

nb.code(
    "def mcp_http_call(method, params=None, bearer='tok-readonly', retries=5):\n"
    "    payload = json.dumps(rpc_request(method, params)).encode('utf-8')\n"
    "    for attempt in range(retries):\n"
    "        try:\n"
    "            req = urllib.request.Request(URL, data=payload,\n"
    "                    headers={'Authorization': f'Bearer {bearer}', 'Content-Type': 'application/json'})\n"
    "            with urllib.request.urlopen(req, timeout=5) as r:\n"
    "                return json.loads(r.read())\n"
    "        except (ConnectionError, urllib.error.URLError, OSError):\n"
    "            # 并发突发下偶发连接重置：短暂退避后重试（真实客户端也会重试）\n"
    "            if attempt == retries - 1:\n"
    "                raise\n"
    "            time.sleep(0.05 * (attempt + 1))\n"
    "\n"
    "print('--- 通过真实 HTTP 调用 initialize ---')\n"
    "print(' ', mcp_http_call('initialize')['result']['serverInfo'])\n"
    "print('--- 通过 HTTP 调用 postgres.readonly ---')\n"
    "print(' ', mcp_http_call('tools/call',\n"
    "      {'name': 'postgres.readonly', 'arguments': {'sql': 'SELECT 1'}})['result']['content'][0]['text'])\n"
    "print('--- 用没有任何作用域的 token (tok-empty) ---')\n"
    "print(' ', mcp_http_call('tools/call', {'name': 's3.list', 'arguments': {}},\n"
    "      bearer='tok-empty')['result']['content'][0]['text'])\n"
    "print('--- 用无效 token ---')\n"
    "print(' ', mcp_http_call('initialize', bearer='garbage').get('error'))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 9. 负载测试：100 并发，演示无状态横向扩展

因为 StreamableHTTP **无状态**，每个请求都自带 token、不依赖服务器记住会话，所以可以**并发**地打。
我们用线程池模拟 100 个并发客户端，统计吞吐和成功率。

> 真实系统里你会再加一个副本、让负载均衡把流量摊开——因为无状态，**无需会话粘连**就能横向扩展。
""")

nb.code(
    "def one_client(i):\n"
    "    r = mcp_http_call('tools/call', {'name': 's3.list', 'arguments': {'limit': 1}})\n"
    "    return not r['result']['isError']\n"
    "\n"
    "N = 100\n"
    "t0 = time.time()\n"
    "with ThreadPoolExecutor(max_workers=20) as pool:\n"
    "    results = list(pool.map(one_client, range(N)))\n"
    "elapsed = time.time() - t0\n"
    "ok = sum(results)\n"
    "print(f'{N} 个并发请求完成：成功 {ok}/{N}，耗时 {elapsed:.2f}s，吞吐 ≈ {N/elapsed:.0f} req/s')\n"
    "print('因为无状态，这些请求可以被任意副本处理——这就是横向扩展的基础。')"
)

nb.code(
    "# 用完关掉 HTTP 服务器，释放端口（保持 notebook 干净）\n"
    "httpd.shutdown(); httpd.server_close()\n"
    "print('HTTP 服务器已关闭。')\n"
    "\n"
    "# 看看审计日志攒了多少条\n"
    "with open(AUDIT_FILE, encoding='utf-8') as f:\n"
    "    lines = f.readlines()\n"
    "print(f'审计日志 {AUDIT_FILE} 共 {len(lines)} 条。最后一条:')\n"
    "print(' ', lines[-1].strip())"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 10. 一致性自测 (Conformance)

原课程要求通过官方 MCP 一致性测试套件。我们写一个**迷你一致性自测**，检查我们的实现是否符合协议关键点：
`initialize` 返回协议版本、`tools/list` 返回带 `inputSchema` 的工具、`tools/call` 返回 `content` 数组、
未知方法返回 `-32601`。
""")

nb.code(
    "def conformance(server):\n"
    "    tok = Token('t', {'s3:list'})\n"
    "    checks = []\n"
    "    init = server.handle(rpc_request('initialize'), tok)['result']\n"
    "    checks.append(('initialize 含 protocolVersion', 'protocolVersion' in init))\n"
    "    lst = server.handle(rpc_request('tools/list'), tok)['result']['tools']\n"
    "    checks.append(('tools/list 每个工具有 inputSchema', all('inputSchema' in t for t in lst)))\n"
    "    call = server.handle(rpc_request('tools/call', {'name': 's3.list', 'arguments': {}}), tok)['result']\n"
    "    checks.append(('tools/call 返回 content 数组', isinstance(call.get('content'), list)))\n"
    "    err = server.handle(rpc_request('does/not/exist'), tok)\n"
    "    checks.append(('未知方法返回 -32601', err.get('error', {}).get('code') == -32601))\n"
    "    for name, ok in checks:\n"
    "        print(f\"  {'✅' if ok else '❌'} {name}\")\n"
    "    return all(ok for _, ok in checks)\n"
    "\n"
    "print('MCP 一致性自测：')\n"
    "passed = conformance(server)\n"
    "print('\\n全部通过 🎉' if passed else '\\n有未通过项')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 11. 动手练习（对应原课程 Exercises）

1. **新增工具走注册流程**：仿照 `READONLY_TOOLS` 加一个 `confluence.search` 工具，
   通过 `registry.register` 的校验流程上线——**不改服务器核心代码**。
2. **PII 策略**：扩展 `redact_pii`，让它能脱敏 Postgres 结果里任何名为 `email/ssn/phone` 的列，
   用一个探针查询验证。（提示：本教程已实现基础版，试着加正则匹配文本中的邮箱/电话。）
3. **传输基准**：对比"内存直调 `server.handle`" vs "经 HTTP `mcp_http_call`"的单次延迟，
   报告 p50/p95——理解网络传输的开销。
4. **按租户限流**：给 `policy_decision` 加第二条规则——每租户每工具每分钟最多 N 次调用。
   （提示：用一个 `{(user,tool): [时间戳...]}` 的滑动窗口。）
5. **更严的一致性**：给 `conformance` 增加检查项，比如 `tools/call` 调用不存在的工具要返回 `-32602`。
""")

nb.md(r"""
## 12. 从玩具到真实 MCP 生产栈

| 教学里的部件 | 真实世界换成 |
|---|---|
| 手写 `MCPServer` | **FastMCP** (Python) 或 `@modelcontextprotocol/sdk` (TS) |
| `http.server` | **StreamableHTTP** + AWS ECS Fargate / Fly.io，负载均衡 + 多副本 |
| `TOKEN_DB` 查表 | **OAuth 2.1** + OAuth introspection；工作负载身份用 **SPIFFE/SPIRE** |
| `policy_decision` 函数 | **OPA / Rego** 策略，独立的决策服务，每次调用都问 |
| `slack_approval` 模拟 | 真实 **Slack 交互消息** 审批卡 |
| `Registry` 类 | 自托管注册中心，消费 `.well-known/mcp-capabilities`，带发现/校验/启停 UI |
| `mcp_audit.jsonl` | 按租户的 append-only 审计桶，Presidio 脱敏 PII |
| `conformance()` 自测 | 官方 **MCP conformance suite** |

**MCP 协议本身、作用域治理、策略门、注册中心、审计、无状态扩展——你已经全部跑通了。**

> 📚 延伸阅读：MCP 2026 Roadmap、AAIF Registry spec、AWS ECS 参考部署、FastMCP、Open Policy Agent、SPIFFE/SPIRE。
""")

nb.save("04_mcp_server_with_registry.ipynb")
