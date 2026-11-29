#!/usr/bin/env python3
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,load,save
from pipeline.sandbox import Sandbox
out=ROOT/'investigations/deepseek-00841';cfg=load(out/'original-manifest.json')['config'];rows={}
with Sandbox(cfg,out/'ir') as b:
 for name in ('before','after'):
  cr=b.run(['/usr/bin/clang','-O0','-Wno-override-module','/src/'+name+'.ll','-o','/work/probe'],30)
  rr=b.run(['/work/probe'],10) if cr['exit_code']==0 else None
  rows[name]={'compile':cr,'run':rr};print(name,rr['stdout'] if rr else cr['stderr'],flush=True)
 save(out/'optimized-ir-execution.json',rows)
