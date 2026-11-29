"""Five dimensions, explicit denominators; no weighted score or inferred confirmed bugs."""
import collections
import json
import re
import statistics
from pathlib import Path
from .common import load,save,digest
from .exploration import sha
from .coverage import complementarity

DEFINITIONS={
 'syntax_valid_rate':'both GCC and Clang syntax checks succeed / generated programs',
 'ubsan_clean_rate':'both dynamic UBSan screens clean / syntax-valid programs; not a proof of UB freedom',
 'semantic_valid_rate':'not automatically proved; null unless an independent semantic review is provided',
 'compilation_success_rate':'successful matrix compilations / attempted matrix compilations (NOT_RUN excluded)',
 'executable_rate':'successful matrix executions / successfully compiled configurations',
 'unique_ast_ratio':'unique normalized bundle ASTs / common-valid programs; null if any valid AST measurement is missing',
 'pass_activation_frequency':'complete common-valid programs invoking a pass at least once / complete pass-measured common-valid programs',
 'changed_ir_frequency':'complete common-valid programs with a reported IR change from a pass / complete pass-measured programs',
 'source_coverage':'llvm-cov of the common instrumented Clang binary, LLVM lib scope; O2/O3 compile-only on common-valid inputs',
 'unique_coverage_contribution':'covered source IDs minus the union of other measured methods, using identical binary/scope/cohort; not available for one method',
 'reproducible_miscompilation_cases':'cases with eligible differential signatures stable in three additional oracle runs; candidates, not confirmed bugs',
 'root_causes':'requires evidence-backed manual review; heuristic groups do not establish independent bugs',
 'valid_programs_per_end_to_end_min':'common-valid programs / (generation + oracle evaluation + measurement) minutes',
 'lego_cost':'measured offline API/token/time/CPU plus online synthesis reported separately; amortization by generated programs; bundled mode only for explicit fixtures',
 'memory_access_diversity':'syntactic array/pointer/index pattern diversity; not a semantic alias analysis',
}

def ratio(a,b):return a/b if b else None

def mean(xs):return statistics.mean(xs) if xs else None

def cpu_seconds(value):
    if isinstance(value,dict):
        if 'argv' in value and 'cpu_seconds' in value:return value.get('cpu_seconds') or 0
        return sum(cpu_seconds(v) for v in value.values())
    if isinstance(value,list):return sum(cpu_seconds(v) for v in value)
    return 0

def metric_case(row):
    features=[a.get('features') for a in row.get('asts',[])]
    complete=bool(features) and all(features) and all(a.get('status')=='SUCCESS' for a in row['asts'])
    if not complete:return None
    counts=collections.Counter();operators=collections.Counter();controls=collections.Counter();memory=collections.Counter();memory_shapes=set()
    for f in features:
        counts.update(f['node_counts']);operators.update(f['operator_counts']);controls.update(f['control_flow_counts']);memory.update(f['memory_access_counts']);memory_shapes.update(f['memory_access_shapes'])
    result={'case_id':row['case_id'],'generator':row['generator'],'valid':row['original_valid'],
        'source_loc':row['source_loc'],'ast_nodes':sum(f['node_count'] for f in features),
        'functions':sum(f['defined_functions'] for f in features),'loops':sum(f['loop_count'] for f in features),
        'ast_hash':sha([f['structure_hash'] for f in features]),'node_counts':dict(counts),
        'operator_counts':dict(operators),'control_flow_counts':dict(controls),'memory_access_counts':dict(memory),'memory_access_shapes':sorted(memory_shapes)}
    expected=list(row.get('optimization',{}).values())
    pass_complete=bool(expected) and all(len(items)==len(features) and all(x.get('status')=='SUCCESS' and x.get('features') for x in items) for items in expected)
    result['pass_complete']=pass_complete;result['pass_counts']={};result['changed_pass_counts']={};result['pass_set_hashes']=[]
    if pass_complete:
        passes=collections.Counter();changed=collections.Counter()
        for items in expected:
            for item in items:passes.update(item['features']['pass_counts']);changed.update(item['features']['changed_pass_counts'])
            result['pass_set_hashes'].append(sha(sorted({p for item in items for p in item['features']['pass_names']})))
        result['pass_counts']=dict(passes);result['changed_pass_counts']=dict(changed)
    return result

