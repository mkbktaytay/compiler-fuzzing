"""Package existing six-method figures, add metric plots, and write one results section."""
from pathlib import Path
import csv,json,re,shutil
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/'results/figures/six-methods';OUT=ROOT/'results/figures/six-methods-report'
OUT.mkdir(parents=True,exist_ok=True)
for p in SRC.iterdir():
 if p.suffix in ('.png','.pdf','.svg','.csv','.json'):shutil.copy2(p,OUT/p.name)
data=json.loads((SRC/'source-data.json').read_text());names=list(data)
colors=['#b54436','#217d86','#4575b4','#4c9853','#db8d24','#9964b0']
plt.rcParams.update({'font.size':11,'pdf.fonttype':42,'svg.fonttype':'none','axes.spines.top':False,'axes.spines.right':False})
def save(fig,name):
 fig.tight_layout()
 for ext in ('png','pdf','svg'):fig.savefig(OUT/(name+'.'+ext),dpi=220,bbox_inches='tight')
 plt.close(fig)
def rows(name,file):
 p=ROOT/'results/runs'/data[name]['run']/'analysis'/(file+'.csv')
 return list(csv.DictReader(p.open()))
def bars(ax,key,title):
 vals=[float(data[n][key])*100 for n in names];ax.bar(names,vals,color=colors)
 ax.set_title(title,fontweight='bold');ax.set_ylabel('Percent');ax.set_ylim(0,115);ax.tick_params(axis='x',rotation=25);ax.grid(axis='y',alpha=.18);ax.set_axisbelow(True)
 for i,v in enumerate(vals):ax.text(i,v+2,f'{v:.1f}%',ha='center',fontsize=9)
fig,axs=plt.subplots(2,2,figsize=(13,8))
for ax,(key,title) in zip(axs.flat,[('syntax_valid_rate','Syntax acceptance / generated'),('ubsan_clean_rate','UBSan acceptance / syntax-accepted'),('compilation_success_rate','Compilation success / attempted configs'),('executable_rate','Execution success / compiled configs')]):bars(ax,key,title)
save(fig,'quality')
structure={n:[r for r in rows(n,'case_structure') if str(r.get('valid')).lower()=='true'] for n in names}
fig,axs=plt.subplots(2,2,figsize=(14,9));distribution=[]
for ax,(key,label) in zip(axs.flat,[('source_loc','Source LOC'),('ast_nodes','AST nodes'),('functions','Defined functions'),('loops','Loops')]):
 samples=[]
 for n in names:
  v=[float(r[key]) for r in structure[n] if r.get(key,'')!=''];assert v;samples.append(v)
  distribution.extend({'method':n,'metric':key,'value':z} for z in v)
 b=ax.boxplot(samples,patch_artist=True,showfliers=True,flierprops={'markersize':2,'alpha':.25})
 for patch,c in zip(b['boxes'],colors):patch.set_facecolor(c);patch.set_alpha(.45)
 ax.set_xticks(range(1,7),[f'{n}\nn={len(v)}' for n,v in zip(names,samples)],rotation=20,ha='right');ax.set_title(label,fontweight='bold');ax.grid(axis='y',alpha=.2)
 if key in ('source_loc','ast_nodes'):ax.set_yscale('log');ax.set_ylabel('Log scale')
 else:ax.set_yscale('symlog',linthresh=1);ax.set_ylim(bottom=0);ax.set_ylabel('Symlog scale (linear near zero)')
save(fig,'program-structure')
with (OUT/'program-structure-data.csv').open('w') as f:
 w=csv.DictWriter(f,fieldnames=['method','metric','value']);w.writeheader();w.writerows(distribution)
fig,axs=plt.subplots(1,2,figsize=(15,5));x=np.arange(6)
for ax,metrics,title in [(axs[0],[('llvm_line_coverage','Line'),('llvm_branch_coverage','Branch'),('llvm_region_coverage','Region'),('llvm_function_coverage','Function')],'LLVM lib coverage'),(axs[1],[('loopvectorize_line_coverage','Line'),('loopvectorize_branch_coverage','Branch')],'LoopVectorize coverage')]:
 width=.8/len(metrics)
 for j,(key,label) in enumerate(metrics):
  vals=[float(data[n][key])*100 for n in names];ax.bar(x-.4+width*(j+.5),vals,width,label=label)
 ax.set_xticks(x,names,rotation=25,ha='right');ax.set_ylabel('Coverage (%)');ax.set_title(title,fontweight='bold');ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True);ax.legend()
