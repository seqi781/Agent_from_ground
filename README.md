# AI 工程进阶：十一套可运行教程

面向**"懂 AI 智能体、Python 基础一般"的人**的中文教程。分两类：**机制版**（纯标准库、零依赖、
逐格全绿）讲透原理；**真实版**接真实的模型/库/服务，亲手把同一套东西在真环境里跑一遍。
机制版教程 1–5 对应 *AI Engineering from Scratch* 的 capstone，教程 7 是支撑性的基础设施课；
真实版教程 6、8–11 分别是多智能体 / 微调 / 安全 / MCP / Issue→PR 的真环境版本。

## 十一套教程

| 文件 | 主题 | 你将亲手跑通 |
|---|---|---|
| `01_multi_agent_orchestration.ipynb` | **多智能体编排** | 任务板、并行 worktree、架构师/程序员/审查员/测试员五角色、交接、token 放大 |
| `02_finetuning_pipeline.ipynb` | **端到端微调** | 数据清洗/防污染、手写 SFT 梯度下降、真实 DPO 损失、INT4 量化、投机解码、模型卡 |
| `03_constitutional_safety_harness.ipynb` | **大模型安全** | 五层防御管线、六大攻击家族红队、CVSS 打分、过度拒绝度量、宪法式自我批判 |
| `04_mcp_server_with_registry.ipynb` | **MCP 服务器与治理** | 真实 JSON-RPC 协议、OAuth 作用域、OPA 策略门、审计日志、注册中心、真实 HTTP 端点 + 100 并发负载测试 |
| `05_github_issue_to_pr_agent.ipynb` | **Issue→PR 异步 agent** | 真实 git 仓库、环境推断、agent 循环、真实跑测试验证、预算/安全治理、开 PR、通过率评测 |
| `06_multi_agent_real_project.ipynb` | **多智能体（真实版）** | **真实 Claude API**（Opus 4.8 架构师 / Sonnet 4.6 程序员 / Opus 4.8 审查员）+ 真实 git worktree 并行 + 真实工具循环 + 真实 token/成本核算 |
| `07_worktree_and_sandbox.ipynb` | **worktree 与沙箱机制** | 真实 git worktree 并行隔离；用 `setrlimit`+`subprocess` 手写沙箱，真实拦下死循环/内存炸弹/超大文件；诚实讲清 rlimit 的边界与容器沙箱 |
| `08_finetuning_real.ipynb` | **微调（真实版）** | 真实 `transformers` 在 CPU 上加载极小真实模型，跑**真实 SFT 训练循环**（真前向/反向）、**真实 DPO 损失**、**真实 INT8 量化** |
| `09_safety_real.ipynb` | **大模型安全（真实版）** | 用真实 Claude 当**内容安全分类器**、度量**过度拒绝**、跑**真实宪法自我批判**循环（纯防御向，不诱导有害内容）|
| `10_mcp_real.ipynb` | **MCP（真实版）** | 用真实 **FastMCP** 起真 MCP 服务器、走真实 MCP 协议，再让**真实 Claude** 通过工具循环调用其工具 |
| `11_issue_to_pr_real.ipynb` | **Issue→PR（真实版）** | 真实 **Claude agent** 在真实 git 仓库上读 issue、改代码、跑测试、开分支提交，并用 `gh` 开真 PR |

> 教程有意串成一条线：教程 2 末尾用关键词分类器做"安全评估"，教程 3 展开成完整安全工程；
> 教程 1（mock）与教程 6（真实 API）是同一套多智能体骨架的两个版本；教程 7 是教程 6 用到的"并行隔离 + 安全执行"底座；教程 4 是所有 agent 调用工具的底层协议。

### 两类教程

- **机制版（教程 1–5、7）**：纯标准库、**零依赖、不花钱、不联网**，重在讲透**机制**，逐格可跑、全绿。
- **真实版（教程 6、8、9、10、11）**：接**真实的模型 / 库 / 服务**。每套都有**依赖/Key 守卫**——
  没装库或没配 key 时礼貌跳过并提示，所以**没有这些也能打开阅读**；配齐后从头重跑即真实执行。

| 真实版 | 需要的外部条件 |
|---|---|
| 06 多智能体 / 09 安全 | `pip install anthropic` + `ANTHROPIC_API_KEY`（**花钱**）|
| 08 微调 | `pip install torch transformers`（约数百 MB~GB；**无需 GPU/不花钱**）|
| 10 MCP | `pip install fastmcp anthropic` + `ANTHROPIC_API_KEY`（Claude 部分花钱）|
| 11 Issue→PR | `pip install anthropic` + `ANTHROPIC_API_KEY`；开真 PR 还需 `gh` 登录 + 你的远程仓库 |

> ⚠️ 真实版里凡是调用 Claude API 的都会**真实消耗额度**。各 notebook 内置成本统计；样本量都很小，单次运行通常几分钱到几毛钱。

## 怎么运行

这台机器还没装 Jupyter。三选一：

```bash
# 方式 A：装 Jupyter Lab（推荐）
pip install jupyterlab
jupyter lab           # 浏览器里打开，逐格按 Shift+Enter 运行

# 方式 B：用 VS Code
# 安装 "Jupyter" 扩展，直接打开 .ipynb，右上角选 Python 解释器即可运行

# 方式 C：只想确认能跑、不想开界面
python3 run_all.py    # 把每个 notebook 的代码单元格按顺序执行一遍，全绿即 OK
```

> 提示：`run_all.py` 会运行**机制版**（1–5、7）以及**真实版的非付费部分**（6、8–11 在缺依赖/缺 key 时
> 礼貌跳过），所以**没有 key 也能一键确认整套 notebook 不报错**。真正的真实执行需要你按上表配齐依赖/key。

## 学习建议

1. **先学机制版**（01→02→03→04→05，再 07），把原理跑透；**再看对应的真实版**（06/08/09/10/11）
   看同一套东西在真环境里怎么落地。
2. 每格代码**先读上面的中文讲解，再运行看输出**，最后改参数做"动手练习"（每个 notebook 末尾都有）。
3. 代码里的 Python 语法（`dataclass`、`Enum`、线程池、梯度下降、async）都配了注释，看不懂可先跑起来再回头琢磨。
4. 每个 notebook 最后都有一张"**从玩具/真实到生产**"对照表。

## 文件说明

- `NN_*.ipynb` —— 十一套教程（**主交付物**）；`06/08/09/10/11` 为真实版
- `nb_builder.py` —— 生成 notebook 的小工具（已测试）
- `build_NN_*.py` —— 各 notebook 的构建脚本（想改内容就改这里再重跑）
- `run_all.py` —— 一键验证所有 notebook 代码可运行（缺依赖/key 时安全跳过真实调用）
- `source/` —— 原课程的 markdown 原文（供对照）
- `model_card.md` / `safety_report.json` —— 运行教程 2 / 3 后自动生成的产物示例
