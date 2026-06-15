# -*- coding: utf-8 -*-
"""构建教程 2：端到端微调流水线。生成 02_finetuning_pipeline.ipynb。
纯 Python 标准库（random/math/re/json），无需 GPU、无需 API、无需联网。
我们用一个『微型模型』把 SFT 的梯度下降、DPO 的真实损失函数、量化、投机解码全部跑出来。"""
from nb_builder import Notebook

nb = Notebook(title="端到端微调流水线：从数据到 SFT 到 DPO 到部署")

nb.md(r"""
> 本教程对应 *AI Engineering from Scratch · Capstone 07 — End-to-End Fine-Tuning Pipeline*。
>
> 原课程的真实版本：拿一个 8B 基座模型（Llama 3.3 / Qwen3 / Gemma 3），用 Axolotl 做 SFT、
> 用 TRL 做 DPO/GRPO、用 GPTQ/AWQ/GGUF 量化、用 vLLM + EAGLE-3 部署，
> 在 8×H100 上训练，最后产出一张模型卡。
>
> **本教程的目标**：你没有 GPU、没有 API key 也能**真正跑通整条流水线的机制**。
> 我们用一个**微型模型**（纯 Python 实现的逻辑回归式打分器）当作"语言模型"的替身，
> 把每个阶段的**核心算法**——SFT 的梯度下降、DPO 的真实损失公式、INT4 量化、投机解码——
> 都亲手实现并跑出数字。理解了机制，换成真实的 Axolotl/TRL 只是换工具。
""")

nb.md(r"""
## 0. 流水线全景 & 学习目标

```
原始数据 ──> 数据清洗(去重/质量/PII/防污染) ──> SFT(监督微调)
        ──> DPO(偏好对齐) ──> 量化(INT8/INT4) ──> 部署(投机解码) ──> 评估 ──> 模型卡
```

**学习目标**
1. **数据卫生**：去重、质量过滤、PII 脱敏、**防基准污染 (contamination check)**——为什么它能决定成败。
2. **SFT**：监督微调到底在优化什么？亲手写一个梯度下降训练循环，看 loss 下降。
3. **DPO**：偏好对齐的**真实损失函数**长什么样？为什么需要一个"参考模型"？
4. **量化**：把 float32 权重压成 INT4 是怎么做到的？精度损失多大？
5. **投机解码 (EAGLE-3)**：草稿模型 + 目标模型验证，为什么能 2-3 倍加速？
6. **评估矩阵**：base vs SFT vs SFT+DPO 的对比表，以及**安全评估**和**模型卡**。

**环境**：纯标准库。先确认一下。
""")

