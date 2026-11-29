#!/usr/bin/env python3
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import config, ROOT, save
from pipeline.sandbox import Sandbox
from run_experiment import environment
cfg=config(); result=environment(cfg)
with Sandbox(cfg) as box:
 for tool in ('csmith','yarpgen'):
  spec=cfg['generators'][tool]
  r=box.run([spec['executable'],'--version'],10)
  if r['exit_code']!=0:raise RuntimeError(tool+' executable failed')
  result[tool]=r['stdout']+r['stderr']
  check=box.run(['sha256sum',spec['executable']],10)
  result[tool+'_sha256']=check['stdout']
save(ROOT/'logs/environment.json',result)
print('Isolation, compiler versions and generators verified: logs/environment.json')