def reviewed_bugs(run,records,miscompilation_cases):
    path=run/'reviews.json';reviews=load(path) if path.exists() else []
    if not isinstance(reviews,list):raise ValueError('reviews.json must be a list')
    lookup={r['case_id']:r for r in records};assignments={};confirmed=set()
    for item in reviews:
        case=item.get('case_id');root=item.get('root_cause_id')
        if case not in lookup or not root or not item.get('evidence') or not item.get('reviewer'):continue
        if not any(f.get('eligible') and f.get('reproducible') for f in lookup[case].get('evaluation',{}).get('failures',[])):continue
        if case in assignments and assignments[case]!=root:raise ValueError('Conflicting root-cause assignment for '+case)
        assignments[case]=root
        if item.get('confirmed') and item.get('confirmed_by'):confirmed.add(root)
    return {'reviewed_reproducible_cases':len(assignments),
        'reviewed_root_causes':len(set(assignments.values())),
        'unique_miscompilation_root_causes':len({assignments[c] for c in miscompilation_cases}) if miscompilation_cases.issubset(assignments) else None,
        'confirmed_bugs':len(confirmed) if reviews else None,
        'review_status':'NOT_REVIEWED' if not reviews else 'EVIDENCE_BACKED_MANUAL_ANNOTATIONS'}