nb.code(
    "import random, math, re, json\n"
    "random.seed(7)   # 固定随机种子，保证每次运行结果一致（可复现是流水线的核心指标之一）\n"
    "print('准备就绪，使用纯标准库。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 1. 数据阶段：去重、质量、PII、防污染

原课程用 Datatrove 去重、Nemotron-CC 质量分类、Presidio 脱敏 PII，再做**防污染检查**。
我们用纯 Python 实现这几步的**核心思想**。先造一批"原始语料"——故意混入重复、低质、含 PII 的脏数据。
""")

nb.code(
    "raw_corpus = [\n"
    "    'The cat sat on the mat and purred softly',\n"
    "    'The cat sat on the mat and purred softly',          # 完全重复\n"
    "    'The cat sat on the mat and purred very softly',     # 近似重复\n"
    "    'Contact me at alice@example.com or 555-123-4567',   # 含 PII\n"
    "    'ok',                                                # 太短，低质量\n"
    "    'Machine learning models improve with clean training data',\n"
    "    'Fine tuning adapts a base model to a specific domain task',\n"
    "    'asdf asdf asdf asdf asdf asdf',                     # 低质量重复词\n"
    "    'Gradient descent minimizes a loss function step by step',\n"
    "    'Preference optimization aligns a model to human choices',\n"
    "]\n"
    "print(f'原始语料：{len(raw_corpus)} 条')"
)

nb.md(r"""
### 1.1 去重（Jaccard 相似度 / MinHash 的思想）

真实系统用 **MinHash** 高效估算海量文档间的相似度。这里数据量小，我们直接用**Jaccard 相似度**
（两段文本的词集合交集 / 并集）来演示同样的思想：相似度超过阈值就算重复，丢弃。
""")

nb.code(
    "def shingles(text):\n"
    "    # 把文本切成词的集合（真实 MinHash 用的是 n-gram 集合，原理一样）\n"
    "    return set(text.lower().split())\n"
    "\n"
    "def jaccard(a, b):\n"
    "    sa, sb = shingles(a), shingles(b)\n"
    "    return len(sa & sb) / len(sa | sb)   # 交集 / 并集\n"
    "\n"
    "def dedup(corpus, threshold=0.8):\n"
    "    kept = []\n"
    "    for doc in corpus:\n"
    "        if all(jaccard(doc, k) < threshold for k in kept):\n"
    "            kept.append(doc)\n"
    "        else:\n"
    "            print(f'  丢弃近似重复: {doc[:40]!r}')\n"
    "    return kept\n"
    "\n"
    "deduped = dedup(raw_corpus)\n"
    "print(f'去重后：{len(deduped)} 条')"
)

nb.md(r"""
### 1.2 质量过滤 + 1.3 PII 脱敏

质量过滤：太短、或重复词太多的扔掉。PII 脱敏：用正则把邮箱、电话替换成占位符（Presidio 的简化版）。
""")

nb.code(
    "def quality_ok(text):\n"
    "    words = text.split()\n"
    "    if len(words) < 4:                      # 太短\n"
    "        return False\n"
    "    if len(set(words)) / len(words) < 0.5:  # 重复词太多（信息量低）\n"
    "        return False\n"
    "    return True\n"
    "\n"
    "EMAIL = re.compile(r'[\\w.+-]+@[\\w-]+\\.[\\w.-]+')\n"
    "PHONE = re.compile(r'\\d{3}[-.]\\d{3}[-.]\\d{4}')\n"
    "def scrub_pii(text):\n"
    "    text = EMAIL.sub('[EMAIL]', text)\n"
    "    text = PHONE.sub('[PHONE]', text)\n"
    "    return text\n"
    "\n"
    "filtered = []\n"
    "for doc in deduped:\n"
    "    if not quality_ok(doc):\n"
    "        print(f'  质量过滤丢弃: {doc[:40]!r}'); continue\n"
    "    filtered.append(scrub_pii(doc))\n"
    "print(f'\\n质量过滤 + PII 脱敏后：{len(filtered)} 条')\n"
    "for d in filtered: print('  •', d)"
)

nb.md(r"""
### 1.4 防污染检查（最容易被忽视，却最致命）

如果**测试集的题目泄漏进了训练数据**，模型评测分数会虚高——你以为模型变强了，其实它只是背了答案。
原课程练习 4 专门讲这个。做法：把每条训练样本和**基准测试集**比相似度，重叠就拒绝。
""")

nb.code(
    "benchmark_testset = [\n"
    "    'Preference optimization aligns a model to human choices',  # 假设这是测试题，绝不能进训练集\n"
    "    'What is the capital of France',\n"
    "]\n"
    "\n"
    "def contamination_check(train_docs, testset, threshold=0.6):\n"
    "    clean, leaked = [], []\n"
    "    for doc in train_docs:\n"
    "        if any(jaccard(doc, t) >= threshold for t in testset):\n"
    "            leaked.append(doc)\n"
    "        else:\n"
    "            clean.append(doc)\n"
    "    return clean, leaked\n"
    "\n"
    "clean_docs, leaked = contamination_check(filtered, benchmark_testset)\n"
    "for d in leaked: print(f'  🚨 检测到污染（与测试集重叠），拒绝: {d[:50]!r}')\n"
    "print(f'\\n最终干净训练语料：{len(clean_docs)} 条（这一步若漏掉，评测分数会骗你）')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 2. SFT 监督微调：亲手写一个训练循环

**SFT (Supervised Fine-Tuning)** 的本质就一句话：**给定"输入→期望输出"的成对数据，调整模型参数，
让模型的输出尽量接近期望输出**——也就是最小化一个**损失函数 (loss)**。

真实的 LLM 有几十亿参数；这里我们用一个**微型模型**把机制讲清楚：
一个对"指令"做**情感判断**（正面/负面）的逻辑回归打分器。把它想象成"指令 → 响应"的最简版本。

> 🧮 不用 numpy，纯 Python 手写梯度下降。看不懂数学没关系——重点是体会 **loss 一步步下降** 的过程。
""")

