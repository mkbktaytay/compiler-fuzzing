> 忠实度复核更正（2026-11-27）：仍存在 WhiteFox 源码预处理、Fuzz4All 长度语义及 FeatureFuzz 核心组件替换等差异；下文“原生流程”不等于严格复现。详见 [METHOD_FIDELITY_REVIEW.md](METHOD_FIDELITY_REVIEW.md)。

# 六种方法的原生流程

当前 study 为 `six-native-methods-v7-chat-c23-1000`。生成阶段使用各方法的原始语言、提示、阶段和反馈；共同 Oracle 是后续独立测量，不反向修改生成结果。上游快照及逐文件哈希位于 `third_party/methods/manifest.json`，历史运行不改写。

| 方法 | 默认生成流程 | 语言与反馈 |
|---|---|---|
| Csmith | 固定上游原生二进制，只传 seed；取消关闭指针及函数/表达式规模限制 | C，完整 runtime 随源文件保存 |
| YARPGen | 固定原生 v1 的 C11 模式，保留全部源文件与头文件 | C11，不是新版 loop generator |
| Fuzz4All | full_run/c_std.yaml；1 个贪心及 3 个采样自动提示，每提示批次评分；显式聊天输出契约及 C 代码块提取，再进入原生清理和历史更新 | C2x；GCC14 检查；30 样本/批；保留停止标记；全部提示零分时提前停止 |
| WhiteFox | example.json 全部 20 个 LLVM 目标；每目标一次源码分析；每轮每目标 10 个测试；原生 Thompson sampling、示例池及奖励更新 | C++；真实带探针 clang/opt 检查目标行与跨目标发现 |
| FeatureFuzz | coverage_guided_feature；2 个输入特征 → 特征补全 → 测试生成 → GCC 覆盖率 → 新特征队列 | C++20；50 样本/批；原生两阶段提示与新覆盖奖励 |
| LegoFuzz | 真实语料 → 原始 LLM 转换 → 原生抽取 → I/O/动态检查 → profiling → 去重 → 新库迭代组合 | C；10 次组合；新库失败直接报错，不回退附带库 |

API 模型按用户要求替换；这不等于论文模型与实验规模的逐项复现。默认 `DeepSeek-V4.1-Flash`，可用 `LLM_MODEL` 覆盖。FeatureFuzz 的专门微调模型与普通 API 模型仍有区别。每组 1,000 次候选、LegoFuzz 离线 100 次，是本项目预算。

WhiteFox 固定 LLVM16.0.6，保留全部目标。上游 hints 混入三个较新函数签名，适配层明确解析到 LLVM16 的实际签名；源码、解析签名和分析提示均保存。FeatureFuzz 使用 GCC13.2 的真实基本块覆盖率及原始共享内存位图 ABI；本地 trace-pc 插桩属于工具链适配，不声称覆盖位置与论文二进制逐位相同。上游配置提到但仓库不存在的 all_specific_features.json 使用实际附带的 all_pr_specific_features.json。

## API 与入口

所有受支持入口的 API 阶段，包括自动提示、源码分析、特征补全和离线建库，通过同一个计账客户端，默认且必须读取导出的 `LLM_BASE_URL`、`LLM_API_KEY`。缺失时明确报错，不回退其他服务。`.env` 只补充未导出的变量，不覆盖 export；可选 `LLM_MODEL` 优先于历史 OPENAI_MODEL。密钥不写入记录或容器。

```bash
cd /mnt/c/ccode/fuzzing/compiler-fuzzing
export LLM_BASE_URL='你的兼容服务地址/v1'
export LLM_API_KEY='你的密钥'
# 可选 export LLM_MODEL='你的模型'
bash scripts/run_csmith.sh
bash scripts/run_yarpgen.sh
bash scripts/run_fuzz4all.sh
bash scripts/run_whitefox.sh
bash scripts/run_featurefuzz.sh
bash scripts/run_legofuzz.sh
```

