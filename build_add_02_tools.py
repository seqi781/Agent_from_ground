# -*- coding: utf-8 -*-
"""addition/02 工具调用 (Tool / Function Calling)。纯标准库，可运行。"""
from nb_builder import Notebook

nb = Notebook(title="工具调用 (Function Calling)：现代 agent 和大模型对接工具的标准方式")

nb.md(r"""
> `addition/` 第 2 课。上一课的 ReAct 用"文本格式"让模型说出行动；这一课讲**工业标准做法**——
> **结构化工具调用 (function calling / tool use)**。Claude、GPT 等现代模型原生支持它，比解析文本可靠得多。
""")

nb.md(r"""
## 0. 从"解析文本"到"结构化调用"

ReAct 让模型输出 `Action: search[...]` 这种文本，我们再用正则去解析——**脆弱、易出错**。

现代模型支持**工具调用**：你用 **JSON Schema** 把每个工具的名字、用途、参数描述清楚，
模型会直接返回一个**结构化的调用请求**（工具名 + 参数 JSON），不用你解析自由文本。

```
你 -> 模型: 这是用户问题 + 可用工具列表(JSON Schema)
模型 -> 你: {"tool": "get_weather", "args": {"city": "北京"}}   ← 结构化，不是自由文本
你   -> 执行工具，把结果还给模型
模型 -> 你: 最终自然语言回答
```

学习目标：
1. 学会用 **JSON Schema 描述工具**（这是和模型沟通工具的"合同"）。
2. 实现一个工具注册表 + 调用分发器。
3. 跑通一个完整的"模型决定调用 → 执行 → 模型总结"的回合。
4. 理解**并行工具调用**和**参数校验**为什么重要。
""")

nb.code(
    "import json, inspect\n"
    "print('开始。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. 用 JSON Schema 描述工具

模型怎么知道有哪些工具、每个工具要什么参数？答案是你给它一份 **工具规格 (tool spec)**，
通常是 JSON Schema。下面定义两个工具的规格。
""")

nb.code(
    "TOOL_SPECS = [\n"
    "    {\n"
    "        'name': 'get_weather',\n"
    "        'description': '查询某个城市的当前天气',\n"
    "        'input_schema': {\n"
    "            'type': 'object',\n"
    "            'properties': {'city': {'type': 'string', 'description': '城市名'}},\n"
    "            'required': ['city'],\n"
    "        },\n"
    "    },\n"
    "    {\n"
    "        'name': 'convert_currency',\n"
    "        'description': '货币换算',\n"
    "        'input_schema': {\n"
    "            'type': 'object',\n"
    "            'properties': {\n"
    "                'amount': {'type': 'number'},\n"
    "                'from': {'type': 'string'}, 'to': {'type': 'string'},\n"
    "            },\n"
    "            'required': ['amount', 'from', 'to'],\n"
    "        },\n"
    "    },\n"
    "]\n"
    "print(json.dumps(TOOL_SPECS[0], ensure_ascii=False, indent=2))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. 工具的真实实现 + 注册表

规格 (spec) 是给模型看的"说明书"，下面是工具的**真实代码**。我们用一个注册表把名字映射到函数。
""")

nb.code(
    "def get_weather(city):\n"
    "    fake = {'北京': '晴 26°C', '上海': '多云 24°C'}\n"
    "    return fake.get(city, '未知城市')\n"
    "\n"
    "def convert_currency(amount, **kw):\n"
    "    rates = {('USD', 'CNY'): 7.2, ('CNY', 'USD'): 1/7.2}\n"
    "    rate = rates.get((kw['from'], kw['to']))\n"
    "    return round(amount * rate, 2) if rate else '不支持的货币对'\n"
    "\n"
    "REGISTRY = {'get_weather': get_weather, 'convert_currency': convert_currency}\n"
    "print('已注册工具:', list(REGISTRY))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. 参数校验：别让模型乱传参数

模型可能传错参数（少了必填项、类型不对）。**调用前一定要校验**——这是生产 agent 的安全底线。
我们写一个迷你的 schema 校验器。
""")

nb.code(
    "def validate(args, schema):\n"
    "    props = schema.get('properties', {})\n"
    "    for req in schema.get('required', []):\n"
    "        if req not in args:\n"
    "            return False, f'缺少必填参数: {req}'\n"
    "    for k, v in args.items():\n"
    "        if k in props:\n"
    "            t = props[k]['type']\n"
    "            ok = (t == 'string' and isinstance(v, str)) or \\\n"
    "                 (t == 'number' and isinstance(v, (int, float))) or \\\n"
    "                 (t == 'object' and isinstance(v, dict))\n"
    "            if not ok:\n"
    "                return False, f'参数 {k} 类型应为 {t}'\n"
    "    return True, 'ok'\n"
    "\n"
    "print(validate({'city': '北京'}, TOOL_SPECS[0]['input_schema']))\n"
    "print(validate({}, TOOL_SPECS[0]['input_schema']))            # 缺参数\n"
    "print(validate({'city': 123}, TOOL_SPECS[0]['input_schema'])) # 类型错"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. 模型"返回结构化调用"长什么样

真实模型会返回类似下面的结构（Claude 的 `tool_use` 块 / OpenAI 的 `tool_calls`）。
我们用一个 MockLLM 模拟它：根据用户问题，返回该调哪个工具、传什么参数。
""")