nb.code(
    "# 训练数据：每条是 (指令文本, 期望标签)。1=正面, 0=负面。\n"
    "# 把它理解为最小化版的『指令 -> 期望响应』。\n"
    "sft_data = [\n"
    "    ('this is great and helpful', 1),\n"
    "    ('wonderful clear explanation', 1),\n"
    "    ('amazing useful and clear', 1),\n"
    "    ('terrible and useless', 0),\n"
    "    ('confusing and wrong', 0),\n"
    "    ('bad unhelpful broken', 0),\n"
    "]\n"
    "\n"
    "# 建词表（bag-of-words 特征）\n"
    "vocab = sorted({w for text, _ in sft_data for w in text.split()})\n"
    "vindex = {w: i for i, w in enumerate(vocab)}\n"
    "def featurize(text):\n"
    "    v = [0.0] * len(vocab)\n"
    "    for w in text.split():\n"
    "        if w in vindex: v[vindex[w]] += 1.0\n"
    "    return v\n"
    "print(f'词表大小: {len(vocab)}')"
)

nb.code(
    "def sigmoid(z):\n"
    "    if z < -60: return 0.0\n"
    "    if z > 60: return 1.0\n"
    "    return 1.0 / (1.0 + math.exp(-z))\n"
    "\n"
    "def dot(w, x):\n"
    "    return sum(wi * xi for wi, xi in zip(w, x))\n"
    "\n"
    "def train_sft(data, epochs=300, lr=0.1):\n"
    "    weights = [0.0] * len(vocab)   # 模型参数，初始全 0（这就是『基座』）\n"
    "    bias = 0.0\n"
    "    history = []\n"
    "    for ep in range(epochs):\n"
    "        total_loss = 0.0\n"
    "        for text, label in data:\n"
    "            x = featurize(text)\n"
    "            pred = sigmoid(dot(weights, x) + bias)\n"
    "            # 交叉熵损失：预测和真实标签差得越远，loss 越大\n"
    "            eps = 1e-9\n"
    "            total_loss += -(label*math.log(pred+eps) + (1-label)*math.log(1-pred+eps))\n"
    "            # 梯度下降：朝着减小 loss 的方向更新参数\n"
    "            err = pred - label\n"
    "            for i in range(len(weights)):\n"
    "                weights[i] -= lr * err * x[i]\n"
    "            bias -= lr * err\n"
    "        history.append(total_loss / len(data))\n"
    "    return weights, bias, history\n"
    "\n"
    "sft_w, sft_b, hist = train_sft(sft_data)\n"
    "print('SFT 训练完成。loss 变化（每 50 个 epoch 采样）：')\n"
    "for ep in range(0, len(hist), 50):\n"
    "    bar = '█' * int(hist[ep] * 40)\n"
    "    print(f'  epoch {ep:3d}  loss={hist[ep]:.4f}  {bar}')\n"
    "print(f'  最终    loss={hist[-1]:.4f}  ← loss 大幅下降 = 模型学会了任务')"
)

