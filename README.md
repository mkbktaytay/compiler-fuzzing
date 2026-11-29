# 编译器测试程序生成对照实验

当前比较六组：Csmith、YARPGen、Fuzz4All、WhiteFox、FeatureFuzz、LegoFuzz。独立的整体 LLM 生成组及其运行入口已移除；其他方法所需的 API 调用仍保留。

默认每组 **1,000 次候选生成尝试、1 次运行，共 6,000 次尝试**。每种方法先完成全部生成，再自动开始 Oracle 和五维测评，1,000 不保证得到同等数量的有效程序。实验使用新 study `six-native-methods-v7-chat-c23-1000`，不会覆盖历史结果。

## 快速运行

在 Linux / WSL2 中执行，要求 Docker Engine 已安装且当前用户可访问 Docker。入口自动检查并准备缺失依赖、固定上游快照和公共插桩编译器。首次 LLVM 覆盖率构建可能需要数小时，完成后六组共用；该完整构建尚未验证。指标定义、适配边界和验证范围见 [EVALUATION.md](EVALUATION.md)。

```bash
cd compiler-fuzzing
export LLM_BASE_URL='https://你的服务地址/v1'
export LLM_API_KEY='你的密钥'

bash scripts/run_csmith.sh
bash scripts/run_yarpgen.sh
bash scripts/run_fuzz4all.sh
bash scripts/run_whitefox.sh
bash scripts/run_featurefuzz.sh
bash scripts/run_legofuzz.sh

# 可选：恢复或重新汇总六组最新的完整运行
bash scripts/run_six_methods.sh evaluate
# 或明确指定实际运行目录
bash scripts/run_evaluation.sh --runs results/runs/<run-id>

# 六组一起生成，然后自动评估
bash scripts/run_six_methods.sh all
# 小规模试运行（API 方法会产生费用）
bash scripts/run_six_methods.sh all --pilot --attempts 5
```

整个运行默认最多 20,000 次 API 请求，包含传输重试，足以覆盖六组各 1,000 次尝试时的默认最坏请求数。WhiteFox 对每个优化目标分析一次并缓存需求，再分轮生成；FeatureFuzz 每个候选包含特征补全和测试生成。所有重试记账，无效代码不会自动修复。各方法的具体机制与适配边界见 [METHODS.md](METHODS.md)。

## 程序与 Oracle

各组保存原生 source bundle：Fuzz4All 使用 C2x，WhiteFox 使用 C++，FeatureFuzz 使用 C++20，其余使用 C；不再追加统一 C11 生成约束。允许多个源码和头文件。YARPGen 保留 `driver.c`、`func.c`、头文件和全部原始输出，不拼接成单文件；Csmith 将官方运行库一起保存。

1. GCC、Clang 按源语言分别使用 `-std=<language> -pedantic-errors -fsyntax-only`，分别保存状态。
2. 两个编译器在 O1 执行 UBSan；`-fno-sanitize-recover=all`。
3. 对各自语法检查通过的输入执行 GCC/Clang × O0/O2/O3 的六配置矩阵。某个编译器拒绝不会删除另一个编译器的结果。
4. 比较成功终止的 stdout；WhiteFox 按原生设计同时观察正常退出码，其余组要求退出码为 0。四组编译器内比较是主要观察，三组跨编译器比较是补充。
5. 差分候选仅在两个 UBSan 筛查均 clean、六配置均成功运行时具备资格。运行超时/崩溃另外记录，不能混成输出不一致。
6. 对有资格的候选额外执行三次完整验证，要求类型、阶段、配置和输出指纹一致。未通过筛查的观察保留为 FILTERED / UB_SUSPECTED，不作为可复现错误计数。

**UBSan-clean 是动态筛查，不是无 UB 证明。O0 不是正确性真值。YARPGen v1 允许部分实现定义行为，稳定差异必须人工审查。CONFIRMED_BUG 从不由脚本自动设置。**

所有配置统一关闭普通警告输出（`-w`）以免数 MB 的诊断淹没日志，仍启用 `-pedantic-errors`。两项旧式函数声明警告对所有组统一关闭；这是固定 YARPGen v1 与 Clang 18 的 C11 兼容选项，完整命令保存。Csmith 默认仅传 seed，恢复原生指针与程序规模策略；旧受限配置的结果保留在旧 study。

编译超时 10 秒，执行超时 5 秒，生成超时 30 秒。输出截断、文件大小、内存限制与基础设施异常单独处理。镜像运行前会验证两个 UBSan 运行库和小程序，避免把环境缺依赖误算为无效输入。

## 隔离

API 在宿主机运行，测试程序绝不直接在宿主机执行。生成器、语法检查、UBSan、编译、执行及 C-Reduce 都在 Docker 内运行：

- 无网络，非 root，capabilities 全丢弃，no-new-privileges。
- 只读根文件系统、只读源程序和工具挂载，无 Docker socket 和密钥挂载。
- 一个 CPU、1 GiB 内存、64 个进程、有限 tmpfs、有限文件输出。
- worker 在命令退出或超时时终止进程组；每个案例结束后销毁容器。
- 无 Docker 时直接失败，不回退到宿主机执行。

