"""Plot saved four-method results only; no experiments or API requests."""
from pathlib import Path
import csv,json
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
ROOT=Path(__file__).resolve().parents[1];out=ROOT/'results/figures/four-methods';out.mkdir(parents=True,exist_ok=True)
runs={'Fuzz4All':'20261127T200032-49244d2e','WhiteFox':'20261127T154207-73713746','FeatureFuzz':'20261127T154206-f08e35a3','LegoFuzz':'20261127T154210-caabf8df'}
names=['Csmith','YARPGen',*runs];data={}
for name,run in runs.items():
 a=ROOT/'results/runs'/run/'analysis';row=next(csv.DictReader((a/'summary.csv').open()));row['run']=run
 row['valid_fraction']=str(float(row['valid_programs'])/float(row['generated']))
 data[name]=row
(out/'source-data.json').write_text(json.dumps(data,indent=2)+'\n')
keys=['generated','valid_programs','syntax_valid_rate','ubsan_clean_rate','valid_fraction','unique_ast_ratio','llvm_branch_coverage','llvm_line_coverage','unique_invoked_passes','pass_measurement_complete','valid_programs_per_end_to_end_min','api_cost_cny','reproducible_miscompilation_cases']
with (out/'comparison.csv').open('w') as f:
 w=csv.writer(f);w.writerow(['method','run',*keys])
 for n in names:w.writerow([n,data.get(n,{}).get('run',''),*[data.get(n,{}).get(k,'') for k in keys]])
plt.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'pdf.fonttype':42,'svg.fonttype':'none'})
x=np.arange(6);colors=['#b8b8b8','#b8b8b8','#4575b4','#66a96b','#df9741','#a16ab5']
def setup(ax,title,ylabel):
 ax.set_title(title,loc='left',fontweight='bold');ax.set_ylabel(ylabel);ax.set_xticks(x,names,rotation=25,ha='right');ax.set_xlim(-.6,5.6);ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
 for i in [0,1]:ax.text(i,.025,'Pending',transform=ax.get_xaxis_transform(),ha='center',color='#777',fontsize=8,rotation=90)
def bars(ax,key,scale=1):
 v=[float(data[n][key])*scale if n in data else np.nan for n in names];ax.bar(x,v,color=colors,width=.65)
 for i,z in enumerate(v):
  if np.isfinite(z):ax.annotate(f'{z:.2f}' if z%1 else str(int(z)),(i,z),xytext=(0,4),textcoords='offset points',ha='center',fontsize=8)
 ax.margins(y=.2)
def save(fig,name):
 fig.tight_layout()
 for ext in ['png','pdf','svg']:fig.savefig(out/(name+'.'+ext),dpi=200,bbox_inches='tight')
 plt.close(fig)
metrics=[('syntax_valid_rate','Syntax acceptance'),('valid_fraction','Common-valid yield'),('unique_ast_ratio','AST diversity'),('llvm_branch_coverage','LLVM branch coverage'),('valid_programs_per_end_to_end_min','End-to-end efficiency'),('reproducible_miscompilation_cases','Reproducible mismatch\ncandidates')]
angles=np.linspace(0,2*np.pi,len(metrics),endpoint=False)
closed=np.r_[angles,angles[0]]
maxima=np.array([max(float(data[n][key]) for n in runs) for key,_ in metrics])
fig,ax=plt.subplots(figsize=(12,10),subplot_kw={'projection':'polar'})
ax.set_theta_offset(np.pi/2);ax.set_theta_direction(-1)
from matplotlib.font_manager import FontProperties
metric_font=FontProperties(fname='/mnt/c/Windows/Fonts/timesbd.ttf',size=18)
ax.set_xticks(angles,['']*len(metrics))
for angle,(_,label) in zip(angles,metrics):
 sx=float(np.sin(angle));cy=float(np.cos(angle))
 ax.text(.5+.68*sx,.5+.68*cy,label,transform=ax.transAxes,
         ha='left' if sx>.1 else 'right' if sx<-.1 else 'center',
         va='center',fontproperties=metric_font,clip_on=False)

