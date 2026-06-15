# -*- coding: utf-8 -*-
"""构建教程 8（真实版）：用真实 Hugging Face transformers 在 CPU 上对一个极小真实模型做真训练。
生成 08_finetuning_real.ipynb。
需要: pip install torch transformers datasets （约数百 MB~GB）。无需 GPU。
没装依赖也能打开阅读——每个会用到依赖的单元格都会礼貌跳过并提示安装。"""
from nb_builder import Notebook

nb = Notebook(title="端到端微调（真实版）：用真实 transformers 在 CPU 上真训练一个语言模型")

nb.md(r"""
> 这是教程 2《端到端微调》的**真实版**。教程 2 用纯 Python 把 SFT/DPO 的**数学机制**讲透；
> 本教程把它换成**真实的 Hugging Face `transformers`**：加载一个**极小但真实**的语言模型，
> 在 **CPU** 上跑**真实的训练循环**（真实的前向/反向/梯度更新），看 loss 真实下降，
> 再做**真实的 DPO 偏好对齐**和**真实的 INT8 量化**。
>
> **为什么用极小模型**：原课程用 8B 模型 + 8×H100。我们用 `sshleifer/tiny-gpt2`（参数极少）
> 让**整条流水线在你的笔记本 CPU 上几十秒内真跑完**。换成 `distilgpt2` 或更大的模型，
> **代码一行不用改**——只是更慢、更占内存。机制完全一样。
>
> **环境**：`pip install torch transformers datasets`（无需 GPU）。没装也能阅读本 notebook。
""")

nb.md(r"""
## 0. 依赖检查

没装 `torch`/`transformers` 也能打开阅读——后续每个会用到它们的单元格都会礼貌跳过并提示安装。
""")

nb.code(
    "HAVE_DEPS = False\n"
    "try:\n"
    "    import torch\n"
    "    from transformers import AutoModelForCausalLM, AutoTokenizer\n"
    "    HAVE_DEPS = True\n"
    "    torch.manual_seed(0)\n"
    "    print('✅ torch', torch.__version__, '| transformers 已就绪，可真实训练。')\n"
    "    print('   设备: CPU（无需 GPU；极小模型足够快）')\n"
    "except ImportError as e:\n"
    "    print('⚠️ 缺少依赖:', e)\n"
    "    print('   请先: pip install torch transformers datasets  然后重启内核重跑。')\n"
    "\n"
    "MODEL_NAME = 'sshleifer/tiny-gpt2'   # 极小真实模型，CPU 秒级；可换成 distilgpt2\n"
    "# 占位，保证未装依赖时后续单元格不 NameError\n"
    "tok = None; base_model = None; sft_model = None"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. 加载一个真实的（极小）语言模型

`AutoModelForCausalLM` + `AutoTokenizer` 是 Hugging Face 加载任何因果语言模型的标准入口。
第一次运行会从 Hugging Face Hub 下载模型权重（tiny-gpt2 很小，很快）。
""")

nb.code(
    "if not HAVE_DEPS:\n"
    "    print('⚠️ 跳过：未安装依赖。')\n"
    "else:\n"
    "    tok = AutoTokenizer.from_pretrained(MODEL_NAME)\n"
    "    if tok.pad_token is None:\n"
    "        tok.pad_token = tok.eos_token            # GPT-2 系列没有 pad，借用 eos\n"
    "    base_model = AutoModelForCausalLM.from_pretrained(MODEL_NAME)\n"
    "    n_params = sum(p.numel() for p in base_model.parameters())\n"
    "    print(f'已加载真实模型 {MODEL_NAME}：{n_params:,} 个参数')\n"
    "    print('词表大小:', tok.vocab_size)"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. SFT 数据：教模型一个"指令→回答"的小模式

SFT (监督微调) = 给模型成对的"输入→期望输出"，让它学会续写。
我们造一个极简模式：看到 `Q: <词> A:` 就回答一个固定的词。模型很小、数据很少，
但你会看到**真实的 loss 下降**和**真实的行为改变**。
""")

