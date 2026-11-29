#!/usr/bin/env python3
"""Identify the first LLVM opt-bisect boundary that changes the saved checksum."""
import argparse,copy,re,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import load,save
from pipeline.sandbox import Sandbox
p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=Path('investigations/deepseek-00841'));a=p.parse_args()
m=load(a.out/'original-manifest.json');cfg=copy.deepcopy(m['config']);checks={}
expected=load(a.out/'reference.json')['stdout']
with Sandbox(cfg,a.out/'source') as box:
 def check(n):
  cr=box.run(['/usr/bin/clang','-std=c11','-O2','-mllvm',f'-opt-bisect-limit={n}','/src/test.c','-o','/work/probe'],40)
  rr=box.run(['/work/probe'],10) if cr['exit_code']==0 else None
  checks[str(n)]={'compile':cr,'run':rr};save(a.out/'opt-bisection.json',checks)
  if not rr or rr['exit_code'] or rr['timeout']:raise RuntimeError('Bisection compilation/execution failed')
  return rr['stdout']==expected
 assert check(0)
 cr=box.run(['/usr/bin/clang','-std=c11','-O2','-mllvm','-opt-bisect-limit=-1','/src/test.c','-o','/work/probe'],40)
 save(a.out/'opt-bisect-full.json',cr)
 passes=[int(x) for x in re.findall(r'BISECT: running pass \((\d+)\)',cr['stderr'])]
 low,high=0,max(passes)
 assert not check(high)
 while high-low>1:
  mid=(low+high)//2
  if check(mid):low=mid
  else:high=mid
 check(low);check(high)
 lines=[s for s in cr['stderr'].splitlines() if f'({high})' in s]
 save(a.out/'opt-bisection-summary.json',{'last_matching_limit':low,'first_differing_limit':high,'boundary_pass':lines,'caveat':'binary search assumes monotonicity; boundary verified locally, not proof of sole root cause'})
 print(low,high,lines,flush=True)
 # Obtain pass activity and optimization remarks for auditing.
 trace=box.run(['/usr/bin/clang','-std=c11','-O2','-Xclang','-fdebug-pass-manager','-Rpass=loop-vectorize','-Rpass-missed=loop-vectorize','/src/test.c','-o','/work/probe'],40)
 save(a.out/'pass-trace.json',trace)