ax.set_ylim(0,1.05);ax.set_yticks([.25,.5,.75,1.0],['0.25','0.50','0.75','1.00']);ax.set_rlabel_position(20)
ax.grid(alpha=.3)
normalized={}
for i,n in enumerate(runs):
 values=np.array([float(data[n][key]) for key,_ in metrics])/np.where(maxima>0,maxima,1)
 normalized[n]=values.tolist()
 ax.plot(closed,np.r_[values,values[0]],label=n,color=colors[i+2],linewidth=2,marker='o',markersize=4)
 ax.fill(closed,np.r_[values,values[0]],color=colors[i+2],alpha=.065)
 # Offset nearby vertices so every method's original value remains readable.
 offsets=[[(28,-4),(28,-2),(-28,2),(28,9)],
          [(8,-14),(8,0),(-10,0),(8,12)],
          [(18,-5),(12,30),(-35,18),(12,-18)],
          [(28,0),(-30,8),(28,-6),(-30,-10)],
          [(-28,28),(-28,8),(-12,0),(-14,-20)],
          [(-10,9),(-24,16),(-12,6),(-24,-16)]]
 for j,(key,_) in enumerate(metrics):
  raw=float(data[n][key])
  label=f'{raw:.2%}' if j<4 else f'{raw:.3f}/min' if j==4 else str(int(raw))
  dx,dy=offsets[j][i]
  ax.annotate(label,xy=(angles[j],values[j]),xytext=(dx,dy),textcoords='offset points',
              ha='left' if dx>0 else 'right',va='center',fontsize=9,color=colors[i+2],
              bbox=dict(boxstyle='round,pad=0.15',fc='white',ec='none',alpha=.88),
              arrowprops=dict(arrowstyle='-',color=colors[i+2],lw=.6))
from matplotlib.lines import Line2D
handles,labels=ax.get_legend_handles_labels()
handles.extend([Line2D([],[],color='none'),Line2D([],[],color='none')]);labels.extend(['Csmith: pending','YARPGen: pending'])
ax.legend(handles,labels,loc='upper left',bbox_to_anchor=(1.49,1.14),frameon=False)
fig.suptitle('Four-method comparison',fontsize=16,y=.99)
fig.text(.5,.025,'Vertex labels show original values; radial scale = value / maximum among completed methods.\nMissing methods are not plotted. Candidates are not confirmed bugs; single run per method.',ha='center',fontsize=9)
fig.subplots_adjust(top=.79,bottom=.21,right=.68,left=.16)
for ext in ['png','pdf','svg']:fig.savefig(out/('overview.'+ext),dpi=200,bbox_inches='tight')
plt.close(fig)
(out/'radar-normalization.json').write_text(json.dumps({'normalization':'value / per-axis maximum among four completed methods','axes':[{'metric':k,'label':l,'maximum':float(v)} for (k,l),v in zip(metrics,maxima)],'normalized_values':normalized,'pending_methods':['Csmith','YARPGen']},indent=2)+'\n')
fig,axs=plt.subplots(1,2,figsize=(12,4.5))
setup(axs[0],'Conditional UBSan acceptance','% of syntax-valid inputs');bars(axs[0],'ubsan_clean_rate',100)
setup(axs[1],'Known API cost for each 1,000-program run','CNY');bars(axs[1],'api_cost_cny')
fig.suptitle('UBSan silence is not proof of defined semantics; LegoFuzz cost includes recorded offline generation',fontsize=10)
save(fig,'quality-and-cost')
fig,ax=plt.subplots(figsize=(10,5));setup(ax,'Recorded time by phase','Hours');bottom=np.zeros(6)
for key,label,c in [('generation_seconds','Generation (includes Lego offline)','#4575b4'),('oracle_evaluation_seconds','Oracle evaluation','#df9741'),('measurement_seconds','Metric measurement','#66a96b')]:
 v=np.array([float(data[n][key])/3600 if n in data else np.nan for n in names]);ax.bar(x,v,bottom=bottom,label=label,color=c);bottom+=np.nan_to_num(v)
