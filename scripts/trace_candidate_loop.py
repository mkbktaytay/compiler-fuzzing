#!/usr/bin/env python3
"""Save before/after LoopVectorize IR and vectorization ablations."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,load,save
from pipeline.sandbox import Sandbox
out=ROOT/'investigations/deepseek-00841';cfg=load(out/'original-manifest.json')['config'];cfg['sandbox']['output_limit_bytes']=8*1024*1024
with Sandbox(cfg,out/'source') as b:
 for label,flags in [('before',['-mllvm','-opt-bisect-limit=230']),('after',['-mllvm','-opt-bisect-limit=231'])]:
  r=b.run(['/usr/bin/clang','-std=c11','-O2',*flags,'-S','-emit-llvm','/src/test.c','-o','/work/'+label+'.ll'],40)
  save(out/(label+'-ir-process.json'),r)
 b.copy_out('/work',out/'ir')
 result={}
 for label,flags in [('nounroll',['-fno-unroll-loops']),('forcewidth1',['-mllvm','-force-vector-width=1']),('forcewidth4',['-mllvm','-force-vector-width=4']),('novectorize',['-fno-vectorize'])]:
  cr=b.run(['/usr/bin/clang','-O2','-std=c11',*flags,'/src/test.c','-o','/work/check'],40)
  rr=b.run(['/work/check'],10) if cr['exit_code']==0 else None
  result[label]={'compile':cr,'run':rr};print(label,rr['stdout'] if rr else cr['stderr'],flush=True)
 save(out/'loop-ablation.json',result)