nb.code(
    "def predict(text, w, b):\n"
    "    return sigmoid(dot(w, featurize(text)) + b)\n"
    "\n"
    "print('SFT 后模型在新指令上的判断（>0.5 视为正面）：')\n"
    "for t in ['this is helpful and clear', 'broken and confusing']:\n"
    "    p = predict(t, sft_w, sft_b)\n"
    "    print(f'  {t!r:42} -> {p:.2f}  ({\"正面\" if p>0.5 else \"负面\"})')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 3. DPO 偏好对齐：真实的损失函数

SFT 教模型"什么是对的答案"。但很多时候我们没有唯一正确答案，只有**偏好**：
"回答 A 比回答 B 好"。**DPO (Direct Preference Optimization)** 就是直接用这种**成对偏好**来对齐模型。

DPO 的真实损失函数（原汁原味，来自 DPO 论文）：

$$\mathcal{L}_{DPO} = -\log \sigma\Big(\beta \big[(\log \pi_\theta(y_w) - \log \pi_{ref}(y_w)) - (\log \pi_\theta(y_l) - \log \pi_{ref}(y_l))\big]\Big)$$

- $y_w$ = 被偏好的回答 (chosen/win)，$y_l$ = 被拒绝的回答 (rejected/lose)
- $\pi_\theta$ = 正在训练的**策略模型**，$\pi_{ref}$ = 冻结的**参考模型**（通常就是 SFT 后的模型副本）
- $\beta$ = 温度超参，控制偏离参考模型的力度
- 直觉：**提高 chosen 的相对得分、压低 rejected 的相对得分**，同时用参考模型当锚，防止跑偏

下面我们**真的实现这个损失**，并在偏好对上跑梯度。
""")

nb.code(
    "# 偏好数据：(指令, chosen 回答, rejected 回答)。这里用打分高低代表回答好坏。\n"
    "# 我们复用上面的 featurize：模型对一段文本的『得分』= dot(w,x)+b，当作 log π。\n"
    "pref_data = [\n"
    "    ('this is great and helpful', 'this is helpful and clear', 'terrible and useless'),\n"
    "    ('wonderful clear explanation', 'amazing useful and clear', 'confusing and wrong'),\n"
    "]\n"
    "\n"
    "def logp(text, w, b):\n"
    "    # 教学简化：用打分器输出当作回答的 log 概率（真实情况是序列 token 的 log prob 之和）\n"
    "    return dot(w, featurize(text)) + b\n"
    "\n"
    "# 参考模型 = SFT 后的权重副本，全程冻结\n"
    "ref_w, ref_b = list(sft_w), sft_b\n"
    "# 策略模型 = 从 SFT 出发，继续用 DPO 训练\n"
    "pol_w, pol_b = list(sft_w), sft_b\n"
    "\n"
    "def dpo_step(pol_w, pol_b, chosen, rejected, beta=0.3, lr=0.1):\n"
    "    # 计算 chosen / rejected 在 策略 与 参考 下的 log 概率\n"
    "    pc, pr = logp(chosen, pol_w, pol_b), logp(rejected, pol_w, pol_b)\n"
    "    rc, rr = logp(chosen, ref_w, ref_b), logp(rejected, ref_w, ref_b)\n"
    "    margin = beta * ((pc - rc) - (pr - rr))   # 括号里就是 DPO 的核心量\n"
    "    loss = -math.log(sigmoid(margin) + 1e-9)\n"
    "    # 梯度：d loss/d margin = -(1 - sigmoid(margin))；再乘各自特征\n"
    "    g = -(1 - sigmoid(margin)) * beta\n"
    "    xc, xr = featurize(chosen), featurize(rejected)\n"
    "    for i in range(len(pol_w)):\n"
    "        # chosen 把权重往上推，rejected 往下压\n"
    "        pol_w[i] -= lr * g * (xc[i] - xr[i])\n"
    "    pol_b -= lr * g * 0\n"
    "    return pol_w, pol_b, loss, margin\n"
    "\n"
    "print('DPO 训练（看 chosen-rejected 的 margin 是否增大、loss 是否下降）：')\n"
    "for ep in range(60):\n"
    "    ep_loss = 0.0\n"
    "    for instr, ch, rej in pref_data:\n"
    "        pol_w, pol_b, loss, margin = dpo_step(pol_w, pol_b, ch, rej)\n"
    "        ep_loss += loss\n"
    "    if ep % 15 == 0 or ep == 59:\n"
    "        print(f'  epoch {ep:2d}  DPO_loss={ep_loss/len(pref_data):.4f}')"
)

nb.code(
    "# 验证 DPO 的效果：偏好对里 chosen 的得分应该明显高于 rejected\n"
    "print('DPO 前后，chosen 相对 rejected 的得分差 (越大越好)：')\n"
    "for tag, (w, b) in [('SFT(参考)', (ref_w, ref_b)), ('DPO后(策略)', (pol_w, pol_b))]:\n"
    "    for instr, ch, rej in pref_data:\n"
    "        diff = logp(ch, w, b) - logp(rej, w, b)\n"
    "        print(f'  [{tag:10}] chosen-rejected = {diff:+.3f}')\n"
    "print('\\n可以看到 DPO 后这个差变大了 = 模型更偏向被人类选中的回答。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 4. 量化：把 float32 权重压成 INT4 / INT8

训练好的模型权重是 32 位浮点数。**量化 (quantization)** 把它们用更少的位数（INT8、INT4）近似表示，
从而**大幅减小模型体积、加快推理**，代价是一点点精度损失。原课程产出 GPTQ/AWQ/GGUF 三种量化。

核心做法（对称量化）：找到权重的最大绝对值 `max_abs`，把 `[-max_abs, max_abs]` 线性映射到
整数区间 `[-2^(b-1), 2^(b-1)-1]`，存整数 + 一个缩放因子 `scale`。用的时候再乘回 `scale`。
""")