每次运行保存不可变镜像 ID、编译器版本、生成器二进制哈希、框架源码哈希、配置和 Prompt 哈希。生成 source bundle 的所有文件都保存哈希；恢复前验证未修改。

## LLM 方法和成本

`generators/api_client.py` 封装兼容 API 传输，`generators/methods.py` 实现方法适配，`generators/code.py` 仅提供共用源码提取。配置中的 `llm` 段是这些方法的共享模型与计费配置，不是独立实验组。Fuzz4All 保留历史反馈，WhiteFox 保留源码分析与生成两阶段，FeatureFuzz 恢复原生特征补全和覆盖率特征队列，LegoFuzz 默认先调用 LLM 转换固定真实代码语料，运行上游原生抽取、I/O 验证和 profiling 构建新库，再在线组合。离线与在线成本分开记录。

传输重试最多一次，每次单独记账。API 错误和无效代码分开统计；未知计费不记为零。中断恢复不会静默重复付费请求。

默认 `DeepSeek-V4.1-Flash` 并通过 `thinking: {type: disabled}` 请求关闭思考；模型默认值和费率位于 `config/experiment.yaml`，可用环境变量覆盖模型。每百万 token：普通输入 ¥2.00、缓存输入 ¥0.04、输出（含缓存输出）¥8.00。token 从 SDK response usage 读取；缺少 usage 时费用未知，缺少缓存细分时按无缓存折扣估算并标记。当前只发送文本。每次请求后打印本次费用和累计已知费用，并记录请求/返回模型、响应 ID、endpoint、usage、费率快照和耗时。

密钥仅从环境或忽略的 `.env` 读取，不写到源码、CSV 或容器；SDK 错误只保存类型和 HTTP 状态，不保存可能回显密钥的异常正文。采样参数由各原方法阶段覆盖共享默认值；服务不支持原生参数时须明确处理，不静默改变方法。

## 结果、恢复与后处理

生成完成写入 `generation-completed.json`；独立评估完成才写入 `completed.json`。评估中断后重跑同一个评估命令会跳过已有结果；生成命令恢复不会评估。六组统一评估会核对镜像和限制一致，并在 `results/comparisons/` 导出合并 CSV。

终端会打印 `RUN: ...`。每个运行目录包含 manifest、各组/重复/案例的原始记录、API JSONL、复现记录和最终分析；`data/generated` 保留 source bundle 和原始 LLM 输出，valid/invalid/failures 中记录可追溯索引。

```bash
# 提供终端打印的实际目录
python3 scripts/analyze_results.py --run results/runs/<run-id>
python3 scripts/run_generation.py --resume results/runs/<run-id>

# 小规模生成，然后独立评估（评估不需要 API 密钥、不触发任何生成）
python3 scripts/run_generation.py --pilot
bash scripts/run_evaluation.sh --runs results/runs/<run-id>

# 只缩减有资格且三次复现的候选
python3 scripts/reduce_failure.py \
  --record results/runs/<run-id>/<generator>/rep-0/<case-id>/record.json \
  --candidate 0 --out data/reduced/<unique-name>
```

C-Reduce 在同样的隔离容器中工作，支持多源文件，保留未参与缩减的头文件和 runtime。interestingness 同时检查原始失败类型、配置对和输出指纹，以及原先的资格条件；缩减结束（包括缩减超时）后再做完整矩阵和三次复验，只有 failure_preserved 才算保留成功。缩减采用有限预算，超时保留当前产物，不宣称最小化完成。

`analysis/` 导出 generation.csv、execution.csv、failures.csv、summary.csv、reductions.csv 及对应 JSON。RQ1 报告语法通过、UBSan-clean、有效程序数量和生成/端到端效率；RQ2 报告原始差异、筛除、复现案例和按配置观察，分别给出每尝试、每生成及有效输入 failure yield；RQ3 报告 LOC、缩减比例、耗时、性质保留及启发式分组。API 摘要单列请求成功率、tokens、已知费用和未知计费请求。去重只是分组，不是独立 bug 数；人工审查耗时和 源码覆盖率由公共插桩编译器采集；无法测量则显式报错或为空，不填造值。

## 验证与证据

```bash
python3 -m pytest -q tests
python3 scripts/check_environment.py
python3 scripts/verify_native_methods.py
python3 scripts/verify_reduction_fixture.py
python3 scripts/verify_reducer.py
```

模拟 API 和故障注入样例始终标注 fixture_only，不可混入论文正式结果。真实生成器的五样本 Pilot 已执行；模拟 API 的五次生成已贯穿同一六配置/UBSan 管线。C-Reduce 有真实调用集成验证和完整适配器故障注入验证。具体最新验证状态见 STATUS.md 和 logs/ 下的验证记录。

DeepSeek-V4.1-Flash 的真实服务尚未在此修改后验证；模拟接口验证只证明请求参数和计账逻辑。未观察到自然产生的稳定误编译时，不伪造真实失败缩减结果。正式 6,000 次和补充预算实验不在代码重写期间自动启动。

六种生成方法的配置、独立命令和适配边界见 [METHODS.md](METHODS.md)。
