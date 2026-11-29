# 五维测评与自动运行

六种方法统一使用 `config/six-methods.yaml`：每组默认 1000 次生成尝试、1 次重复。普通命令会先完成该方法全部生成，再自动进行 GCC/Clang Oracle、结构与 Pass 测量、真实源码覆盖率采集及统计导出。不会生成 1000 次后要求用户手动寻找 RUN 目录才能测评。

```bash
cd /mnt/c/ccode/fuzzing/compiler-fuzzing
bash scripts/run_csmith.sh
bash scripts/run_yarpgen.sh
bash scripts/run_fuzz4all.sh
bash scripts/run_whitefox.sh
bash scripts/run_featurefuzz.sh
bash scripts/run_legofuzz.sh
```

API 方法继续读取 `LLM_BASE_URL`、`LLM_API_KEY`，默认 DeepSeek-V4.1-Flash、关闭思考，保存实际 token、定价快照、未知计费状态并实时打印已知费用。独立 `llm` 方法没有重新加入。

## 首次准备和公平性

运行入口会自动准备 Python 依赖、固定上游源码、Oracle 镜像、测量执行器及真实插桩 Clang。Oracle 固定为共同的 Clang 18.1.3 / GCC、各方法原生源语言、x86-64、O0/O2/O3，继续使用相同编译与执行限制。方法自己的生成反馈不会偷偷修改共同 Oracle。

源码覆盖率使用同一份 LLVM `llvmorg-18.1.3` 源码构建的独立 Clang；构建启用 `-fprofile-instr-generate -fcoverage-mapping`、X86 和断言，覆盖率的编译配置与普通 Oracle 区分记录。构建使用 2 个任务、5 GiB 内存，保存标签对应的实际 commit、完整构建参数、构建镜像 ID、二进制和资源文件哈希。它是补充测量构建，不替换原 Oracle。构建缓存默认位于 Linux `/tmp/compiler-fuzz-llvm18-coverage`，避免占用 C 盘的大量空间；六种方法共用一次构建，并通过文件锁避免重复并发构建。

**首次构建可能需要数小时，不包含在生成吞吐或 API 费用中。当前完整插桩 Clang 尚未构建验证；覆盖率采集链路已通过真实插桩小样例验证。** 入口只有在构建完成、编译器输出 profile、`llvm-profdata` 合并及 `llvm-cov` 确认 LLVM 优化源码确有覆盖后，才允许启动正式生成。准备失败直接报错，不以 Pass 调用数替代源码覆盖率。

## 输出与分母

每次运行使用新 RUN 目录；新 study 为 `six-native-methods-v7-chat-c23-1000`。原始评估保存在 `record.json`，结构与 Pass 数据在 `metrics/<方法>/rep-0/`，覆盖率保留 aggregate.profdata、压缩 LCOV、llvm-cov summary、LLVM 源文件级覆盖 ID、各目标优化器统计。`analysis/` 额外输出下列 CSV 和 JSON：

| 维度 | 文件 | 主要指标 |
|---|---|---|
| Generation Quality | quality | Generated、双编译器语法通过率、UBSan-clean rate、矩阵编译成功率、可执行率 |
| Program Diversity | diversity、case_structure、memory_access | 源码去重、规范化 AST 去重与比例、LOC、AST nodes、函数数、循环数、运算符、控制流、内存访问模式 |
| Compiler Exploration | exploration、pass_activity | 被调用的 Pass、调用次数、每程序激活频率、改变 IR 的 Pass、Pass 组合、LLVM 行/区域/分支/函数覆盖率和 LoopVectorize 覆盖率 |
| Bug Finding | bug_finding、failures | 崩溃、断言、超时、差分观察、三次复现候选、启发式组、已审查根因、确认情况 |
| Efficiency | efficiency | 生成/Oracle/测量/总时间、有效程序每分钟、矩阵编译时间、实际子进程 CPU 时间、token、API 成本 |

详细定义保存在 `analysis/metric-definitions.json`；不计算加权总分。