每个入口先准备所需原生工具，再生成并自动评估；首次 WhiteFox/FeatureFuzz 编译可能需要较长时间。原生工具缺失直接停止，不退回单目标、随机策略或 no-input 消融。共同评估保留各方法语言；WhiteFox 同时比较正常退出码与输出。

API 上限默认 20,000 次，包含传输重试。Fuzz4All 自动提示评分额外消耗 4×30 个生成请求和 4 个提示请求；WhiteFox 每目标分析一次后复用；FeatureFuzz 每个候选包含特征补全和测试生成。批次 API 成本记在发起批次的候选上，后续队列样本不重复收费，按整轮总成本比较。

只做小规模生成：`python3 scripts/run_generation.py --config config/six-methods.yaml --generators <方法> --pilot --attempts 5`。WhiteFox 少于 200 个候选时是部分原生轮次，记录 full_native_round=false，不伪造完整反馈奖励；Fuzz4All/FeatureFuzz 尾批次可缩小。新 study 评估入口：`bash scripts/run_six_methods.sh evaluate`。

## 验证

```bash
python3 scripts/setup_methods.py --check
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests -q
python3 scripts/verify_native_methods.py
python3 scripts/verify_lego_full.py
```

原生验证使用本地模拟 API、真实原生编译器及 Docker 隔离，执行两轮 WhiteFox 示例反馈、两批 Fuzz4All 自动提示/历史反馈和 FeatureFuzz 覆盖率/特征队列反馈。缩小批次仅用于验证，结果标注 fixture_only；LegoFuzz 完整离线验证另有独立入口。这类测试验证流程和接口；真实模型输出质量须由真实 API 运行评估。最新证据见 logs/ 和 STATUS.md。


## Fuzz4All 聊天输出及 C23 修复（v7）

针对运行 20261127T154204-f451db34 的失败，生成模型现在用 system 消息明确接收原生续写前缀并输出纯 C；如果服务仍返回说明和围栏，只提取第一个 C/无语言代码块。自动提示摘要仍保留原有 system/user 消息、四提示评分及温度，代码规范化在提示评分和正式生成中一致使用。没有新增程序修复、失败重采样或额外生成请求；不会自动补括号或改错 API 名称。原回答、提取后续写、原生长度参数和 finish_reason 均归档。

聊天输出预算显式为 chat_max_output_tokens=4096；这是避免长聊天回答在 1024 输出 token 截断的适配参数，不冒充 StarCoder tokenizer 下的原生总长度限制。所有自动提示零分时，保存诊断并在正式生成前报错；缓存零分提示也不能绕过此检查。

共同 Oracle 升级到独立镜像 compiler-fuzzing:c23-v2，GCC 使用 /usr/bin/gcc-14，Clang 保持 18.1.3；测评镜像为 compiler-fuzzing:metrics-c23-v2。六组共同使用该配置，避免只给 Fuzz4All 更换 Oracle。正式 API 请求前会真实编译运行 stdbit.h/stdckdint.h 测试；失败先报环境错误。旧镜像和旧 run 的源码/统计均保留；工具链改变后请在新 study 重跑比较，不能直接把 v6 和 v7 当作相同评估条件。

入口不变：bash scripts/run_fuzz4all.sh；默认仍为 1000 次候选。可先运行 bash scripts/run_fuzz4all.sh --pilot --attempts 5。即使只生成 5 个候选，默认自动提示评分仍需要 4×30 个模型生成样本，另有 4 个提示摘要请求，会产生真实费用。

验证包含聊天说明/围栏、未闭合围栏截断保留、全零评分提前停止、缓存失败保护，以及真实 Docker C23 编译和两批反馈。历史样本 00627 未修改源码即在新 GCC14/Clang18 下通过语法检查。模拟 API 验证不保证真实服务的通过率；本进程未继承 LLM_BASE_URL/LLM_API_KEY，也没有 .env，因此未调用真实服务。
