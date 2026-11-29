#!/usr/bin/env python3
"""Full reducer adapter verification with an intentionally altered compiler wrapper.

This is a controlled infrastructure fixture, never evidence of a compiler bug.
"""
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,config,inventory,save
from pipeline.sandbox import Sandbox
from pipeline.differential import evaluate
from pipeline.reproducer import reproduce
from pipeline.reducer import reduce_failure
from run_experiment import environment

cfg=config();cfg['reduction']['timeout']=40
wrapper=ROOT/'third_party/fixture-gcc.sh'
wrapper.write_text('#!/bin/sh\nfor arg in "$@"; do\n if [ "$arg" = "-O2" ]; then exec gcc -DFIXTURE_VALUE=1 "$@"; fi\ndone\nexec gcc -DFIXTURE_VALUE=0 "$@"\n')
wrapper.chmod(0o755)
cfg['compilers']['gcc']['path']='/tools/fixture-gcc.sh'
run=ROOT/'results/runs'/('reducer-fixture-'+time.strftime('%Y%m%dT%H%M%S'))
case=run/'fixture/rep-0/fixture-case';case.mkdir(parents=True)
src=ROOT/'data/generated'/run.name/'source';src.mkdir(parents=True)
(src/'test.c').write_text('#include <stdio.h>\n#ifndef FIXTURE_VALUE\n#define FIXTURE_VALUE 0\n#endif\nint unused=42;\nint main(void) { printf("%d\\n",FIXTURE_VALUE); return 0; }\n')
g={'source_dir':str(src),'source_files':['test.c'],'file_hashes':inventory(src)}
env=environment(cfg);cfg['sandbox']['image']=env['image_id']
save(run/'manifest.json',{'fixture_only':True,'config':cfg,**env})
with Sandbox(cfg,src) as box:
 evaluation=evaluate(cfg,g,box)
 evaluation=reproduce(cfg,g,evaluation,case,box)
record={'generation':g,'evaluation':evaluation}
save(case/'record.json',record)
idx=next(i for i,f in enumerate(evaluation['failures']) if f.get('reproducible') and f['type']=='MISMATCH')
result=reduce_failure(case/'record.json',idx,ROOT/'data/reduced'/run.name)
assert result['process']['exit_code'] == 0 or result['process']['timeout'], result['process']
assert result['failure_preserved']
save(ROOT/'logs/reducer-adapter-verification.json',{'fixture_only':True,'real_compiler_bug':False,
 'passed':True,'failure_preserved':True,'original_loc':result['original_loc'],'reduced_loc':result['reduced_loc'],
 'reduction_timeout':result['process']['timeout'],'result':str(ROOT/'data/reduced'/run.name/'reduction.json')})
print('Full C-Reduce adapter verified; fixture only, predicate preserved:',result['failure_preserved'])