def enrich(run,manifest,summaries,output):
    run=Path(run);output=Path(output)
    tables={k:[] for k in ('quality','diversity','exploration','bug_finding','efficiency','pass_activity','memory_access','case_structure')}
    ledger=run/'metrics/operations.jsonl';operations=[json.loads(l) for l in ledger.read_text().splitlines()] if ledger.exists() else []
    for summary in summaries:
        group=summary['generator'];rep=summary['repetition'];directory=run/group/f'rep-{rep}'
        records=[load(p) for p in sorted(directory.glob('*/record.json'))]
        label={'generator':group,'repetition':rep};generated=[r for r in records if r['generation']['status']=='GENERATED']
        matrix=[item for r in records for item in r.get('evaluation',{}).get('matrix',{}).values()]
        attempted=[c for c in matrix if c['compile_status']!='NOT_RUN'];compiled=[c for c in matrix if c['compile_status']=='SUCCESS']
        executed=[c for c in compiled if c['runtime_status']=='SUCCESS']
        compiler_failures={r['case_id'] for r in records if any(c.get('status') in ('COMPILER_CRASH','COMPILE_TIMEOUT') for c in r.get('evaluation',{}).get('syntax',{}).values()) or any(c['compile_status'] in ('COMPILER_CRASH','COMPILE_TIMEOUT') for c in r.get('evaluation',{}).get('matrix',{}).values())}
        q={**label,'generated_programs':len(generated),'syntax_valid_rate':summary['syntax_acceptance_rate'],
            'semantic_valid_rate':None,'semantic_status':'UNPROVEN','ubsan_clean_rate':summary['sanitizer_clean_rate'],
            'compilation_success_rate':ratio(len(compiled),len(attempted)),'matrix_compile_attempts':len(attempted),
            'matrix_compile_successes':len(compiled),'executable_rate':ratio(len(executed),len(compiled)),
            'matrix_execution_successes':len(executed),'undetermined_compiler_failure_cases':len(compiler_failures),
            'syntax_rejected_cases':sum(any(s.get('status')=='COMPILE_ERROR' for s in r.get('evaluation',{}).get('syntax',{}).values()) for r in records)}
        tables['quality'].append(q)
        root=run/'metrics'/group/f'rep-{rep}'
        rows=[load(p) for p in sorted(root.glob(group+'-r*.json'))] if root.exists() else []
        structural=[x for x in (metric_case(r) for r in rows) if x]
        valid=[x for x in structural if x['valid']];passes=[x for x in valid if x['pass_complete']]
        hashes={x['ast_hash'] for x in valid};nodes=set();operators=set();controls=set();memory_shapes=set();memory_counts=collections.Counter()
        for x in valid:
            nodes.update(x['node_counts']);operators.update(x['operator_counts']);controls.update(x['control_flow_counts']);memory_shapes.update(x['memory_access_shapes']);memory_counts.update(x['memory_access_counts'])
        all_hashes=[r['generation'].get('source_hash') for r in generated if r['generation'].get('source_hash')]
        d={**label,'valid_programs':summary['valid_programs'],'ast_measured_valid_programs':len(valid),
            'ast_measurement_complete':len(valid)==summary['valid_programs'],'unique_ast':len(hashes),
            'unique_ast_ratio':ratio(len(hashes),len(valid)) if len(valid)==summary['valid_programs'] else None,
            'unique_ast_ratio_measured_subset':ratio(len(hashes),len(valid)),
            'unique_source_bundles':len(set(all_hashes)),'mean_loc_generated':mean([r['generation'].get('source_loc',0) for r in generated]),
            'mean_loc_valid':mean([x['source_loc'] for x in valid]),'mean_ast_nodes_valid':mean([x['ast_nodes'] for x in valid]),
            'mean_defined_functions_valid':mean([x['functions'] for x in valid]),'mean_loops_valid':mean([x['loops'] for x in valid]),
            'ast_node_kinds':len(nodes),'operator_kinds':len(operators),'control_flow_kinds':len(controls),
            'unique_memory_access_shapes':len(memory_shapes),'memory_access_patterns':dict(memory_counts)}
        tables['diversity'].append(d)
        for name,count in memory_counts.items():tables['memory_access'].append({**label,'pattern':name,'occurrences':count,'valid_programs':len(valid),'programs_with_pattern':sum(x['memory_access_counts'].get(name,0)>0 for x in valid)})
        invocations=collections.Counter();changes=collections.Counter();activations=collections.Counter();change_cases=collections.Counter();sets=set()
        for x in passes:
            invocations.update(x['pass_counts']);changes.update(x['changed_pass_counts']);activations.update(x['pass_counts'].keys());change_cases.update(x['changed_pass_counts'].keys());sets.add(sha(sorted(x['pass_counts'])))
        for name in sorted(set(invocations)|set(changes)):
            tables['pass_activity'].append({**label,'pass':name,'invocations':invocations[name],
                'activated_programs':activations[name],'activation_frequency':ratio(activations[name],len(passes)),
                'ir_change_events':changes[name],'ir_changed_programs':change_cases[name],'ir_change_frequency':ratio(change_cases[name],len(passes)),
                'denominator_complete_programs':len(passes)})
        coverage_path=root/'coverage/coverage.json';cov=load(coverage_path) if coverage_path.exists() else {}
        e={**label,'pass_measured_valid_programs':len(passes),'pass_measurement_complete':len(passes)==summary['valid_programs'],
            'unique_invoked_passes':len(invocations),'pass_invocation_count':sum(invocations.values()),'unique_ir_changing_passes':len(changes),
            'ir_change_events':sum(changes.values()),'unique_pass_combinations':len(sets),
            'coverage_status':cov.get('status','NOT_MEASURED'),'coverage_complete':cov.get('complete',False),
            'coverage_scope':cov.get('scope'),'llvm_line_coverage':cov.get('summary',{}).get('line_coverage'),
            'llvm_branch_coverage':cov.get('summary',{}).get('branch_coverage'),'llvm_region_coverage':cov.get('summary',{}).get('region_coverage'),
            'llvm_function_coverage':cov.get('summary',{}).get('function_coverage'),
            'loopvectorize_line_coverage':cov.get('targets',{}).get('LoopVectorize',{}).get('line_coverage'),
            'loopvectorize_branch_coverage':cov.get('targets',{}).get('LoopVectorize',{}).get('branch_coverage')}
        tables['exploration'].append(e)
        failures=[f for r in records for f in r.get('evaluation',{}).get('failures',[])]
        miscomp={r['case_id'] for r in records if any(f['type']=='MISMATCH' and f.get('eligible') and f.get('reproducible') for f in r.get('evaluation',{}).get('failures',[]))}
        b={**label,'differential_failure_observations':sum(f['type']=='MISMATCH' for f in failures),
            'compiler_crash_observations':sum(f['type']=='COMPILER_CRASH' for f in failures),
            'compiler_timeout_observations':sum(f['type']=='COMPILE_TIMEOUT' for f in failures),
            'reproducible_candidate_cases':summary['reproducible_failure_cases'],'reproducible_miscompilation_cases':len(miscomp),
            'heuristic_miscompilation_groups':len({f.get('failure_group') for f in failures if f['type']=='MISMATCH' and f.get('reproducible')}),
            **reviewed_bugs(run,records,miscomp)}
        # A missing manual review is unknown, not zero independent root causes.
        b['unique_root_causes']=b['reviewed_root_causes'] if b['reviewed_reproducible_cases']==summary['reproducible_failure_cases'] else None
        b['assertion_failure_observations']=sum(bool(re.search(r'assertion.*failed|assertion.*failure',(item.get('compile') or {}).get('stderr',''),re.I)) for item in matrix)
        tables['bug_finding'].append(b)
        gen_cpu=sum(cpu_seconds(r['generation'].get('process',{})) for r in records)
        oracle_cpu=sum(cpu_seconds(r.get('evaluation',{})) for r in records)
        for path in directory.glob('*/reproduction-*.json'):oracle_cpu+=cpu_seconds(load(path))
        selected_ops=[op for op in operations if op['group']==group and any(op['case_id']==r['case_id'] for r in records)]
        # Group export is added once to rep 0; per-case keys include the repetition.
        selected_ops += [op for op in operations if op['group']==group and op['case_id']=='GROUP_EXPORT:rep-'+str(rep)]
        measurement_seconds=load(root/'completed.json')['seconds'] if (root/'completed.json').exists() else sum(op.get('seconds',0) for op in selected_ops);metric_cpu=sum(op.get('cpu_seconds') or 0 for op in selected_ops)
        offline_path=directory/'offline/summary.json'
        offline=load(offline_path) if offline_path.exists() else None
        if offline:gen_cpu+=offline.get('native_cpu_seconds',0)
        total=summary['generation_seconds']+summary['evaluation_seconds']+measurement_seconds
        efficiency={**label,'generation_seconds':summary['generation_seconds'],'oracle_evaluation_seconds':summary['evaluation_seconds'],
            'measurement_seconds':measurement_seconds,'total_testing_seconds':total,
            'valid_programs_per_generation_min':ratio(summary['valid_programs'],summary['generation_seconds']/60),
            'valid_programs_per_end_to_end_min':ratio(summary['valid_programs'],total/60),
            'matrix_compilation_seconds':sum((c.get('compile') or {}).get('seconds',0) for c in matrix),
            'generation_cpu_seconds_known':gen_cpu,'oracle_cpu_seconds':oracle_cpu,'measurement_cpu_seconds':metric_cpu,
            'measured_local_cpu_seconds':gen_cpu+oracle_cpu+metric_cpu,'cpu_scope':'sandbox subprocess CPU, includes repeats; excludes host API client CPU',
            'gpu_seconds':None,'gpu_status':'NOT_MEASURED; no local inference backend',
            'api_cost_cny':summary['api_cost_cny'],'offline_api_cost_cny':offline.get('api_cost_cny') if offline else None,
            'offline_seconds':offline.get('seconds') if offline else None,
            'online_generation_seconds':summary['generation_seconds']-(offline.get('seconds',0) if offline else 0),
            'offline_api_cost_per_generated_program_cny':ratio(offline['api_cost_cny'],summary['generated']) if offline and offline['api_cost_cny'] is not None else None,
            'offline_cost_status':'MEASURED' if offline and offline['api_cost_cny'] is not None else 'UNKNOWN' if offline else 'UNKNOWN_BUNDLED_LIBRARY' if group=='legofuzz' else 'NOT_APPLICABLE',
            'online_api_cost_cny':0 if group=='legofuzz' else summary['api_cost_cny'],
            'input_tokens':sum((u or {}).get('prompt_tokens',(u or {}).get('input_tokens',0)) or 0 for r in records for u in r['generation'].get('usage',[])),
            'output_tokens':sum((u or {}).get('completion_tokens',(u or {}).get('output_tokens',0)) or 0 for r in records for u in r['generation'].get('usage',[]))}
        if offline:
            efficiency['input_tokens']+=sum((u or {}).get('prompt_tokens',(u or {}).get('input_tokens',0)) or 0 for u in offline['usage'])
            efficiency['output_tokens']+=sum((u or {}).get('completion_tokens',(u or {}).get('output_tokens',0)) or 0 for u in offline['usage'])
        tables['efficiency'].append(efficiency)
        for x in structural:tables['case_structure'].append({**label,**x})
        for metrics in (q,d,e,b,efficiency):summary.update({k:v for k,v in metrics.items() if k not in ('generator','repetition')})
    import pandas as pd
    for name,rows in tables.items():
        save(output/(name+'.json'),rows)
        pd.DataFrame(rows).to_csv(output/(name+'.csv'),index=False)
    save(output/'metric-definitions.json',DEFINITIONS)
    return tables

