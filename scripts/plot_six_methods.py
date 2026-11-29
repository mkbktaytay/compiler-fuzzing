"""Generate six-method plots and a Chinese results analysis from saved run summaries."""
from pathlib import Path
import csv,json,datetime
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
import numpy as np
ROOT=Path(__file__).resolve().parents[1];out=ROOT/'results/figures/six-methods';out.mkdir(parents=True,exist_ok=True)
runs={'Csmith':'20261127T154200-6ba3ff5e','YARPGen':'20261127T154201-1035044d','Fuzz4All':'20261127T200032-49244d2e','WhiteFox':'20261127T154207-73713746','FeatureFuzz':'20261127T154206-f08e35a3','LegoFuzz':'20261127T154210-caabf8df'}
names=list(runs);colors=['#b54436','#217d86','#4575b4','#4c9853','#db8d24','#9964b0'];data={};failures={}
for n,run in runs.items():
 a=ROOT/'results/runs'/run/'analysis';r=next(csv.DictReader((a/'summary.csv').open()));r['run']=run;r['valid_fraction']=str(float(r['valid_programs'])/float(r['generated']));data[n]=r
 failures[n]=json.loads((a/'failures.json').read_text())
keys=['generated','valid_programs','syntax_valid_rate','ubsan_clean_rate','valid_fraction','unique_ast_ratio_measured_subset','llvm_branch_coverage','llvm_line_coverage','unique_invoked_passes','pass_measured_valid_programs','pass_measurement_complete','coverage_complete','valid_programs_per_end_to_end_min','api_cost_cny','reproducible_miscompilation_cases','total_testing_seconds','measurement_seconds']
with (out/'comparison.csv').open('w') as f:
 w=csv.writer(f);w.writerow(['method','run',*keys]);w.writerows([[n,r['run'],*[r.get(k,'') for k in keys]] for n,r in data.items()])
(out/'source-data.json').write_text(json.dumps(data,indent=2)+'\n')
plt.rcParams.update({'font.size':11,'pdf.fonttype':42,'svg.fonttype':'none','axes.spines.top':False,'axes.spines.right':False})
font=FontProperties(fname='/mnt/c/Windows/Fonts/timesbd.ttf',size=19)
metrics=[('syntax_valid_rate','Syntax acceptance'),('valid_fraction','Common-valid yield'),('unique_ast_ratio_measured_subset','Measured AST diversity'),('llvm_branch_coverage','LLVM branch coverage'),('valid_programs_per_end_to_end_min','End-to-end efficiency'),('reproducible_miscompilation_cases','Reproducible mismatch\ncandidates')]
angles=np.arange(6)*np.pi/3;closed=np.r_[angles,angles[0]];maxima=np.array([max(float(r[k]) for r in data.values()) for k,_ in metrics]);normalized={}
def save(fig,name):
 for ext in ['png','pdf','svg']:fig.savefig(out/(name+'.'+ext),dpi=220,bbox_inches='tight',facecolor='white')
 plt.close(fig)
fig=plt.figure(figsize=(12,10));ax=fig.add_axes([.16,.17,.64,.64],projection='polar');ax.set_theta_offset(np.pi/2);ax.set_theta_direction(-1)
ax.set_xticks(angles,['']*6);ax.set_ylim(0,1.05);ax.set_yticks([.25,.5,.75,1],['']*4);ax.grid(alpha=.25);ax.set_rlabel_position(20)
for i,n in enumerate(names):
 v=np.array([float(data[n][k]) for k,_ in metrics])/np.where(maxima>0,maxima,1);normalized[n]=v.tolist()
 ax.plot(closed,np.r_[v,v[0]],color=colors[i],lw=2,marker='o',ms=4,label=n);ax.fill(closed,np.r_[v,v[0]],color=colors[i],alpha=.025)
for angle,(_,title) in zip(angles,metrics):
 sx=float(np.sin(angle));cy=float(np.cos(angle))
 ax.text(.5+.57*sx,.5+.57*cy,title,transform=ax.transAxes,
         ha='left' if sx>.1 else 'right' if sx<-.1 else 'center',
         va='center',fontproperties=font,clip_on=False)
# Label each spoke's ring intersections in the original metric units.
for j,(angle,(key,_)) in enumerate(zip(angles,metrics)):
 for fraction in [.25,.5,.75,1.0]:
  raw=float(maxima[j])*fraction
  label=f'{raw:.1%}' if j<4 else f'{raw:.3f}/min' if j==4 else f'{raw:g}'
  # Each label sits just inside its ring, with a tangential offset from the spoke.
  offset=(8,0) if j in [0,1,2] else (-8,0)
  ax.annotate(label,xy=(angle,fraction-.025),xytext=offset,textcoords='offset points',
              fontsize=10,ha='left' if j in [0,1,2] else 'right',va='center',
              bbox=dict(fc='white',ec='none',alpha=.82,pad=.6))
ax.legend(loc='upper left',bbox_to_anchor=(1.22,1.15),frameon=False,fontsize=17,handlelength=2)
fig.suptitle('Six-method comparison',y=.97,fontsize=23)
save(fig,'overview')
(out/'radar-normalization.json').write_text(json.dumps({'normalization':'value / six-method axis maximum','axes':[{'metric':k,'maximum':float(v)} for (k,_),v in zip(metrics,maxima)],'values':normalized},indent=2)+'\n')
x=np.arange(6)
fig,axs=plt.subplots(2,3,figsize=(16,9))
for j,(ax,(k,title)) in enumerate(zip(axs.flat,metrics)):
 vals=[float(data[n][k])*(100 if j<4 else 1) for n in names];ax.bar(x,vals,color=colors);ax.set_xticks(x,names,rotation=25,ha='right');ax.set_title(title.replace('\n',' '),fontweight='bold');ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True);ax.margins(y=.25)
 ax.set_ylabel('%' if j<4 else 'Valid programs/min' if j==4 else 'Candidate programs')
 for ii,v in enumerate(vals):ax.annotate(f'{v:.2f}' if j<5 else str(int(v)),(ii,v),xytext=(0,4),textcoords='offset points',ha='center',fontsize=9)
fig.tight_layout();save(fig,'metric-panels')
fig,axs=plt.subplots(1,2,figsize=(13,5));bottom=np.zeros(6)
for key,label,c in [('generation_seconds','Generation (incl. Lego offline)','#4575b4'),('oracle_evaluation_seconds','Oracle','#db8d24'),('measurement_seconds','Measurement','#4c9853')]:
 v=np.array([float(data[n][key])/3600 for n in names]);axs[0].bar(x,v,bottom=bottom,label=label,color=c);bottom+=v
axs[0].set_ylabel('Recorded hours');axs[0].set_title('Recorded phase time; mixed concurrency');axs[0].legend(fontsize=8)
cost=[float(data[n]['api_cost_cny']) if data[n]['api_cost_cny'] else 0 for n in names];axs[1].bar(x,cost,color=colors);axs[1].set_ylabel('Known API cost (CNY)');axs[1].set_title('1,000-attempt run; Lego includes offline cost')
for i,v in enumerate(cost):axs[1].annotate(f'{v:.3f}',(i,v),xytext=(0,4),textcoords='offset points',ha='center')
for ax in axs:ax.set_xticks(x,names,rotation=25,ha='right');ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
fig.tight_layout();save(fig,'time-and-cost')

from write_results_section import write_section
write_section()
print('Saved six-method figures and analysis:',out)