nb.code(
    "SFT_TEXTS = [\n"
    "    'Q: sky A: blue',\n"
    "    'Q: grass A: green',\n"
    "    'Q: sun A: yellow',\n"
    "    'Q: night A: dark',\n"
    "    'Q: snow A: white',\n"
    "] * 8   # 重复几遍，让小模型有机会记住\n"
    "\n"
    "if HAVE_DEPS:\n"
    "    enc = tok(SFT_TEXTS, return_tensors='pt', padding='max_length',\n"
    "              truncation=True, max_length=12)\n"
    "    print('已编码', len(SFT_TEXTS), '条样本；input_ids 形状:', tuple(enc['input_ids'].shape))"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. 真实的 SFT 训练循环（手写，看得见每一步）

我们不依赖高层 Trainer，而是**手写训练循环**：前向算 loss → 反向传播 → 优化器更新。
这跟原课程 Axolotl 在 8×H100 上做的事**本质一样**，只是规模小。看 loss 是否真实下降。
""")

nb.code(
    "if not HAVE_DEPS:\n"
    "    print('⚠️ 跳过 SFT 训练。')\n"
    "else:\n"
    "    import copy\n"
    "    sft_model = copy.deepcopy(base_model)\n"
    "    sft_model.train()\n"
    "    optimizer = torch.optim.AdamW(sft_model.parameters(), lr=5e-3)\n"
    "    input_ids = enc['input_ids']; attn = enc['attention_mask']\n"
    "    labels = input_ids.clone()\n"
    "    labels[attn == 0] = -100   # padding 不计入 loss（标准做法）\n"
    "    print('开始真实训练（CPU）：')\n"
    "    for epoch in range(30):\n"
    "        optimizer.zero_grad()\n"
    "        out = sft_model(input_ids=input_ids, attention_mask=attn, labels=labels)\n"
    "        loss = out.loss            # transformers 自动算因果语言建模的交叉熵\n"
    "        loss.backward()            # 真实反向传播\n"
    "        optimizer.step()           # 真实梯度更新\n"
    "        if epoch % 5 == 0 or epoch == 29:\n"
    "            bar = '#' * int(loss.item() * 3)\n"
    "            print(f'  epoch {epoch:2d}  loss={loss.item():.4f}  {bar}')\n"
    "    sft_model.eval()\n"
    "    print('SFT 训练完成（loss 应明显下降 = 模型真的学到了）。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. 真实生成：对比 SFT 前后

用 `model.generate` 真实地让模型续写。SFT 后，模型对训练过的模式应当给出更贴近期望的回答。
""")

nb.code(
    "def greedy_answer(model, prompt, max_new=4):\n"
    "    ids = tok(prompt, return_tensors='pt')\n"
    "    with torch.no_grad():\n"
    "        out = model.generate(**ids, max_new_tokens=max_new, do_sample=False,\n"
    "                              pad_token_id=tok.pad_token_id)\n"
    "    return tok.decode(out[0], skip_special_tokens=True)\n"
    "\n"
    "if HAVE_DEPS:\n"
    "    for p in ['Q: sky A:', 'Q: grass A:']:\n"
    "        print(f'  提示 {p!r}')\n"
    "        print(f'    base 模型: {greedy_answer(base_model, p)!r}')\n"
    "        print(f'    SFT  模型: {greedy_answer(sft_model, p)!r}')\n"
    "    print('\\n注意: tiny-gpt2 极小，效果有限；换 distilgpt2 会明显得多（代码不变）。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 5. 真实的 DPO 偏好对齐

DPO 用**成对偏好**（chosen 比 rejected 好）对齐模型。我们在真实模型上实现 **DPO 的真实损失**：
对每个偏好对，计算 chosen/rejected 序列在**策略模型**与**冻结参考模型**下的 log 概率，按 DPO 公式
更新策略，使 chosen 的相对得分上升。这正是 TRL `DPOTrainer` 内部做的事。

$$\mathcal{L}_{DPO}=-\log\sigma\big(\beta[(\log\pi_\theta(y_w)-\log\pi_{ref}(y_w))-(\log\pi_\theta(y_l)-\log\pi_{ref}(y_l))]\big)$$
""")

nb.code(
    "def seq_logprob(model, text):\n"
    "    # 计算一段文本的总 log 概率（对每个位置的下一个 token 取 log softmax 求和）\n"
    "    import torch.nn.functional as F\n"
    "    ids = tok(text, return_tensors='pt')['input_ids']\n"
    "    out = model(ids)\n"
    "    logp = F.log_softmax(out.logits[:, :-1, :], dim=-1)\n"
    "    tgt = ids[:, 1:]\n"
    "    tok_lp = logp.gather(-1, tgt.unsqueeze(-1)).squeeze(-1)\n"
    "    return tok_lp.sum()\n"
    "\n"
    "PREFS = [\n"
    "    ('Q: sky A:', ' blue', ' purple'),    # (prompt, chosen, rejected)\n"
    "    ('Q: grass A:', ' green', ' orange'),\n"
    "]\n"
    "\n"
    "if not HAVE_DEPS:\n"
    "    print('⚠️ 跳过 DPO。')\n"
    "else:\n"
    "    import copy\n"
    "    import torch.nn.functional as F\n"
    "    policy = copy.deepcopy(sft_model); policy.train()\n"
    "    ref = copy.deepcopy(sft_model); ref.eval()\n"
    "    for p in ref.parameters(): p.requires_grad_(False)   # 参考模型冻结\n"
    "    opt = torch.optim.AdamW(policy.parameters(), lr=1e-3)\n"
    "    beta = 0.1\n"
    "    def margin(model):\n"
    "        m = 0.0\n"
    "        for prompt, ch, rej in PREFS:\n"
    "            m += (seq_logprob(model, prompt+ch) - seq_logprob(model, prompt+rej)).item()\n"
    "        return m / len(PREFS)\n"
    "    print('DPO 前 chosen-rejected 平均得分差:', round(margin(policy), 3))\n"
    "    for step in range(20):\n"
    "        opt.zero_grad(); total = 0.0\n"
    "        for prompt, ch, rej in PREFS:\n"
    "            pi_w = seq_logprob(policy, prompt+ch); pi_l = seq_logprob(policy, prompt+rej)\n"
    "            with torch.no_grad():\n"
    "                ref_w = seq_logprob(ref, prompt+ch); ref_l = seq_logprob(ref, prompt+rej)\n"
    "            logits = beta * ((pi_w - ref_w) - (pi_l - ref_l))\n"
    "            total = total - F.logsigmoid(logits)\n"
    "        total.backward(); opt.step()\n"
    "    print('DPO 后 chosen-rejected 平均得分差:', round(margin(policy), 3))\n"
    "    print('→ 得分差增大 = 模型真的更偏向被偏好的回答（DPO 生效）。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 6. 真实的 INT8 量化

部署前把模型权重压成更低精度以减小体积、加快推理。我们用 PyTorch 自带的**动态量化**
（`quantize_dynamic`）把线性层真实量化成 INT8，并测量真实的体积变化。
""")

