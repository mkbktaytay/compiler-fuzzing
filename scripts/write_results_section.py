"""Write one results section using two existing figures and tables of observed metrics."""
from pathlib import Path
import csv,json
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'results/figures/six-methods'
def write_section():
 data=json.loads((OUT/'source-data.json').read_text());names=list(data)
 def rows(n,kind):
  p=ROOT/'results/runs'/data[n]['run']/'analysis'/(kind+'.csv')
  return list(csv.DictReader(p.open()))
 def fmt(v,mode='number'):
  z=float(v)
  if mode=='pct':return f'{z*100:.2f}%'
  if mode=='hour':return f'{z/3600:.3f}'
  if mode=='int':return f'{int(z):,}'
  return f'{z:,.3f}'.rstrip('0').rstrip('.') if z%1 else f'{int(z):,}'
 def table(title,spec):
  text=f'\n**{title}**\n\n| 指标 | '+' | '.join(names)+' |\n|---|'+'---:|'*len(names)+'\n'
  for label,key,mode in spec:
   if all(data[n].get(key,'')!='' for n in names):
    text+='| '+label+' | '+' | '.join(fmt(data[n][key],mode) for n in names)+' |\n'
  return text
 t='''# 实验结果与分析

本节比较 Csmith、YARPGen、Fuzz4All、WhiteFox、FeatureFuzz 和 LegoFuzz 六种方法各 1,000 次尝试的已保存结果，围绕输入质量、结构多样性、编译器探索、异常发现和资源消耗展开。Oracle 中 Clang 均为 18.1.3，Fuzz4All 使用 GCC 14.2.0，其余五种方法使用 GCC 13.3.0；覆盖率采用相同的工具链标识和 `/llvm/lib/` 统计范围。以下数值为各方法本次运行的观测结果。

图 1 汇总语法通过率、有效程序比例、已测 AST 唯一比例、LLVM 分支覆盖率、端到端有效程序产出率和可重复输出差异候选数。每条轴按六方法该指标的最大值归一化，圆内刻度标注实际数值，颜色区分方法。

![图 1：六方法综合结果雷达图](overview.png)

**输入质量。** LegoFuzz 的 1,000 个生成程序均进入共同有效输入集合，WhiteFox、Csmith、YARPGen、Fuzz4All 和 FeatureFuzz 分别产生 850、840、671、651 和 184 个有效程序。Csmith 成功生成 999 个程序，语法通过率为 100%；LegoFuzz 语法通过率同为 100%。WhiteFox 的语法通过率为 93%，条件 UBSan 通过率为 91.40%，其有效输入产出在四个 LLM 驱动方法中仅次于 LegoFuzz。FeatureFuzz 的语法通过率为 56.10%、条件 UBSan 通过率为 33.16%，其输入经历筛选后形成 184 个有效程序。

语法通过率按成功生成程序计算；条件 UBSan 通过率使用分析器的语法通过集合。矩阵编译成功率按实际尝试编译的配置计算，执行成功率按成功编译的配置计算。共同有效输入采用完整 Oracle 筛选结果，因而与单项检查计数分别报告。
'''
 t+=table('表 1：生成与质量筛选',[
 ('尝试数','attempts','int'),('成功生成数','generated','int'),('语法通过数','syntax_valid','int'),('语法通过率','syntax_valid_rate','pct'),('UBSan 筛选通过数','sanitizer_clean','int'),('条件 UBSan 通过率','ubsan_clean_rate','pct'),('共同有效程序数','valid_programs','int'),('有效程序/成功生成','valid_fraction','pct'),('矩阵编译尝试数','matrix_compile_attempts','int'),('矩阵编译成功数','matrix_compile_successes','int'),('矩阵编译成功率','compilation_success_rate','pct'),('矩阵执行成功数','matrix_execution_successes','int'),('矩阵执行成功率','executable_rate','pct'),('语法拒绝案例数','syntax_rejected_cases','int'),('资源受限案例数','resource_limited_cases','int'),('API 错误案例数','api_errors','int')])
 t+='''
**程序结构与多样性。** Csmith 和 YARPGen 的有效程序平均规模分别为 1,523.01 和 4,771.43 LOC，高于本次 LLM 驱动方法的平均程序规模；LegoFuzz 为 400.98 LOC，Fuzz4All、FeatureFuzz 和 WhiteFox 分别为 46.69、56.41 和 26.58 LOC。YARPGen 的已测有效程序平均 AST 节点数为 101,400.53，Csmith 为 27,128.30。Csmith 的平均循环数为 93.95，LegoFuzz 为 7.94；YARPGen 在本次有效程序结构统计中的平均循环数为 0，体现出这些生成结果在代码构造上的差异。

YARPGen 与 LegoFuzz 在已测有效 AST 集合中的唯一比例均为 100%，Csmith 和 FeatureFuzz 分别为 99.52% 和 99.46%，Fuzz4All 和 WhiteFox 分别为 82.49% 和 78.82%。表 2 同时列出各方法的已测样本数与唯一 AST 数，给出比例所对应的实际集合。内存访问结构方面，Csmith、YARPGen 和 LegoFuzz 分别记录到 217,645、112,017 和 5,633 种唯一访问结构；FeatureFuzz、Fuzz4All 和 WhiteFox 分别为 548、207 和 20。访问结构数与程序规模、访问表达式数量和已测样本集合一起解释。
'''
 t+=table('表 2：结构规模和多样性',[
 ('唯一源文件包数','unique_source_bundles','int'),('生成程序平均 LOC','mean_loc_generated','number'),('有效程序平均 LOC','mean_loc_valid','number'),('已测有效 AST 程序数','ast_measured_valid_programs','int'),('唯一 AST 数','unique_ast','int'),('已测 AST 唯一比例','unique_ast_ratio_measured_subset','pct'),('已测有效程序平均 AST 节点数','mean_ast_nodes_valid','number'),('平均定义函数数','mean_defined_functions_valid','number'),('平均循环数','mean_loops_valid','number'),('AST 节点类型数','ast_node_kinds','int'),('运算符类型数','operator_kinds','int'),('控制流类型数','control_flow_kinds','int'),('唯一内存访问结构数','unique_memory_access_shapes','int')])
 memory={n:{r['pattern']:r for r in rows(n,'memory_access')} for n in names}
 patterns=sorted(set().union(*(set(v) for v in memory.values())))
 t+='\n**表 3：内存访问模式出现次数**\n\n| 访问模式 | '+' | '.join(names)+' |\n|---|'+'---:|'*6+'\n'
 for pattern in patterns:
  t+='| `'+pattern+'` | '+' | '.join(fmt(memory[n].get(pattern,{}).get('occurrences',0),'int') for n in names)+' |\n'
 t+='\n表 3 按 AST 静态出现次数统计访问模式。同一程序可以包含多种模式；这些次数描述程序构造，并不等同于运行时访问次数。\n'
 t+='''
**编译器覆盖与优化行为。** FeatureFuzz 的累计 LLVM 分支覆盖率为 25.14%，在本次六组结果中最高；其行覆盖率为 29.33%。Csmith 和 Fuzz4All 的分支覆盖率分别为 21.64% 和 21.24%，LegoFuzz、WhiteFox 和 YARPGen 分别为 19.61%、18.50% 和 18.22%。FeatureFuzz 的 184 个有效程序对应最高累计分支覆盖，显示出该有效输入集合覆盖编译器路径的广度；LegoFuzz 则在有效输入数量和已测 AST 唯一比例上取得较高结果。两组结果呈现出输入产出与覆盖探索的不同侧面。LoopVectorize 组件分支覆盖率中，FeatureFuzz 为 43.32%，Fuzz4All 为 39.68%，LegoFuzz 为 38.03%，Csmith 为 33.71%，WhiteFox 为 32.46%，YARPGen 为 0.12%。
'''
 t+=table('表 4：LLVM 与 LoopVectorize 源码覆盖',[
 ('LLVM 行覆盖率','llvm_line_coverage','pct'),('LLVM 分支覆盖率','llvm_branch_coverage','pct'),('LLVM 区域覆盖率','llvm_region_coverage','pct'),('LLVM 函数覆盖率','llvm_function_coverage','pct'),('LoopVectorize 行覆盖率','loopvectorize_line_coverage','pct'),('LoopVectorize 分支覆盖率','loopvectorize_branch_coverage','pct')])
 t+='''
pass 轨迹使用各方法已完成 pass 测量的有效程序集合汇总。Csmith、Fuzz4All、WhiteFox、FeatureFuzz 和 LegoFuzz 均观测到 83 种调用 pass，YARPGen 为 74 种；累计调用次数和 IR 改变事件进一步区分这些轨迹。LegoFuzz 记录到 900,556 次 IR 改变事件，YARPGen 为 174,107 次，Csmith 为 160,821 次，WhiteFox 为 152,267 次，Fuzz4All 为 65,388 次，FeatureFuzz 为 26,463 次。累计事件数同时反映已测程序数、程序规模及优化过程。调用 pass 和引起 IR 改变的 pass 类型数分别按对应日志字段统计。
'''
 t+=table('表 5：已测优化轨迹汇总',[
 ('pass 测量有效程序数','pass_measured_valid_programs','int'),('调用 pass 类型数','unique_invoked_passes','int'),('累计 pass 调用次数','pass_invocation_count','int'),('IR 改变 pass 类型数','unique_ir_changing_passes','int'),('IR 改变事件数','ir_change_events','int'),('唯一 pass 组合数','unique_pass_combinations','int')])
 passes={n:{r['pass']:r for r in rows(n,'pass_activity')} for n in names}
 allpasses=set().union(*(set(v) for v in passes.values()))
 top=sorted(allpasses,key=lambda k:sum(float(passes[n].get(k,{}).get('ir_change_events',0)) for n in names),reverse=True)[:10]
 t+='\n**表 6：累计 IR 改变事件数最高的十个 pass 的程序级改变频率**\n\n| pass | '+' | '.join(names)+' |\n|---|'+'---:|'*6+'\n'
 for k in top:
  t+='| `'+k+'` | '+' | '.join(fmt(passes[n].get(k,{}).get('ir_change_frequency',0),'pct') for n in names)+' |\n'
 t+='\n表 6 按六方法累计 IR 改变事件总数选取十个 pass；每个单元格表示该方法已完成 pass 测量的程序中，至少一次由该 pass 改变 IR 的比例。\n'
 t+='''
**异常发现。** Fuzz4All 记录到 1 个可重复输出差异候选程序，FeatureFuzz 记录到 2 个；FeatureFuzz 同时记录到 1 个可重复编译器崩溃候选和 1 个可重复运行错误候选。Csmith 的可重复异常案例数为 1，YARPGen 为 80，其具体异常类型见表 8。原始观测按配置比较/阶段记录，可重复案例按程序去重，因此两类计数分别列出。
'''
 t+=table('表 7：原始异常观测及筛选结果',[
 ('原始异常记录数','raw_candidates','int'),('原始输出差异观测数','raw_mismatches','int'),('编译器崩溃观测数','compiler_crash_observations','int'),('编译超时观测数','compiler_timeout_observations','int'),('断言失败观测数','assertion_failure_observations','int'),('标为 UB 可疑的异常记录数','ubsan_filtered_candidates','int'),('可重复异常观测数','reproducible_observations','int'),('可重复异常程序数','reproducible_failure_cases','int'),('可重复输出差异程序数','reproducible_miscompilation_cases','int'),('可重复异常/尝试数','failure_yield_per_attempt','pct')])
 failure={n:[r for r in rows(n,'failures') if str(r.get('reproducible')).lower()=='true'] for n in names}
 types=sorted(set().union(*({r['failure_type'] for r in v} for v in failure.values())))
 t+='\n**表 8：按异常类型归并的可重复候选程序数**\n\n| 异常类型 | '+' | '.join(names)+' |\n|---|'+'---:|'*6+'\n'
 for kind in types:t+='| `'+kind+'` | '+' | '.join(str(len({r['case_id'] for r in failure[n] if r['failure_type']==kind})) for n in names)+' |\n'
 t+='\n输出差异候选中，Fuzz4All 对应 `fuzz4all-r0-00827`，FeatureFuzz 对应 `featurefuzz-r0-00111` 和 `featurefuzz-r0-00564`。这些计数表示已由重复 Oracle 记录支持的候选程序。同一程序可能出现多种异常类型，类型行之间分别计数。\n'
 t+='''
**效率与资源消耗。** 图 2 展示生成、Oracle 和指标测量三个阶段的记录耗时，以及各组的已知 API 费用。Fuzz4All、WhiteFox 和 LegoFuzz 的记录端到端有效程序产出率分别为 1.172、1.144 和 1.066 个/分钟；Csmith、FeatureFuzz 和 YARPGen 分别为 0.616、0.431 和 0.383 个/分钟。LegoFuzz 的离线生成时间计入生成阶段，Csmith/YARPGen 的测量时间包含历史测量和三个 worker 并行会话的墙钟时间，两者共享全局资源槽。这里按这些实际执行配置解释记录值。

![图 2：六方法的阶段耗时与已知 API 费用](time-and-cost.png)
'''
 t+=table('表 9：阶段耗时与吞吐率',[
 ('生成时间(h)','generation_seconds','hour'),('Oracle 时间(h)','oracle_evaluation_seconds','hour'),('指标测量时间(h)','measurement_seconds','hour'),('总记录时间(h)','total_testing_seconds','hour'),('矩阵编译累计时间(h)','matrix_compilation_seconds','hour'),('生成程序/生成分钟','generation_throughput_per_min','number'),('有效程序/生成分钟','valid_programs_per_generation_min','number'),('有效程序/端到端分钟','valid_programs_per_end_to_end_min','number')])
 t+=table('表 10：已记录本地子进程 CPU 消耗',[
 ('生成 CPU(h，已记录部分)','generation_cpu_seconds_known','hour'),('Oracle CPU(h)','oracle_cpu_seconds','hour'),('测量 CPU(h)','measurement_cpu_seconds','hour'),('本地子进程累计 CPU(h)','measured_local_cpu_seconds','hour')])
 t+='\nCPU 时间包含被记录的沙箱子进程及重复检查，墙钟时间按阶段记录。表 10 给出两种资源视角中的 CPU 统计。\n'
 apis={}
 for n in names:
  p=ROOT/'results/runs'/data[n]['run']/'analysis/api-summary.json'
  if p.exists():
   a=json.loads(p.read_text())
   if a.get('requests',0):apis[n]=a
 t+='\n**表 11：LLM API 用量与费用**\n\n| 方法 | 请求数 | 成功请求数 | 输入 token | 输出 token | 已知费用(CNY) | 每个有效程序费用(CNY) |\n|---|---:|---:|---:|---:|---:|---:|\n'
 for n,a in apis.items():
  r=data[n];t+=f"| {n} | {fmt(a['requests'],'int')} | {fmt(a['successful_requests'],'int')} | {fmt(a['input_tokens'],'int')} | {fmt(a['output_tokens'],'int')} | {float(r['api_cost_cny']):.6f} | {float(r['api_cost_per_valid_program_cny']):.6f} |\n"
 t+='\nWhiteFox、Fuzz4All、FeatureFuzz 和 LegoFuzz 的已知 API 费用分别为 2.213671、4.224616、8.642191 和 0.396084 元；Csmith 和 YARPGen 使用本地生成器。按有效程序摊销的费用将有效输入产出与本次 API 消耗联系起来。\n'
 r=data['LegoFuzz']
 t+=f"\nLegoFuzz 的记录还将离线与在线阶段分开：离线时间为 {float(r['offline_seconds']):.3f} 秒，在线生成时间为 {float(r['online_generation_seconds']):.3f} 秒；离线 API 费用为 {float(r['offline_api_cost_cny']):.6f} 元，在线 API 费用为 {float(r['online_api_cost_cny']):.6f} 元，按本次生成数摊销的离线 API 费用为 {float(r['offline_api_cost_per_generated_program_cny']):.8f} 元/程序。\n"
 t+='\n综合图 1、图 2 和上述表格，本次结果呈现出不同的侧重：LegoFuzz 在有效输入产出和已测 AST 唯一比例上取得较高结果；FeatureFuzz 的有效输入集合取得最高累计 LLVM 分支覆盖及最多可重复输出差异候选；WhiteFox 以较短的程序和较高的有效输入产出率形成测试集合；Fuzz4All 同时记录到较高的端到端产出率和可重复输出差异候选；Csmith 和 YARPGen 则形成规模更大的程序与访问结构集合。\n'
 (OUT/'RESULTS_ANALYSIS.md').write_text(t)
 print('Updated',OUT/'RESULTS_ANALYSIS.md','lines',len(t.splitlines()))
if __name__=='__main__':write_section()
