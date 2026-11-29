#!/usr/bin/env python3
"""No API: check C23 capabilities and replay an unchanged historical regression."""
import argparse
import copy
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,config,load,save,inventory
from pipeline.sandbox import Sandbox,InfrastructureError
from pipeline.fuzz4all_environment import check
from pipeline.validator import syntax_check

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--record',type=Path)
    args=p.parse_args();cfg=config();cfg['measurement']['enabled']=False
    report={'fixture_only':True,'paid_requests':0,'image':cfg['sandbox']['image']}
    for kind,image in (('oracle',cfg['sandbox']['image']),('measurement',cfg['measurement']['image'])):
        current=copy.deepcopy(cfg);current['sandbox']['image']=image
        with Sandbox(current) as box:report[kind]=check(current,box)
    # Prove the new preflight rejects the old environment before API use.
    old=copy.deepcopy(cfg);old['sandbox']['image']='compiler-fuzzing:v1'
    old['compilers']['gcc']['path']='/usr/bin/gcc'
    old['generators']['fuzz4all']['target']='/usr/bin/gcc'
    try:
        with Sandbox(old) as box:check(old,box)
    except InfrastructureError as exc:report['old_environment']={'status':'CORRECTLY_REJECTED','reason':str(exc)}
    else:raise AssertionError('The old missing-header environment was not rejected')
    if args.record:
        g=load(args.record)['generation'];before=inventory(g['source_dir'])
        assert before==g['file_hashes']
        with Sandbox(cfg,g['source_dir']) as box:
            syntax=syntax_check(cfg,g,box)
        assert all(row['status']=='SUCCESS' for row in syntax.values()),syntax
        assert inventory(g['source_dir'])==before
        report['unchanged_historical_source']={'record':str(args.record.resolve()),'file_hashes':before,'syntax':syntax}
    save(ROOT/'logs/fuzz4all-c23-verification.json',report)
    print('VERIFIED: C23 oracle + measurement, fail-fast old environment, historical source unchanged',flush=True)

if __name__=='__main__':main()