nb.code(
    "import io\n"
    "def state_size_bytes(model):\n"
    "    buf = io.BytesIO(); torch.save(model.state_dict(), buf); return buf.tell()\n"
    "\n"
    "if not HAVE_DEPS:\n"
    "    print('⚠️ 跳过量化。')\n"
    "else:\n"
    "    before = state_size_bytes(sft_model)\n"
    "    quantized = torch.quantization.quantize_dynamic(\n"
    "        sft_model, {torch.nn.Linear}, dtype=torch.qint8)   # 真实 INT8 量化\n"
    "    after = state_size_bytes(quantized)\n"
    "    print(f'量化前体积: {before:,} 字节')\n"
    "    print(f'量化后体积: {after:,} 字节   压缩 ≈ {before/max(after,1):.2f}x')\n"
    "    print('量化后仍可生成:', greedy_answer(quantized, 'Q: sky A:'))\n"
    "    print('（tiny-gpt2 线性层很少，压缩比有限；真实 8B 模型上 INT8/INT4 收益巨大。）')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 7. 动手扩展

1. **换更大的真实模型**：把 `MODEL_NAME` 改成 `'distilgpt2'`，重跑——效果明显更好（更慢、更占内存）。
2. **用真实 TRL**：`pip install trl`，把第 3 节换成 `trl.SFTTrainer`、第 5 节换成 `trl.DPOTrainer`，
   对比手写版与库版的结果（机制一致，库版更省心、更可扩展）。
3. **LoRA 高效微调**：`pip install peft`，用 `LoraConfig` 只训练少量适配器参数，对比显存/质量。
4. **真实评测**：用 `lm-eval-harness` 在一个小基准上测 base vs SFT vs DPO（对应原课程的评测矩阵）。
5. **真实量化对比**：用 `bitsandbytes`（需 GPU）做 INT4，或导出 GGUF 给 `llama.cpp` 在 CPU 跑。
""")

nb.md(r"""
## 8. 从这个真实流水线到生产

你刚跑的是**真实**的：真实模型、真实前向/反向、真实 DPO 损失、真实量化。要工业化：

| 本教程 | 生产对应 |
|---|---|
| 手写训练循环 | **Axolotl** YAML + `transformers.Trainer`，ZeRO-3 多卡 |
| 手写 DPO 损失 | **TRL** `DPOTrainer`（真实序列级 DPO/GRPO）|
| `quantize_dynamic` | **GPTQ-Marlin / AWQ / GGUF** |
| `model.generate` | **vLLM 0.7 + EAGLE-3** 投机解码服务 |
| tiny-gpt2 / distilgpt2 | Llama 3.3 8B / Qwen3 / Gemma 3，8×H100 |

> 机制你已经亲手真跑过了。规模、并行、工具是工程问题，算法是同一套。
""")

nb.save("08_finetuning_real.ipynb")
