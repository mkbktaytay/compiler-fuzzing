# 2026-11-27：Fuzz4All 聊天接口及 C23 修复（v7）

新 study：six-native-methods-v7-chat-c23-1000；命令入口不变。Fuzz4All 已加入纯 C 聊天输出契约、C 围栏提取、原始回答与 finish_reason 归档、显式 4096 输出 token 预算，以及自动提示评分全零时的提前停止。四提示评分、原生生成/清理和历史反馈继续使用上游机制；聊天适配及预算差异明确记录，不声称解决此前全部忠实度问题。

独立 Oracle 镜像 compiler-fuzzing:c23-v2 和测评镜像 compiler-fuzzing:metrics-c23-v2 已构建，六组共同使用 GCC14/Clang18，API 前检查真实 stdbit/stdckdint 编译运行。旧镜像与旧实验保持。30 项测试通过；本地模拟聊天回答（含说明和围栏）已通过真实编译、UBSan、六配置及两批反馈。C23 探针在 Oracle/测评镜像均通过，旧环境被正确拒绝；历史样本 00627 保持源码哈希不变，在新环境通过双编译器语法检查。

证据：logs/fuzz4all-c23-verification.json 与 logs/native-methods-verification.json。当前进程无导出凭据及 .env，未做真实 API 试运行；没有自动启动正式 1000 次。以下为历史记录。

---

> 忠实度复核更正（2026-11-27）：仍存在 WhiteFox 源码预处理、Fuzz4All 长度语义及 FeatureFuzz 核心组件替换等差异；下文“原生流程”不等于严格复现。详见 [METHOD_FIDELITY_REVIEW.md](METHOD_FIDELITY_REVIEW.md)。

# 2026-11-27：原生方法流程及导出 API 验证

当前默认 study：six-native-methods-v6-exported-api-1000。Csmith 恢复无额外约束的默认参数；Fuzz4All 恢复自动提示、原生批次评分和历史反馈；WhiteFox 恢复 20 个目标、源码分析、原生示例池与 Thompson sampling 奖励；FeatureFuzz 恢复特征补全、生成与真实覆盖率特征队列；LegoFuzz 默认完整离线建库后在线组合；YARPGen 保留原生 v1 多文件 C11 模式。

WhiteFox LLVM16.0.6 已构建，全部 20 个目标探针可用。FeatureFuzz GCC13.2 已构建，真实基本块位图共 3989958 个插桩位置。全部受支持 API 阶段默认读取 LLM_BASE_URL、LLM_API_KEY，可选 LLM_MODEL，未导出则报错，不回退其他服务。模型和预算差异及工具链适配明确记录在 METHODS.md。

最终验证：27 项测试通过；六方法共生成 54 个验证样本，6 个代表均通过 GCC/Clang 语法检查、UBSan 与六配置矩阵。WhiteFox 两轮各覆盖全部目标，2 个目标获得真实探针反馈；FeatureFuzz 两批后覆盖 50,261 个位置，新特征队列有 3 项；Fuzz4All 自动提示与历史反馈实际运行。84 次请求全部来自本地模拟 API，真实付费请求为零。LegoFuzz 完整离线建库、新库组合与公共评估另外复验通过。验证样例不纳入正式实验。

证据：logs/native-methods-verification.json、logs/native-fidelity-audit.json、logs/lego-full-verification.json。集成运行：/mnt/c/ccode/fuzzing/compiler-fuzzing/logs/native-fixture-20261127T072110264969。

当前进程未继承 LLM_BASE_URL、LLM_API_KEY，故未验证真实服务输出。没有启动正式 6,000 次实验。下文仅为历史记录。

---

# LegoFuzz 默认完整流程

LegoFuzz 已切换为真实代码语料 → 原始 LLM 转换 → 上游原生抽取/I/O/profiling/去重 → 新库在线组合 → 共同测评。默认离线 100 次逻辑请求，在线仍 1000 次尝试，分开计费；新库失败不回退附带库。两个模拟 API 函数已贯穿真实原生建库、新库组合和 GCC/Clang 评估，并核验成本只记一次。26 项测试通过。真实模型输出质量仍需正式服务验证。详细差异见 LEGOFUZZ.md。以下为历史记录。

# 五维自动测评版本

默认仍为六组各 1000 次；每个 run_方法.sh 生成完成后自动进入 Oracle、AST/Pass、真实覆盖率及分析。完整 Clang 18.1.3 插桩构建尚未完成验证；覆盖率链路已通过受信任小程序验证，首次命令自动构建并自检。详见 EVALUATION.md。以下为历史记录。

# 当前默认方案

当前为六组、每组默认 1,000 次生成尝试，独立 llm 实验组已移除。入口为 `scripts/run_six_methods.sh`，详细机制和命令见 METHODS.md。以下记录描述历史版本，不作为当前默认配置。

# 当前配置更新：DeepSeek、每组 1,000 次、分阶段运行

- 默认模型 DeepSeek-V4.1-Flash，文本输入 2.00、缓存输入 0.04、输出 8.00 元/百万 tokens。
- 默认传入 thinking.type=disabled，日志保存模型、费率、usage 和实时成本。
- run_csmith.sh / run_yarpgen.sh / run_llm.sh 各生成 1,000 次候选（一次重复），不自动评估。
- run_evaluation.sh 在全部生成后统一评估，不要求 API 密钥，不会重新生成。
- 总候选尝试 3,000；LLM 最大 2,000 次请求，涵盖每次尝试的一次传输重试。
- 分开记录 generation-completed.json 和 completed.json，评估支持重跑跳过已完成案例。
- OOM 保留 RESOURCE_LIMIT 标记并继续，费用不因跳过评估而丢弃。
- 历史 Qwen 结果和费率保留在旧运行 manifest 中，不改写。

## 修改前验证历史


已重写为 Csmith / YARPGen v1 / 单轮 LLM API 三组实验。

- 默认正式设计：50 次候选 × 3 组 × 3 重复；Pilot 每组 5 次。
- 默认 Qwen3.8-Flash；费率输入 0.80、缓存输入 0.10、输出 2.70 元/百万 tokens，关闭思考。
- Docker 隔离镜像已构建，无网络、非 root、资源受限，无宿主执行回退。
- 统一 GCC/Clang 语法、双 UBSan、六配置矩阵、三次额外复验已实现。
- 9 项自动测试通过，含 UB 筛除、配置对稳定性、API 重试计账、恢复不重复请求。
- 统一 Pilot：results/runs/20261125T223027-490dbe18；Csmith 4/5 有效、YARPGen 4/5 有效，模拟 API 5/5 有效。
- Csmith 一例双 UBSan 执行超时；YARPGen 一例 Clang UBSan 编译超时；都不计已确认 bug。
- 模拟 API 的费用为计账测试值，不是真实付费账单，整轮 manifest 标注 fixture_only。
- C-Reduce 完整适配器已用故障注入验证，原始差异在缩减后及三次复验仍保留；缩减达到 40 秒预算超时，未声称完成最小化。
- 真实 API Pilot、正式 450 次及时间预算补充实验未在新方案下运行。
- coverage、人工确认 bug、人工审查耗时未测量，统计留空。

旧项目已移到 ../archive/，旧数据不纳入新方案分析。