nb.code(
    "class MockToolLLM:\n"
    "    def decide(self, user_msg):\n"
    "        # 真实模型基于语义决定；这里用关键词模拟，返回结构化调用\n"
    "        if '天气' in user_msg:\n"
    "            city = '北京' if '北京' in user_msg else '上海'\n"
    "            return {'type': 'tool_use', 'name': 'get_weather', 'args': {'city': city}}\n"
    "        if '美元' in user_msg or '换' in user_msg:\n"
    "            return {'type': 'tool_use', 'name': 'convert_currency',\n"
    "                    'args': {'amount': 100, 'from': 'USD', 'to': 'CNY'}}\n"
    "        return {'type': 'text', 'text': '我不确定该用哪个工具。'}\n"
    "    def summarize(self, user_msg, tool_name, result):\n"
    "        return f'根据 {tool_name} 的结果，答复你：{result}'\n"
    "\n"
    "llm = MockToolLLM()\n"
    "print(llm.decide('北京今天天气怎么样？'))\n"
    "print(llm.decide('100 美元换成人民币是多少？'))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 5. 完整回合：决定 → 校验 → 执行 → 总结

把上面所有部分串起来，跑一个完整的工具调用回合。
""")

nb.code(
    "SPEC_BY_NAME = {s['name']: s for s in TOOL_SPECS}\n"
    "\n"
    "def run_turn(user_msg, llm):\n"
    "    print(f'用户: {user_msg}')\n"
    "    decision = llm.decide(user_msg)\n"
    "    if decision['type'] == 'text':\n"
    "        print('模型直接回答:', decision['text']); return\n"
    "    name, args = decision['name'], decision['args']\n"
    "    print(f'  模型决定调用工具: {name}({args})')\n"
    "    ok, msg = validate(args, SPEC_BY_NAME[name]['input_schema'])\n"
    "    if not ok:\n"
    "        print('  参数校验失败:', msg); return\n"
    "    result = REGISTRY[name](**args)\n"
    "    print(f'  工具返回: {result}')\n"
    "    print('  最终回答:', llm.summarize(user_msg, name, result))\n"
    "\n"
    "run_turn('北京今天天气怎么样？', llm)\n"
    "print()\n"
    "run_turn('帮我把 100 美元换成人民币', llm)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 6. 进阶：并行工具调用 & 自动生成 schema

**并行调用**：现代模型一次可以请求调用**多个**工具（比如同时查北京和上海的天气），
你并行执行后把结果一起还回去，省时间。

**自动生成 schema**：手写 JSON Schema 很烦。实战中常用装饰器/反射从 Python 函数签名**自动生成** spec
（FastMCP、各 agent 框架都这么做）。下面演示从函数签名自动抽取参数。
""")

nb.code(
    "def auto_schema(func):\n"
    "    sig = inspect.signature(func)\n"
    "    props, required = {}, []\n"
    "    for name, p in sig.parameters.items():\n"
    "        if p.kind == p.VAR_KEYWORD:\n"
    "            continue\n"
    "        props[name] = {'type': 'string'}   # 简化：默认 string\n"
    "        if p.default is p.empty:\n"
    "            required.append(name)\n"
    "    return {'name': func.__name__, 'description': (func.__doc__ or '').strip(),\n"
    "            'input_schema': {'type': 'object', 'properties': props, 'required': required}}\n"
    "\n"
    "def search_docs(query):\n"
    "    ' 在文档库中搜索 '\n"
    "    return []\n"
    "\n"
    "print(json.dumps(auto_schema(search_docs), ensure_ascii=False, indent=2))"
)

nb.md(r"""
## 7. 动手练习

1. 加一个 `calculator` 工具（带 spec + 实现 + 注册），让模型在被问算术时调用它。
2. 让 `MockToolLLM.decide` 返回一个**列表**（多个工具调用），改写 `run_turn` 支持并行执行。
3. 给 `validate` 增加"枚举值"校验（比如货币只能是 USD/CNY/EUR）。
4. 把 `MockToolLLM` 换成真实 Claude API 的 tool use：传入 `TOOL_SPECS`，让模型自己决定调用哪个工具。

> 🔑 记住：ReAct（上一课）和工具调用（这一课）是**同一件事的两种实现**。
> ReAct 用文本约定，工具调用用结构化协议。现代生产系统几乎都用后者，因为更可靠。
""")

nb.save("addition/02_tool_calling.ipynb")
