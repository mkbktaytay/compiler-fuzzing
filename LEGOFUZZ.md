# LegoFuzz 完整工作流

默认入口已从“官方库在线 QuickStart”改为原工作的完整三阶段流程：

1. **离线 LLM 转换**：用固定真实 C 代码语料，执行上游 `process_single_item` 和原始 `PROMPT_ROLE` / `PROMPT_CODE`，把每个输入转换成一个整数 I/O 函数。
2. **原生建库**：依次运行原始 `functionextractor/extract.py`、`iogenerator/generate.py`、`profiler/profile.py`、`profiler/dedup.py`。I/O 阶段调用上游 diopter Sanitizer（UB/Address Sanitizer）并比较 GCC/Clang O0/O1/O2/O3/Os；profiling 运行上游插桩工具，保留原生 profile 和 alive tags。
3. **在线组合**：只读取本次新建函数库，用上游 `Synthesizer` 默认组合概率 80、1 个 mutant、10 次迭代生成完整程序，再自动进入共同 Oracle 和五维测评。

```bash
cd /mnt/c/ccode/fuzzing/compiler-fuzzing
export LLM_BASE_URL='你的服务地址/v1'
export LLM_API_KEY='你的密钥'
bash scripts/run_legofuzz.sh
```

不需要手填函数库路径。入口自动准备本地工具和语料，再按当前配置调用 API。正式实验没有在代码修改时自动启动。

## 当前固定规模与差异

- 在线依旧为 **1000 次生成尝试**，与其余五组一致；不是每个在线程序都重新调用 LLM。
- 离线默认为 **100 个真实输入、至多一次逻辑请求/输入**，传输错误最多重试一次且每次记账。使用上游固定提示、512 输出 token、temperature 0.7、top_p 0.7 和原 stop 序列；默认统一的 DeepSeek-V4.1-Flash，关闭思考。保留上游 fenced-code 提取，不通过自动修复或无限重试美化成功率。
- `config/lego-corpus.json` 固定 AnghaBench 提交和每个文件的 Git blob ID，选择 8cc/curl 各 50 个文件；本地保存 SHA256。这是可重复的有限语料子集，**不宣称与论文使用的模型、语料规模和预算完全一致**。
- 原生工具使用 LLVM/Clang 18.1.3；上游 CMake 要求 >=18，但 HeaderExtractor 实际使用 Clang20 的 InclusionDirective 参数。在独立构建副本删除了未使用的 ModuleImported 参数，以兼容18的接口；原始快照保持不变，调整前后哈希写入构建 manifest。
- diopter 固定 0.0.31，I/O 数为每函数 5 个，CPU worker=1。CompCert、TypeSanitizer 为上游“若存在则使用”的可选检查，目前未安装，明确写入 manifest，不能声称做过这两项检查。
- 原生建库和生成代码的编译、执行都在无网络、非 root、只读工具和有限资源 Docker 中完成。API 密钥只在宿主使用，不挂进容器。

配置位于 `config/six-methods.yaml` 的 `generators.legofuzz`。默认下载/编译缓存放在 Linux `/tmp/compiler-fuzz-lego-native` 和 `/tmp/compiler-fuzz-lego-corpus`，不修改宿主工具链。公共源码覆盖率插桩编译器仍由六组共用。

## 产物与成本

每个 RUN / repetition 下：

```text
legofuzz/rep-0/offline/
  manifest.json            # 源码/模型/参数/语料/偏差
  prompts/                 # 每个输入的实际提示
  requests/                # 请求状态、usage、费用和原始响应
  generated/               # 本次 LLM 输出函数
  native-stages.json       # 真实抽取、I/O、profiling、去重日志及 CPU
  database/
    extracted.jsonl
    with-io.jsonl
    profiled.jsonl
    functions.jsonl        # 在线实际使用的新库
  summary.json             # 离线成本、时间、可用函数数、库哈希
```

离线成功后，每个在线 generation.json 记录新库 SHA256 与 offline identity。库为空、无 I/O 或没有活跃 profile 函数时直接报错，不回退官方附带库。API 每次调用继续实时打印费用。离线成本在汇总中只加一次；efficiency 中分别报告离线费用/时间、在线费用/时间、摊销到每个生成程序的离线 API 成本、总时间和 token。

相同 RUN 恢复时复用已完成并核验哈希的新库，避免重复付费；已经发出但结果不明的 pending 请求不静默重发。新的 RUN 重新生成和建库，不把旧库成本隐去。

`mode: bundled` 仅供明确标注的旧在线组合 fixture 使用；默认配置为 `mode: full`，正式流程不自动回退。

## 验证

```bash
python3 scripts/verify_lego_full.py
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests -q
```

全流程验证使用本地模拟 API 生成两个函数，再实际运行上游抽取、I/O 验证、profiling、去重、新库在线组合和 GCC/Clang 共同评估；验证恢复不会重复请求、费用不重复累加。它没有消耗真实 API 费用，不能据此认定 DeepSeek 的真实响应质量已验证。结果保存在 `logs/lego-full-verification.json`。