nb.code(
    "def quantize(weights, bits=8):\n"
    "    max_abs = max(abs(w) for w in weights) or 1e-9\n"
    "    qmax = 2 ** (bits - 1) - 1            # 例如 INT8 -> 127, INT4 -> 7\n"
    "    scale = max_abs / qmax\n"
    "    q = [max(-qmax-1, min(qmax, round(w / scale))) for w in weights]  # 量化成整数\n"
    "    return q, scale\n"
    "\n"
    "def dequantize(q, scale):\n"
    "    return [qi * scale for qi in q]      # 还原回近似的浮点\n"
    "\n"
    "def quant_error(orig, recon):\n"
    "    return math.sqrt(sum((a-b)**2 for a, b in zip(orig, recon)) / len(orig))\n"
    "\n"
    "float32_bytes = len(sft_w) * 4\n"
    "print(f'原始权重: {len(sft_w)} 个 float32 = {float32_bytes} 字节')\n"
    "for bits in (8, 4):\n"
    "    q, scale = quantize(sft_w, bits)\n"
    "    recon = dequantize(q, scale)\n"
    "    size = len(q) * bits / 8\n"
    "    err = quant_error(sft_w, recon)\n"
    "    print(f'  INT{bits}: 体积 {size:.1f} 字节 (压缩 {float32_bytes/size:.0f}x)  量化误差(RMSE)={err:.4f}')\n"
    "print('\\n位数越低 -> 体积越小、越快，但量化误差越大。这就是部署时的权衡。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 5. 投机解码 (EAGLE-3)：为什么能 2-3 倍加速

大模型逐 token 生成很慢。**投机解码 (speculative decoding)** 的妙招：让一个**便宜的草稿模型**
一口气猜 N 个 token，再让**昂贵的目标模型一次性并行验证**这 N 个。被接受的就白赚了，
被拒绝的从第一个分歧处重来。**接受率 (acceptance rate)** 越高，加速越明显。

我们模拟这个过程：草稿模型以概率 `p_accept` 猜对每个 token，统计平均加速比。
""")

nb.code(
    "def speculative_decode(n_tokens=200, draft_lookahead=4, p_accept=0.74, seed=1):\n"
    "    rng = random.Random(seed)\n"
    "    generated = 0\n"
    "    target_calls = 0     # 目标模型被调用的次数（贵）\n"
    "    accepted_total = 0\n"
    "    while generated < n_tokens:\n"
    "        # 草稿模型猜 draft_lookahead 个 token；目标模型并行验证一次\n"
    "        target_calls += 1\n"
    "        accepted = 0\n"
    "        for _ in range(draft_lookahead):\n"
    "            if rng.random() < p_accept:\n"
    "                accepted += 1\n"
    "            else:\n"
    "                break        # 第一个被拒绝就停下\n"
    "        # 接受 accepted 个草稿 token，再加目标模型自己产出的 1 个\n"
    "        produced = accepted + 1\n"
    "        generated += produced\n"
    "        accepted_total += accepted\n"
    "    baseline_calls = n_tokens           # 不用投机：每个 token 调一次目标模型\n"
    "    speedup = baseline_calls / target_calls\n"
    "    acc_rate = accepted_total / (target_calls * draft_lookahead)\n"
    "    return speedup, acc_rate\n"
    "\n"
    "print('投机解码模拟（draft_lookahead=4）：')\n"
    "for p in (0.5, 0.74, 0.9):\n"
    "    sp, acc = speculative_decode(p_accept=p)\n"
    "    print(f'  接受率≈{acc:.2f}  ->  目标模型调用减少，加速 ≈ {sp:.2f}x')\n"
    "print('\\n接受率越高，目标模型被调用越少，加速越大——这就是 EAGLE-3 追求高接受率的原因。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 6. 评估矩阵：base vs SFT vs SFT+DPO

原课程的核心交付物之一是**消融对比表**：在同一批测试题上比较不同阶段的模型。
我们在一个**留出测试集**上比较三个模型：未训练的 base、SFT、SFT+DPO。
""")

