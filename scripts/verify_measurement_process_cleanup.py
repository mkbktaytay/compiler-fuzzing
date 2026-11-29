#!/usr/bin/env python3
"""Trusted Docker regression: repeated timeouts must not exhaust 64 process slots."""
from pathlib import Path
import json
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import config,save,ROOT
from pipeline.sandbox import Sandbox
from resume_saved_measurements import SAFE_INVOKE

cfg=config();cfg['sandbox']['init']=True
probe='''import json,os,subprocess,sys,time
from pathlib import Path
scope={'Path':Path,'os':os,'subprocess':subprocess}
exec(sys.argv[1],scope)
before=len(list(Path('/proc').glob('[0-9]*')))
for i in range(80):
    result=scope['invoke']([sys.executable,'-c','import subprocess,time;subprocess.Popen(["sleep","60"]);time.sleep(60)'],.1,'/work/cleanup')
    assert result['status']=='TIMEOUT',result
time.sleep(.2)
after=len(list(Path('/proc').glob('[0-9]*')))
assert after<=before+2,(before,after)
print(json.dumps({'timeouts':80,'processes_before':before,'processes_after':after,'pids_limit':64}))
'''
with Sandbox(cfg) as box:
    result=box.run(['python3','-c',probe,SAFE_INVOKE],30)
    assert result['exit_code']==0 and not result['timeout'],result
    report=json.loads(result['stdout'])
save(ROOT/'logs/measurement-process-cleanup-verification.json',{'fixture_only':True,'paid_requests':0,**report})
print('VERIFIED:',report)
