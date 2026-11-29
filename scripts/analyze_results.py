#!/usr/bin/env python3
"""Export raw attempts, execution matrices, candidate groups, and RQ1-RQ3 metrics."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pandas as pd
from pipeline.common import ROOT, load, save, digest

def ratio(a,b):
    return a/b if b else None

def analyze(run, output=None):
    run=Path(run).resolve(); m=load(run/'manifest.json')
    output=Path(output or run/'analysis');output.mkdir(parents=True,exist_ok=True)
    gen_rows=[];exec_rows=[];fail_rows=[];summary=[]
    for group in m['groups']:
        for rep in range(m['repetitions']):
            directory=run/group/f'rep-{rep}'
            records=[load(p) for p in sorted(directory.glob('*/record.json'))]
            valid=syntax=clean=successful=api_errors=0
            generation_seconds=evaluation_seconds=known_cost=0.;cost_known=True
            candidates=raw_mismatches=reproducible=0
            for r in records:
                g=r['generation'];e=r.get('evaluation',{})
                successful+=g['status']=='GENERATED';api_errors+=g['status']=='API_ERROR'
                syntax+=e.get('syntax_valid',False);clean+=e.get('sanitizer_clean',False);valid+=e.get('valid',False)
                generation_seconds+=g['generation_seconds'];evaluation_seconds+=r.get('evaluation_seconds',0)
                if group in ('llm','fuzz4all','whitefox','featurefuzz','legofuzz'):
                    known_cost+=g.get('known_api_cost_cny',0)
                    cost_known &= g.get('api_cost_cny') is not None
                usages=g.get('usage',[])
                input_tokens=sum(u.get('prompt_tokens',u.get('input_tokens',0)) or 0 for u in usages if u)
                output_tokens=sum(u.get('completion_tokens',u.get('output_tokens',0)) or 0 for u in usages if u)
                gen_rows.append({'case_id':r['case_id'],'generator':group,'repetition':rep,'seed':r['seed'],
                    'status':g['status'],'evaluation_status':r.get('status'),
                    'resource_reason':r.get('resource_reason',g.get('resource_reason')),'source_hash':g.get('source_hash'),'model':g.get('model'),
                    'source_bytes':g.get('source_bytes'),'source_loc':g.get('source_loc'),
                    'generation_seconds':g['generation_seconds'],'api_requests':g.get('api_requests'),
                    'input_tokens':input_tokens if group in ('llm','fuzz4all','whitefox','featurefuzz','legofuzz') else None,'output_tokens':output_tokens if group in ('llm','fuzz4all','whitefox','featurefuzz','legofuzz') else None,
                    'api_cost_cny':g.get('api_cost_cny'),'syntax_valid':e.get('syntax_valid'),
                    'gcc_syntax_status':e.get('syntax',{}).get('gcc',{}).get('status'),
                    'clang_syntax_status':e.get('syntax',{}).get('clang',{}).get('status'),
                    'gcc_ubsan_status':e.get('sanitizer',{}).get('gcc',{}).get('status'),
                    'clang_ubsan_status':e.get('sanitizer',{}).get('clang',{}).get('status'),
                    'valid':e.get('valid'),'record':str(directory/r['case_id']/'record.json')})
                for key,item in e.get('matrix',{}).items():
                    cr=item.get('compile') or {};rr=item.get('run') or {}
                    exec_rows.append({'case_id':r['case_id'],'generator':group,'repetition':rep,
                        'compiler':item['compiler'],'compiler_version':m['compiler_versions'][item['compiler']],
                        'optimization':item['optimization'],'compile_status':item['compile_status'],
                        'runtime_status':item['runtime_status'],'compile_seconds':cr.get('seconds'),
                        'execution_seconds':rr.get('seconds'),'cpu_seconds':cr.get('cpu_seconds',0)+rr.get('cpu_seconds',0),
                        'stdout_hash':digest(rr['stdout']) if 'stdout' in rr else None})
                for idx,f in enumerate(e.get('failures',[])):
                    candidates+=1;raw_mismatches+=f['type']=='MISMATCH';reproducible+=f.get('reproducible',False)
                    fail_rows.append({'case_id':r['case_id'],'generator':group,'repetition':rep,'candidate_index':idx,
                        'failure_type':f['type'],'configurations':json.dumps(f['configurations']),
                        'eligible':f['eligible'],'status':f['status'],'reproducible':f.get('reproducible',False),
                        'confirmed_bug':False,'failure_group':f.get('failure_group'),'signature':f['signature']})
            selected=[f for f in fail_rows if f['generator']==group and f['repetition']==rep]
            failure_cases={f['case_id'] for f in selected if f['reproducible']}
            valid_ids={r['case_id'] for r in records if r.get('evaluation',{}).get('valid')}
            offline_path=directory/'offline/summary.json'
            offline=load(offline_path) if offline_path.exists() else None
            if group=='legofuzz' and offline:
                generation_seconds+=offline['seconds'];known_cost=offline['known_api_cost_cny'];cost_known=offline['api_cost_cny'] is not None
            api_cost=known_cost if group in ('llm','fuzz4all','whitefox','featurefuzz','legofuzz') and cost_known else None
            summary.append({'generator':group,'repetition':rep,'pilot':m['pilot'],'budget_mode':m['mode'],
                'attempts':len(records),'generated':successful,'syntax_valid':syntax,'sanitizer_clean':clean,'valid_programs':valid,
                'syntax_acceptance_rate':ratio(syntax,successful),'sanitizer_clean_rate':ratio(clean,syntax),
                'generation_seconds':generation_seconds,'evaluation_seconds':evaluation_seconds,
                'generation_throughput_per_min':ratio(successful,generation_seconds/60),
                'valid_programs_per_generation_min':ratio(valid,generation_seconds/60),
                'valid_programs_per_end_to_end_min':ratio(valid,(generation_seconds+evaluation_seconds)/60),
                'resource_limited_cases':sum(r.get('status')=='RESOURCE_LIMIT' or r['generation']['status']=='RESOURCE_LIMIT' for r in records),
                'api_errors':api_errors,'api_cost_cny':api_cost,'known_api_cost_cny':known_cost if group in ('llm','fuzz4all','whitefox','featurefuzz','legofuzz') else None,
                'api_cost_per_valid_program_cny':ratio(api_cost,valid) if api_cost is not None else None,
                'raw_candidates':candidates,'raw_mismatches':raw_mismatches,
                'compiler_crash_observations':sum(f['failure_type']=='COMPILER_CRASH' for f in selected),
                'compiler_timeout_observations':sum(f['failure_type']=='COMPILE_TIMEOUT' for f in selected),
                'ubsan_filtered_candidates':sum(f['status']=='UB_SUSPECTED' for f in selected),
                'reproducible_observations':reproducible,'reproducible_failure_cases':len(failure_cases),
                'heuristic_groups':len({f['failure_group'] for f in selected if f['reproducible']}),
                'failure_yield_per_attempt':ratio(len(failure_cases),len(records)),
                'failure_yield_per_generated':ratio(len(failure_cases),successful),
                'valid_input_failure_yield':ratio(len(failure_cases & valid_ids),valid),
                'failures_per_cny':ratio(len(failure_cases),api_cost) if api_cost is not None else None,
                'confirmed_bugs':None,'coverage':None,'manual_review_seconds':None})
    from pipeline.evaluation_metrics import enrich
    enrich(run, m, summary, output)
    frames={'generation':gen_rows,'execution':exec_rows,'failures':fail_rows,'summary':summary}
    for name, rows in frames.items():
        pd.DataFrame(rows).to_csv(output/(name+'.csv'),index=False)
        save(output/(name+'.json'),rows)
    table = pd.DataFrame(summary)
    numeric = ['syntax_acceptance_rate','sanitizer_clean_rate','valid_programs',
               'valid_programs_per_generation_min','valid_programs_per_end_to_end_min',
               'api_cost_cny','reproducible_failure_cases','failure_yield_per_attempt']
    if not table.empty:
        for column in numeric:
            table[column] = pd.to_numeric(table[column], errors='coerce')
        table.groupby('generator')[numeric].agg(['count','mean','std']).to_csv(output/'aggregate.csv')
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        plot = table.groupby('generator')[['syntax_acceptance_rate','sanitizer_clean_rate']].mean()
        ax = plot.plot.bar(rot=0, ylim=(0,1), ylabel='Fraction', figsize=(6,4))
        if m.get('fixture_only'):
            ax.set_title('Fixture verification only — not research observations')
        ax.figure.tight_layout(); ax.figure.savefig(output/'acceptance.png', dpi=200)
        ax.figure.savefig(output/'acceptance.pdf'); plt.close(ax.figure)
        plot = table.groupby('generator')[['valid_programs_per_generation_min','valid_programs_per_end_to_end_min']].mean()
        ax = plot.plot.bar(rot=0, ylabel='Screened-valid programs / minute', figsize=(6,4))
        if m.get('fixture_only'):
            ax.set_title('Fixture verification only — not research observations')
        ax.figure.tight_layout(); ax.figure.savefig(output/'throughput.png', dpi=200)
        ax.figure.savefig(output/'throughput.pdf'); plt.close(ax.figure)
    ledger=run/'api-requests.jsonl'
    if ledger.exists():
        requests=[json.loads(line) for line in ledger.read_text().splitlines()]
        save(output/'api-summary.json',{'model':m['api_model'],'pricing':m['pricing_cny_per_million'],
            'requests':len(requests),'successful_requests':sum(r['status']=='SUCCESS' for r in requests),
            'success_rate':ratio(sum(r['status']=='SUCCESS' for r in requests),len(requests)),
            'known_cost_cny':sum(r.get('cost_cny') or 0 for r in requests),
            'unknown_cost_requests':sum(r.get('cost_cny') is None for r in requests),
            'input_tokens':sum((r.get('usage') or {}).get('prompt_tokens',(r.get('usage') or {}).get('input_tokens',0)) or 0 for r in requests),
            'output_tokens':sum((r.get('usage') or {}).get('completion_tokens',(r.get('usage') or {}).get('output_tokens',0)) or 0 for r in requests),
            'usage': [r.get('usage') for r in requests]})
    reductions=[]
    for path in (ROOT/'data/reduced').rglob('reduction.json'):
        d=load(path)
        if str(run) in d.get('original_record',''):
            reductions.append({k:d.get(k) for k in ('original_record','original_loc','reduced_loc','reduction_ratio','seconds','failure_preserved')})
    pd.DataFrame(reductions).to_csv(output/'reductions.csv',index=False)
    save(output/'reductions.json',reductions)
    columns=['generator','generated','syntax_valid_rate','ubsan_clean_rate','unique_ast_ratio','unique_invoked_passes','llvm_branch_coverage','reproducible_miscompilation_cases','valid_programs_per_end_to_end_min']
    print(pd.DataFrame(summary)[columns].to_string(index=False))
    print('FIVE-DIMENSION METRICS:',output)
    return frames

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',required=True);p.add_argument('--out')
    a=p.parse_args();analyze(a.run,a.out)