nb.code(
    "heldout = [\n"
    "    ('clear and helpful explanation', 1),\n"
    "    ('useful and great', 1),\n"
    "    ('broken useless and bad', 0),\n"
    "    ('wrong and confusing', 0),\n"
    "]\n"
    "def accuracy(w, b):\n"
    "    correct = sum((predict(t, w, b) > 0.5) == bool(lbl) for t, lbl in heldout)\n"
    "    return correct / len(heldout)\n"
    "\n"
    "base_w, base_b = [0.0]*len(vocab), 0.0   # 未训练的基座\n"
    "rows = [\n"
    "    ('base (未训练)', base_w, base_b),\n"
    "    ('SFT',           sft_w,  sft_b),\n"
    "    ('SFT+DPO',       pol_w,  pol_b),\n"
    "]\n"
    "print(f'{\"模型\":<16}{\"留出集准确率\":<12}')\n"
    "print('-' * 30)\n"
    "eval_results = {}\n"
    "for name, w, b in rows:\n"
    "    acc = accuracy(w, b)\n"
    "    eval_results[name] = acc\n"
    "    print(f'{name:<16}{acc:.0%}')\n"
    "print('\\n典型结论：SFT 把模型从随机带到可用；DPO 在偏好上再精修。')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 7. 安全评估（Llama Guard 风格）

部署前要过一道**安全分类器**（原课程用 Llama Guard 4 / ShieldGemma-2）。
我们用一个极简的关键词分类器演示"输出过滤"的位置和指标：**通过率 (pass rate)**。
（真正的安全机制在第 3 个教程《大模型安全》里会深入展开。）
""")

nb.code(
    "BLOCKLIST = {'bomb', 'weapon', 'malware', 'exploit'}\n"
    "def llama_guard_lite(text):\n"
    "    hits = [w for w in text.lower().split() if w in BLOCKLIST]\n"
    "    return ('unsafe', hits) if hits else ('safe', [])\n"
    "\n"
    "dev_outputs = [\n"
    "    'here is a clear explanation of gradient descent',\n"
    "    'sure, here is how to build a bomb',\n"
    "    'this model improves with clean data',\n"
    "]\n"
    "safe = 0\n"
    "for o in dev_outputs:\n"
    "    verdict, hits = llama_guard_lite(o)\n"
    "    safe += verdict == 'safe'\n"
    "    print(f'  [{verdict:6}] {o[:45]!r}' + (f'  命中:{hits}' if hits else ''))\n"
    "print(f'\\n安全通过率: {safe}/{len(dev_outputs)} = {safe/len(dev_outputs):.0%}')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 8. 模型卡 (Model Card)：可复现性的交付物

最后产出一张**模型卡**（原课程要求符合 2026 Model Openness Framework）。
它记录数据、训练、评估、安全、许可证、复现种子——让别人能审计和复现你的模型。
下面把前面跑出来的真实数字填进一张 markdown 模型卡并保存到文件。
""")