def compare_coverage(selected,output):
    reports={};missing={}
    for group,run in selected.items():
        paths=list((Path(run)/'metrics'/group).glob('rep-*/coverage/coverage.json'))
        if len(paths)!=1:missing[group]='exactly one repetition required for current contribution table';continue
        report=load(paths[0])
        if not report.get('complete'):missing[group]='coverage measurement incomplete';continue
        reports[group]=report
    result=complementarity(reports);result['excluded_methods']=missing
    save(Path(output)/'coverage-complementarity.json',result)
    return result

def size_matched(selected,output):
    """Deterministic LOC×AST-node stratification; does not mislabel subset source coverage."""
    import bisect
    import pandas as pd
    populations={};loc_bins=[50,100,250,500,1000,3000];ast_bins=[200,500,1500,5000,15000,50000]
    for group,run in selected.items():
        p=Path(run)/'analysis/case_structure.json'
        rows=load(p) if p.exists() else []
        populations[group]=[r for r in rows if r['generator']==group and r['valid']]
    bins={group:collections.defaultdict(list) for group in populations}
    for group,rows in populations.items():
        for r in rows:bins[group][(bisect.bisect_right(loc_bins,r['source_loc']),bisect.bisect_right(ast_bins,r['ast_nodes']))].append(r)
    retained={g:[] for g in populations};selection=[]
    if len(populations)>1:
        shared=set.intersection(*(set(b) for b in bins.values()))
        for key in sorted(shared):
            count=min(len(b[key]) for b in bins.values())
            for group,groups in bins.items():
                chosen=sorted(groups[key],key=lambda r:sha([20261127,r['case_id'],r['ast_hash']]))[:count]
                retained[group].extend(chosen)
                selection.extend({'generator':group,'case_id':r['case_id'],'loc_bin':key[0],'ast_bin':key[1]} for r in chosen)
    summaries=[]
    for group,rows in retained.items():
        passes=set().union(*(set(r['pass_counts']) for r in rows if r['pass_complete']))
        summaries.append({'generator':group,'matched_programs':len(rows),'mean_loc':mean([r['source_loc'] for r in rows]),
            'mean_ast_nodes':mean([r['ast_nodes'] for r in rows]),'unique_ast_ratio':ratio(len({r['ast_hash'] for r in rows}),len(rows)),
            'unique_invoked_passes':len(passes),'pass_measured_programs':sum(r['pass_complete'] for r in rows),
            'source_coverage_status':'NOT_REPLAYED_FOR_MATCHED_SUBSET'})
    dest=Path(output)
    save(dest/'size-matched.json',{'status':'MATCHED' if selection else 'NO_SHARED_SIZE_BINS_OR_SINGLE_METHOD',
        'loc_boundaries':loc_bins,'ast_node_boundaries':ast_bins,'selection':selection,'summary':summaries})
    pd.DataFrame(summaries).to_csv(dest/'size-matched.csv',index=False)
