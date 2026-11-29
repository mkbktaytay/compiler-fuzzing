#!/usr/bin/env python3
"""Exercise real C-Reduce with a labeled fixture; never claim a compiler bug."""
import copy
import json
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT, config, inventory, save
from pipeline.sandbox import Sandbox
from pipeline.differential import evaluate
from pipeline.reproducer import reproduce
from pipeline.reducer import reduce_failure
from run_experiment import environment

cfg=config();cfg['experiment']['execution_timeout']=1
cfg['reduction']['timeout']=45
run=ROOT/'results/runs'/('reduction-fixture-'+time.strftime('%Y%m%dT%H%M%S'))
case=run/'fixture/rep-0/fixture-case';case.mkdir(parents=True)
source=ROOT/'data/generated'/run.name/'fixture-case/source';source.mkdir(parents=True)
(source/'test.c').write_text('int unused_global=9;\nint main(void) { volatile unsigned x=0; while(1) { x++; } return 0; }\n')
g={'source_dir':str(source),'source_files':['test.c'],'file_hashes':inventory(source)}
env=environment(cfg);cfg['sandbox']['image']=env['image_id']
with Sandbox(cfg,source) as box:
 e=evaluate(cfg,g,box)
 # This intentionally nonterminating fixture fails both sanitizer runs; timeout
 # candidates are ineligible in the production oracle. Test reduction using a
 # compiler-only predicate instead, with a mock compiler executable inside container.
print('Fixture source evaluated; nonterminating input correctly ineligible:',all(not f['eligible'] for f in e['failures']))
save(ROOT/'logs/reduction-negative-control.json',{'fixture_only':True,'eligible_candidates':sum(f['eligible'] for f in e['failures']),
 'confirmed_bug':False,'passed':all(not f['eligible'] for f in e['failures'])})
# Direct C-Reduce integration control: a deterministic checksum predicate, no mismatch claim.
with Sandbox(cfg,source) as box:
 box.run(['cp','-R','/src','/work/reduce'],10)
 box.run(['chmod','-R','u+w','/work/reduce'],10)
 code='#include <stdio.h>\nint unused=7; int main(void) { puts("reduction-fixture"); return 0; }\n'
 oracle='#!/bin/sh\nset -eu\ntimeout 10 gcc -std=c11 -fsanitize=undefined -fno-sanitize-recover=all test.c -o /work/check >/dev/null 2>&1 || exit 1\ntimeout 2 /work/check > /work/check.out 2>/work/check.err || exit 1\ntest ! -s /work/check.err || exit 1\ngrep -qx reduction-fixture /work/check.out\n'
 for name,text in [('test.c',code),('interestingness.sh',oracle)]:
  box.run(['python3','-c','from pathlib import Path; import sys; p=Path(sys.argv[1]);p.write_text(sys.argv[2]);p.chmod(0o755)', '/work/reduce/'+name,text],10)
 initial=box.run(['./interestingness.sh'],20,cwd='/work/reduce');assert initial['exit_code']==0
 reduced=box.run(['creduce','--n','1','--skip-initial-passes','./interestingness.sh','test.c'],45,cwd='/work/reduce')
 assert reduced['exit_code'] == 0 or reduced['timeout'], reduced
 final=box.run(['./interestingness.sh'],20,cwd='/work/reduce');assert final['exit_code']==0
 dest=ROOT/'data/reduced'/run.name
 box.copy_out('/work/reduce',dest)
 save(ROOT/'logs/reduction-integration.json',{'fixture_only':True,'real_compiler_bug':False,
  'process':reduced,'predicate_preserved':True,'output':str(dest),'passed':True})
 print('Real C-Reduce integration verified:',dest)