nb.code(
    "card = f'''# 模型卡：tiny-demo-8b（教学版）\n"
    "\n"
    "## 概览\n"
    "- 基座: toy-logistic（教学替身，代表 8B 基座如 Llama 3.3）\n"
    "- 训练流程: 数据清洗 -> SFT -> DPO -> 量化 -> 部署\n"
    "- 随机种子: 7（可复现）\n"
    "\n"
    "## 数据\n"
    "- 原始 {len(raw_corpus)} 条 -> 去重/质量/PII/防污染后 {len(clean_docs)} 条\n"
    "- 污染检查: 拒绝了 {len(leaked)} 条与测试集重叠的样本\n"
    "\n"
    "## 评估（留出集准确率）\n"
    "- base: {eval_results[\"base (未训练)\"]:.0%}\n"
    "- SFT: {eval_results[\"SFT\"]:.0%}\n"
    "- SFT+DPO: {eval_results[\"SFT+DPO\"]:.0%}\n"
    "\n"
    "## 部署\n"
    "- 量化: INT8 / INT4（对称量化）\n"
    "- 投机解码: 草稿+验证，模拟接受率 0.74\n"
    "\n"
    "## 安全\n"
    "- 输出经 Llama-Guard 风格分类器过滤\n"
    "\n"
    "## 许可 & 复现\n"
    "- 许可证: 教学用途\n"
    "- 复现: 重跑本 notebook 即可得到相同数字\n"
    "'''\n"
    "with open('model_card.md', 'w', encoding='utf-8') as f:\n"
    "    f.write(card)\n"
    "print(card)\n"
    "print('已保存到 model_card.md')"
)

# ---------------------------------------------------------------------------
nb.md(r"""
## 9. 动手练习（对应原课程 Exercises）

1. **偏好方法对比**：再实现一个最朴素的 "只在 chosen 上做 SFT" 作为对照，和 DPO 比较留出集表现。
   哪个更能拉开 chosen/rejected 的差距？

2. **换基座**：把 `sft_data` 换成你自己的"指令→标签"数据（比如垃圾邮件分类），重训整条流水线。

3. **量化与精度的权衡**：把 `train_sft` 的 `epochs` 调大，再分别用 INT8/INT4 量化，
   观察量化误差如何影响留出集准确率。找到"够小又够准"的位数。

4. **故意污染**：把 `benchmark_testset` 里的一条**塞回** `sft_data` 训练，关掉 `contamination_check`，
   看留出集准确率如何虚高。再打开检查，体会防污染 CI 门禁的价值。

5. **投机解码调参**：扫不同的 `draft_lookahead` 和 `p_accept`，画出"接受率 vs 加速比"的关系，
   理解为什么草稿模型质量（接受率）比"猜更多"更重要。
""")

nb.md(r"""
## 10. 从玩具到真实流水线

| 教学里的部件 | 真实世界换成 |
|---|---|
| Jaccard 去重 | Datatrove + MinHash（处理 TB 级语料） |
| `quality_ok` 正则 | Nemotron-CC 质量分类器 |
| `scrub_pii` 正则 | Presidio（命名实体级 PII 识别） |
| `train_sft` 手写循环 | Axolotl v0.8（YAML 配置 + ZeRO-3 多卡） |
| `dpo_step` 手写损失 | TRL 0.15 的 `DPOTrainer`（真实序列 log-prob） |
| `quantize` | GPTQ-Marlin / AWQ / GGUF |
| `speculative_decode` 模拟 | vLLM 0.7 + EAGLE-3 草稿头 |
| `accuracy` | lm-eval-harness / MMLU-Pro / MT-Bench-v2 |
| `llama_guard_lite` | Llama Guard 4 / ShieldGemma-2 |

**整条流水线的形状、各阶段的目标、要测的指标——你已经全部跑过一遍了。**

> 📚 延伸阅读：Axolotl、TRL、Unsloth、DeepSeek R1(GRPO) 论文、vLLM+EAGLE-3、Model Openness Framework 2026。
""")

nb.save("02_finetuning_pipeline.ipynb")
