#!/usr/bin/env python3
"""Isolated real-toolchain check: pause, resume, shard merge and final export. No API."""
import copy
import datetime
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,load,save,digest
from pipeline.sandbox import Sandbox
from pipeline.differential import evaluate
from generators.base import finish
from resume_measurements_parallel import run_parallel

root=ROOT/'logs'/('parallel-measurement-fixture-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S'))
m=copy.deepcopy(load(ROOT/'results/runs/20261127T154200-6ba3ff5e/manifest.json'))
m.update(groups=['csmith'],repetitions=1,attempts=4,pilot=True,fixture_only=True,study='parallel-recovery-fixture')
m['config']['measurement']['optimizations']=['O2']
save(root/'manifest.json',m);save(root/'generation-completed.json',{'fixture_only':True})
record_hashes={}
for index in range(4):
    case=f'csmith-r0-{index:05d}';out=root/'sources'/case;source=out/'source';source.mkdir(parents=True)
    code='#include <stdio.h>\nint main(void){unsigned x='+str(index+1)+'u;for(unsigned i=0;i<12;i++)x=(x*3u+i)^7u;printf("%u\\n",x);return 0;}\n'
    (source/'test.c').write_text(code)
    g=finish(out,'csmith',index,time.monotonic(),{'status':'GENERATED','api_requests':0,'api_cost_cny':None})
    with Sandbox(m['config'],source) as box:result=evaluate(m['config'],g,box)
    assert result['valid'],result
    record=root/'csmith/rep-0'/case/'record.json'
    save(record,{'case_id':case,'generator':'csmith','repetition':0,'seed':index,'generation':g,
                 'evaluation':result,'evaluation_seconds':0,'status':'VALID'})
    record_hashes[str(record)]=digest(record.read_bytes())

first=run_parallel(root,workers=2,max_new_cases=1)
assert first=={'committed':1,'remaining':3},first
metric=root/'metrics/csmith/rep-0/csmith-r0-00000.json';metric_hash=digest(metric.read_bytes())
assert not (root/'completed.json').exists()
second=run_parallel(root,workers=2)
assert second=={'committed':4,'remaining':0},second
assert digest(metric.read_bytes())==metric_hash,'A committed candidate was measured again'
for name,expected in record_hashes.items():assert digest(Path(name).read_bytes())==expected
coverage=load(root/'metrics/csmith/rep-0/coverage/coverage.json')
assert coverage['complete'] and coverage['summary']['branch_covered']>0
merge=load(root/'metrics/parallel-recovery/csmith/rep-0/merge.json')
assert len(merge['inputs'])==2 and len(set(merge['inputs']))==2,merge
lines=(root/'metrics/operations.jsonl').read_text().splitlines()
import json
ops=[json.loads(line) for line in lines]
assert sum(x['case_id']=='csmith-r0-00000' and x['phase']=='ast' for x in ops)==1
save(ROOT/'logs/parallel-measurement-recovery-verification.json',{
    'fixture_only':True,'paid_requests':0,'run':str(root),'workers':2,'api_generated_programs':0,'trusted_fixture_programs':4,
    'measurement_candidates':4,'paused_after':1,'resumed_without_repeating_committed_case':True,
    'original_records_unchanged':True,'merged_worker_profiles':len(merge['inputs']),
    'coverage':coverage['summary'],'completed':(root/'completed.json').exists()})
print('VERIFIED: parallel pause/resume, disjoint shard merge, original records unchanged, final coverage and analysis',root,flush=True)