save(fig,'coverage')
passes={n:{r['pass']:r for r in rows(n,'pass_activity')} for n in names}
allpasses=set().union(*(set(v) for v in passes.values()))
top=sorted(allpasses,key=lambda k:(-sum(float(passes[n].get(k,{}).get('ir_change_events',0)) for n in names),k))[:15]
matrix=np.array([[float(passes[n].get(k,{}).get('ir_change_frequency',0))*100 for n in names] for k in top])
fig,ax=plt.subplots(figsize=(15,10));im=ax.imshow(matrix,aspect='auto',vmin=0,vmax=100,cmap='YlGnBu')
ax.set_xticks(range(6),[f'{n}\nn={data[n]["pass_measured_valid_programs"]}' for n in names],rotation=35,ha='right',fontsize=10);ax.set_yticks(range(len(top)),top)
ax.set_title('Program-level IR-change frequency: 15 passes with most recorded change events',fontsize=12,pad=16)
for i in range(len(top)):
 for j in range(6):ax.text(j,i,f'{matrix[i,j]:.1f}',ha='center',va='center',fontsize=9,color='white' if matrix[i,j]>55 else 'black')
fig.colorbar(im,ax=ax,label='Measured programs with IR change (%)');save(fig,'pass-behavior')
with (OUT/'pass-behavior-data.csv').open('w') as f:
 w=csv.writer(f);w.writerow(['pass',*names]);w.writerows([[k,*matrix[i]] for i,k in enumerate(top)])
# Adapt the existing single section: use figures for comparisons and tables for exact counts.
t=(SRC/'RESULTS_ANALYSIS.md').read_text()
# Quality: plotted rates, tabulated counts.
t=t.replace('**表 1：生成与质量筛选**','![图 2：语法、UBSan、编译与执行通过率](quality.png)\n\n**表 1：生成与质量筛选计数**')
for label in ['语法通过率','条件 UBSan 通过率','有效程序/成功生成','矩阵编译成功率','矩阵执行成功率']:
 t=re.sub(r'^\| '+re.escape(label)+r' \|.*\n','',t,flags=re.M)
t=t.replace('**表 2：结构规模和多样性**','![图 3：已测有效程序的规模与结构分布](program-structure.png)\n\n图 3 的箱体表示四分位区间，中线为中位数，须线按 1.5 倍四分位距确定，散点为须线外样本；各方法样本数标在横轴。LOC 与 AST 节点数使用对数坐标，函数和循环数使用保留零值的对称对数坐标。\n\n**表 2：结构规模和多样性**')
# Tables 4 and 6 become figures; preserve the other exact-value tables.
t=re.sub(r'\*\*表 4：.*?(?=\npass 轨迹)', '![图 4：LLVM 与 LoopVectorize 源码覆盖率](coverage.png)\n\n',t,flags=re.S)
t=re.sub(r'\*\*表 6：.*?(?=\n\*\*异常发现)', '![图 5：优化 pass 的程序级 IR 改变频率](pass-behavior.png)\n\n图 5 按六方法累计 IR 改变事件总数选取十五个 pass；单元格为对应方法已测程序中至少一次由该 pass 改变 IR 的百分比，横轴给出各方法的测量样本数。\n\n',t,flags=re.S)
t=t.replace('图 2 展示生成','图 6 展示生成').replace('![图 2：六方法的阶段耗时与已知 API 费用]','![图 6：六方法的阶段耗时与已知 API 费用]').replace('综合图 1、图 2 和上述表格','综合图 1—图 6 和上述表格')
# Renumber remaining tables and all references contiguously.
mapping={11:9,10:8,9:7,8:6,7:5,5:4}
t=re.sub(r'表 (11|10|9|8|7|5)(?![0-9])',lambda m:'表 '+str(mapping[int(m.group(1))]),t)
(OUT/'RESULTS_ANALYSIS.md').write_text(t)
readme='''# 六方法结果图表集

[完整结果分析](RESULTS_ANALYSIS.md)

本目录包含统一整理的全部图，每张提供 PNG、PDF、SVG：

1. overview：六方法雷达图。
2. quality：输入与编译执行质量。
3. program-structure：程序规模和结构分布。
4. coverage：LLVM 及 LoopVectorize 覆盖率。
5. pass-behavior：优化 pass 的 IR 改变频率。
6. time-and-cost：阶段耗时与 API 费用。
7. metric-panels：雷达图六项指标的原始值柱状图，供单项查看。

文档以六张图配合九张表分析现有结果。CSV 和 JSON 为引用数据及新增图的绘图数据。所有数据来自既有实验记录。
'''
(OUT/'README.md').write_text(readme)
assert len(re.findall(r'^#',t,re.M))==1
assert t.count('![')==6
for link in re.findall(r'!\[.*?\]\((.*?)\)',t):assert (OUT/link).exists(),link
print('Report:',OUT/'RESULTS_ANALYSIS.md')
print('Figures:',len(list(OUT.glob('*.png'))),'tables:',len(re.findall(r'\*\*表 \d+：',t)))