- 语法通过率分母为成功生成程序数；另外保留各编译器拒绝、崩溃和超时状态。编译器失败标为 `UNDETERMINED_COMPILER_FAILURE` 并保存至 unresolved，而非仅按坏输入处理。
- `ubsan_clean_rate` 分母为语法通过程序数；它是动态检查通过率，不名为证明性 UB-free。`semantic_valid_rate` 为 null / UNPROVEN，不从 UBSan 推导语义证明。
- 矩阵编译成功率分母为实际尝试的配置；NOT_RUN 排除。可执行率分母为成功编译的配置。
- AST 分析所有成功生成的源文件，统计多样性时使用共同有效程序 cohort。多源文件作为 bundle 计算；排除头文件运行库定义，保留用户程序 AST。
- AST 对内部变量/函数绑定和自定义类型名作规范化，保留类型、运算符、控制流、内存结构和地址表达式常量。常规标量字面量被抽象；同时保留更严格的 AST 哈希用于审计。缺少有效程序的 AST 测量时，完整 Unique AST Ratio 为 null，同时给出已测子集比例和测量完整性。
- 内存特征包括直接/乘法/偏移/位掩码/取模索引、指针声明、解引用、取地址、成员访问及访问子树哈希；这些是语法特征，不宣称证明别名关系。
- Pass 和源码覆盖率使用共同有效程序、O2/O3 的 compile-only 补充测量。所有方法都测量全部有效程序，不默认仅抽样 20 个。
- Pass 调用通过 `-fdebug-pass-manager` 采集，IR 变化由 `-print-changed=diff` 采集；明确排除 omitted because no change。激活频率按完整测量程序计数，不按调用次数冒充程序数。
- LLVM 覆盖率默认作用域为 `llvm/lib`，同时单列 LoopVectorize、InstCombine、GVN、LICM、SLPVectorizer。区域、分支等使用 llvm-cov 输出；保留失败/超时的测量计数，缺失不填零。部分测量不会参与完整独有覆盖率比较。
- 效率同时报告纯生成和端到端时间。端到端包含 Oracle 与附加测量，CPU 为受限子进程实测，包含异常复验；不冒充宿主全部 CPU 或远端 GPU 时间。LegoFuzz 在线 API 为零；本次离线建库的 API/token/耗时/原生 CPU 单独记录并纳入总成本，同时报告离线成本摊销。未知计费仍保留未知。

## 根因与确认

脚本不会把可复现差分、启发式分组当作独立 Bug。未经审查的 `unique_root_causes` / `unique_miscompilation_root_causes` 为 null。有证据时，可在 RUN 目录保存 `reviews.json`：

```json
[
  {
    "case_id": "whitefox-r0-00000",
    "root_cause_id": "reviewed-loopvectorize-001",
    "reviewer": "实际审查人",
    "evidence": "实际报告或证据路径",
    "confirmed": false
  }
]
```

只有带 reviewer、evidence 且对应可复现合格候选的记录才纳入已审查根因。`confirmed: true` 还必须提供 `confirmed_by`；脚本本身不作确认。

## 跨方法比较

每个方法评估结束后，自动寻找同 study、同 Oracle 和测量环境中已完成的其他方法，每组只取最近一次，写到 `results/comparisons/<唯一目录>`。只有一个方法时不伪称“独有”贡献。

`coverage-complementarity.json` 计算同一二进制、scope、cohort 下各方法独有行/分支结果/函数 ID、两两交集、并集、Jaccard 和相对最佳单方法的覆盖增益。只有完成测量的组参与；未完成组列明原因。跨方法比较不是对各方法覆盖率百分比求和。

`size-matched.json/csv` 按预定义 LOC × AST nodes 分箱，使用每箱各方法相同数量的程序做确定性匹配，报告匹配后的 AST 与 Pass 多样性。没有公共规模分箱时明确报告无可匹配样本，不伪造结果。目前没有对匹配子集重新跑源码覆盖率，明确标为 NOT_REPLAYED_FOR_MATCHED_SUBSET。

固定时间补充实验继续支持 `--mode time --seconds 1800`，也会在生成预算结束后自动评估；时间预算与固定 1000 次的主实验应分开报告。

## 验证与恢复

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests -q
python3 scripts/verify_evaluation.py
# 中断后用实际 RUN 恢复评估，无须重新生成
bash scripts/run_evaluation.sh --runs results/runs/<实际RUN>
```

`verify_evaluation.py` 用本地模拟 API 跑六个方法各一个真实管线样例，无付费调用；另用受信任小程序验证真实 profile/LCOV/独有分支计算。样例始终标为 fixture。它验证覆盖率传输与数学统计，不能替代完整 Clang 插桩版的构建验证，也不是论文正式结果。
