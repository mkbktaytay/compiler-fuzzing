# 方法忠实度复核（2026-11-27）

结论：不是全部忠实复现。Csmith 与 YARPGen 在指定版本的生成器层面基本保持原生；四种 LLM 方法保留了主要机制，但仍有实际行为偏差或未核验的论文配置。此前“已补齐原生流程”的表述不能解释成“全部忠实于原工作”。

本次逐项对照固定提交的上游源码与当前适配器，并用不调用 API 的探针复现关键差异。四个上游快照的文件哈希均校验通过。没有修改生成逻辑，没有调用付费 API，也没有把历史集成测试当作忠实度证明。

## 六种方法

| 方法 | 生成机制 | 忠实度判断与边界 |
|---|---|---|
| Csmith | 原生二进制，只额外传 seed，args 为空，保留 runtime | 指定版本生成器基本忠实；原论文版本、编译器及实验配置未逐项复现 |
| YARPGen | 原生 v1，--std=c11，保留多文件输出 | 指定 v1/C11 变体基本忠实；不能代表不同版本或所有论文实验 |
| Fuzz4All | 自动提示、四提示评分、原生清理、批次历史更新已接入 | 仍有 token 长度语义和模型输入封装偏差，不能称严格复现 |
| WhiteFox | 当前 LLVM example.json 的 20 个目标、源码分析、原生示例池与 Thompson sampling 已接入 | 源码预处理和提示内容存在已确认偏差，不能称严格复现；20 个示例目标不等于整篇论文全部目标 |
| FeatureFuzz | 两阶段提示、特征组合、覆盖率新颖性奖励和新特征队列已接入 | 专门微调补全模型未复现；覆盖率构建及初始特征文件属于适配，不能称原实验完整复现 |
| LegoFuzz | 原生 LLM 转换、抽取、5 对 I/O、profiling、去重、Synthesizer 已接入 | 完整主要阶段保留；语料子集、模型、预算、LLVM 接口补丁与共同 Oracle 仍不同，属于工作流复现 |

## 已确认的行为差异

### 1. WhiteFox 源码分析没有执行上游精简，而且读入插桩后的源码

上游 llvm-exec/json_parser.py:92 调用 simplify_func，main.py:34 在 add_instrument（main.py:48）之前提取函数体。当前 generators/whitefox_native.py:71 直接提取原生构建目录的完整函数体，再在第 73 行插入模板；该目录在 scripts/prepare_whitefox_native.py:58 已加入探针。

本次对所有 20 个目标运行同一上游 simplify_func 比较：18 个目标在忽略空白后仍不同，20 个目标的当前输入均包含新增 LLVM_DEBUG 探针。例如 ADCE 输入由 2427 字符变为上游精简后的 1435 字符。探针与无关控制流会改变分析模型接收到的信息；这不只是替换服务地址。

### 2. Fuzz4All 总长度上限变成输出长度上限

上游 Fuzz4All/model.py:98 使用 max_length=min(self.max_length, input_tokens+max_length)，且以 StarCoder tokenizer 对 <fim_prefix> + prompt + <fim_suffix><fim_middle> 编码。当前 generators/native_upstream.py:42 直接映射成 max_output_tokens=max_length；generators/api_client.py:61 以 user chat 消息发送字符串。

本次执行上游 generate 的 AST，使用模拟 800 token 输入、1024 上限：上游最多剩 224 个新 token，当前请求允许 1024 个新 token。该检查无网络、无模型下载。模型和 tokenizer 替换是用户允许的配置变化，但总长度与输出长度的额外差异必须单独处理，不能宣称数值相同即预算相同。

### 3. WhiteFox 阶段交接重新实现，未与上游提示生成逐项一致

当前 whitefox_native.py:79 原样保存分析回答，第 93 行直接嵌入需求。上游 llvm-exec/gen_prompt.py:89 先通过 remove_commented_lines(NL_path, '...') 去掉占位行，再调用模板替换和空白规范化；其 GPT4 脚本另存处理后代码与原始文本。不同上游文件路径使用哪个产物，需要明确固定，不能把通用回答直接转交等同于原提示管线。

上游 gpt4.py:109 调用 process_msg：给定“说明 + fenced C++ + 说明”时返回纯代码；当前适配器保留整段。这个探针证明存在不同产物，不能据此断言所有上游流程都使用处理后的代码文件，因为 gen_prompt_nl2test 读取的是 .txt。

### 4. FeatureFuzz 核心模型和奖励所依赖的覆盖位置已替换

原配置 feature_generation_llm.name=ft_qwen_4b、生成模型 qwen3-32b、total_branch=1478061。当前两个 StageModel 都使用同一个 client.model（featurefuzz_native.py:70）；没有在本项目复现专门微调模型或训练过程。LLM_BASE_URL/LLM_API_KEY 替换是用户明确要求，但并不证明专门微调组件与通用模型等价。

当前 prepare_feature_native.py 使用 GCC13.2、Clang trace-pc 及自建 PC→位图映射，运行 manifest 为 3989958 个位置。这是真实覆盖率，不是伪造指标，但覆盖位置改变会改变新特征入队时机与后续搜索轨迹。原配置引用的 all_specific_features.json 也被替换为仓库实际附带的 all_pr_specific_features.json，未证明两者内容相同。应标注为覆盖率引导机制的工具链适配。

## 已保留且没有发现上述级别偏差的机制

Fuzz4All 的 1 个贪心 + 3 个采样自动提示、每提示原生批次评分、Target.update 已接入。WhiteFox 的 sample_example_pool/update_example_pool 直接调用上游代码，正常完整轮次保留跨目标反馈；小于 200 个候选的默认小试运行属于部分轮次，不更新完整奖励。FeatureFuzz 使用原生 select_features/combine/after_generation_cases，原始 -O2 -std=c++20 编译命令保留。LegoFuzz 保留 5 对 I/O 与原生筛选；CompCert/TypeSanitizer 在上游也支持缺失，因此“未安装可选检查”不单独算实现错误。

LegoFuzz 当前 iterations=10 对应上游 README QuickStart 的显式 --iter 10，CLI 默认为 100，且 RAND=True 实际随机选择 5–10 次迭代；因此不能描述成每次固定执行 10 次，也不能仅凭与 CLI 默认不同就判定生成算法错误。

## API、评估和已有验证的边界

受支持的项目入口确实通过统一 APIClient 读取 LLM_BASE_URL 和 LLM_API_KEY，无服务地址回退；LLM_MODEL 可覆盖默认模型。上游固定快照保留原始 provider 实现作为对照，直接运行那些上游脚本不属于这个环境变量路由承诺。

共同 GCC/Clang、UBSan、六配置与异常复验是本项目的独立 Oracle；它提供统一比较条件，不代表每篇原工作的完整测试系统。27 项测试和本地模拟 API 集成检查证明流程可用，没有覆盖上述提示预处理和预算语义等价性。它们不能作为忠实复现证明。

严格结论：即使把用户允许的 API 服务与模型替换单独列为例外，WhiteFox 的源码分析预处理及 Fuzz4All 的长度语义仍存在额外偏差。当前应称“原生生成器 + 保留主要上游机制的 API 适配实验”，不能称“六种原方法完整忠实复现”。