ax.legend(fontsize=8);save(fig,'time-breakdown')
notes='''# 四方法结果：可用图表与数据限制

已生成 overview（六指标雷达图，各轴除以四个已完成方法的该指标最大值）、quality-and-cost（2 个面板）、time-breakdown（阶段耗时）三组图，提供 PNG、PDF、SVG。comparison.csv 包含六方法位置，Csmith/YARPGen 单元格留空；图中标为 Pending，绝不按 0 处理。source-data.json 保存本次引用的汇总值及来源 Run。

## 可以画的图

| 图 | 当前用途与口径 |
|---|---|
| 语法通过率 | 语法通过数 / 生成程序数 |
| 共同有效程序比例 | valid_programs / generated；共同有效是本项目筛选口径，不是语义正确的证明 |
| UBSan 通过率 | 分母为语法通过程序，不能与共同有效率混为一谈 |
| AST 多样性 | 唯一 AST / 有效程序；各方法有效样本数不同 |
| LLVM 分支与行覆盖 | 同一工具链、LLVM lib 范围；当前是各自有效输入的累计覆盖，未控制有效样本数 |
| 端到端效率 | 已记录生成、Oracle、指标计算耗时下的有效程序/分钟 |
| 候选发现数 | 可重复误编译候选程序数，不是确认 Bug 数或独立根因数 |
| API 费用 | 每组 1000 程序已知费用；LegoFuzz 包含本次记录的离线费用，不能代表相同语料规模的普遍成本 |
| 阶段耗时 | 已记录生成、Oracle、指标计算时间；LegoFuzz 离线时间已包括在生成时间，不重复叠加 |

## 当前汇总

| 方法 | 生成 | 有效 | 语法率 | 条件 UBSan 率 | AST 唯一比例 | LLVM 分支覆盖 | 有效程序/分钟 | 可重复误编译候选 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
'''
for n in names:
 if n not in data:notes+=f'| {n} | — | — | — | — | — | — | — | — |\n';continue
 r=data[n];notes+=f"| {n} | {r['generated']} | {r['valid_programs']} | {float(r['syntax_valid_rate']):.1%} | {float(r['ubsan_clean_rate']):.1%} | {float(r['unique_ast_ratio']):.1%} | {float(r['llvm_branch_coverage']):.2%} | {float(r['valid_programs_per_end_to_end_min']):.3f} | {r['reproducible_miscompilation_cases']} |\n"
notes+='''
## 目前不宜直接画或宣称的内容

- 四组各只有一次重复，没有可信的跨运行误差条、显著性或稳定排名；不从单次结果捏造置信区间。
- FeatureFuzz 的 pass 测量只完成 182/184 个有效程序；其 83 个已观测 pass 是下界，不能当作完整结果。另三组也观测到 83 个 pass，单独比较 pass 总数区分度很小。因此没有把该指标画成完整六方法排名。
- 未绘制覆盖增长随时间变化、time-to-first-bug 或等样本量覆盖曲线：现有汇总表不能提供这些曲线，不能插值假造。
- 不把原始差异条目计为独立 Bug。FeatureFuzz 另有 1 个可重复编译器崩溃候选与 1 个运行错误候选；WhiteFox 没有合格可重复候选，LegoFuzz 没有差异候选。
- Fuzz4All 使用修复后重跑的 20261127T200032-49244d2e，排除旧的全部语法失败 Run。
- 当前结果只能作描述性比较；覆盖率和唯一结构数都受有效样本量及程序规模影响。尚未完成的两方法不参与排名。

## 来源

'''
for n,r in data.items():notes+=f"- {n}: ../../runs/{r['run']}/analysis/summary.csv\n"
(out/'README.md').write_text(notes)
print(out)
