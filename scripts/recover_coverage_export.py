#!/usr/bin/env python3
"""Recover only a final coverage export from a fully measured historical run. No API."""
import argparse
import collections
import copy
import fcntl
import json
from pathlib import Path
import shutil
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,load,save,digest,inventory,now
from pipeline.exploration import sha
from pipeline.sandbox import Sandbox,InfrastructureError
from pipeline.measurement import install_helpers,operation


def inspect_group(run,m,group,rep):
    dest=run/'metrics'/group/f'rep-{rep}'
    paths=sorted((run/group/f'rep-{rep}').glob('*/record.json'))
    if m['mode']!='attempts' or len(paths)!=m['attempts']:
        raise ValueError('Recovery requires all attempt records; refusing partial profile reuse')
    protected={};identities=set();jobs=collections.Counter();records=[]
    for path in paths:
        r=load(path);records.append(r);g=r['generation']
        if 'evaluation' not in r and g['status']=='GENERATED':raise ValueError('Missing evaluation: '+r['case_id'])
        metric=dest/(r['case_id']+'.json');row=load(metric)
        if row.get('status') not in ('MEASURED','RESOURCE_LIMIT','NO_GENERATED_INPUT') or row.get('source_hash')!=g.get('source_hash'):
            raise ValueError('Incomplete or changed measurement: '+r['case_id'])
        if inventory(g['source_dir'])!=g['file_hashes']:
            raise ValueError('Source changed: '+r['case_id'])
        if row.get('original_valid')!=r.get('evaluation',{}).get('valid',False):
            raise ValueError('Measurement cohort changed: '+r['case_id'])
        identities.add(row['identity'])
        expected=len(g['source_files'])*len(m['config']['measurement']['optimizations']) if row.get('exploration_cohort',False) and m['config']['measurement']['coverage']['enabled'] else 0
        if row['status']=='MEASURED' and len(row['coverage_jobs'])!=expected:raise ValueError('Incomplete coverage jobs: '+r['case_id'])
        jobs.update(x['status'] for x in row['coverage_jobs'])
        if row['status']=='RESOURCE_LIMIT':jobs['RESOURCE_LIMIT']+=1
        for p in (path,metric):protected[str(p)]=digest(p.read_bytes())
    if len(identities)!=1:
        raise ValueError('Recovery requires one measurement identity')
    profile=dest/'profile-state/aggregate.profdata'
    if jobs.get('SUCCESS'):
        if not profile.is_file() or not profile.stat().st_size:raise ValueError('Missing saved aggregate profile')
        protected[str(profile)]=digest(profile.read_bytes())
    return dest,profile,protected,next(iter(identities)),jobs,records


def verify_protected(protected):
    for name,expected in protected.items():
        if digest(Path(name).read_bytes())!=expected:raise ValueError('Protected artifact changed: '+name)


def recover(run,memory='4g',tmpfs_mb=1024,timeout=900,check_only=False,seconds_overrides=None):
    run=Path(run).resolve();m=load(run/'manifest.json')
    if not (run/'generation-completed.json').exists():raise ValueError('Generation incomplete')
    settings=m['config']['measurement'];env=m['measurement_environment']
    # No blanket bypass of source identity: all measurement semantics must still
    # match the historical implementation. Changes to generators are irrelevant.
    for rel in ('pipeline/metrics_worker.py','pipeline/coverage.py','pipeline/exploration.py','pipeline/compiler.py'):
        if digest((ROOT/rel).read_bytes())!=m['source_identity'][rel]:
            raise ValueError('Historical measurement semantics changed: '+rel)
    toolchain=Path(settings['coverage']['toolchain_dir'])
    for rel in ('bin/clang','bin/llvm-cov','bin/llvm-profdata'):
        if digest((toolchain/rel).read_bytes())!=env['coverage']['manifest']['files'][rel]:
            raise ValueError('Recorded coverage binary changed: '+rel)
    protected={str(run/'manifest.json'):digest((run/'manifest.json').read_bytes())}
    groups=[]
    for group in m['groups']:
        for rep in range(m['repetitions']):
            item=inspect_group(run,m,group,rep);protected.update(item[2]);groups.append((group,rep,item))
    print('VERIFIED SAVED DATA:',len(groups),'groups; no generation or compilation will be repeated',flush=True)
    if check_only:return
    if all((item[0]/'completed.json').exists() and
           (load(item[0]/'completed.json').get('coverage_status')=='NO_SUCCESSFUL_PROFILES' or
            (item[0]/'coverage/coverage.json').exists()) for _,_,item in groups):
        verify_protected(protected)
        sys.path.insert(0,str(ROOT/'scripts'))
        from analyze_results import analyze
        analyze(run)
        print('REUSED VERIFIED COVERAGE: analysis recalculated; no repeated export',flush=True)
        return
    recovery=run/'metrics'/'export-recovery';recovery.mkdir(exist_ok=True)
    audit={'started':now(),'status':'RUNNING','protected_artifacts':protected,'image_id':env['image_id'],
           'memory':memory,'tmpfs_mb':tmpfs_mb,'export_threads':1,'timeout':timeout,'paid_requests':0,
           'scope':'coverage export only; original oracle, profile, cohort and metric IDs retained',
           'previous_failed_export_seconds':'unknown; not present in operations log'}
    save(recovery/'audit.json',audit)
    for group,rep,(dest,profile,_,identity,jobs,records) in groups:
        key=group+'/rep-'+str(rep);stage=recovery/group/f'rep-{rep}';stage.mkdir(parents=True,exist_ok=True)
        inputs=sha([(r['case_id'],r['generation'].get('source_hash'),r.get('status')) for r in records])
        if not jobs.get('SUCCESS'):
            verify_protected(protected)
            ops=[json.loads(line) for line in (run/'metrics/operations.jsonl').read_text().splitlines()]
            measured_seconds=sum(op['seconds'] for op in ops if op['group']==group and op['case_id'].startswith(group+'-r'+str(rep)+'-'))
            save(dest/'completed.json',{'identity':identity,'inputs':inputs,'status':'COMPLETE',
                'coverage_status':'NO_SUCCESSFUL_PROFILES','coverage_jobs':dict(jobs),'seconds':(seconds_overrides or {}).get(key,measured_seconds),'time':now()})
            print('NO SUCCESSFUL COVERAGE PROFILES:',key,flush=True)
            continue
        # Persistent independent backup: even an unsuccessful export preserves both copies.
        backup=stage/'aggregate.profdata'
        if not backup.exists():shutil.copy2(profile,backup)
        if digest(backup.read_bytes())!=protected[str(profile)]:raise ValueError('Recovery backup differs')
        cfg=copy.deepcopy(m['config']);cfg['sandbox'].update(image=env['image_id'],memory=memory,tmpfs_mb=tmpfs_mb,file_limit_bytes=1024**3,init=True)
        cfg['_measurement_profile_state']=str(profile.parent)
        start=time.monotonic()
        coverage_identity=sha({'toolchain':env['coverage']['identity'],'oracle_image':m['image_id'],
            'scope':settings['coverage']['scope'],'cohort':settings['cohort'],'opts':settings['optimizations'],
            'flags':'same C11/pedantic/include flags as oracle; compile-only'})
        with Sandbox(cfg) as box:
            install_helpers(box)
            # Resource-only change to the historical worker, kept and hashed for audit.
            worker=(ROOT/'pipeline/metrics_worker.py').read_text()
            before="base=[spec['cov'],'export',spec['binary'],'-instr-profile='+str(aggregate)]"
            after="base=[spec['cov'],'export','-num-threads=1',spec['binary'],'-instr-profile='+str(aggregate)]"
            if worker.count(before)!=1:raise ValueError('Unexpected historical export command')
            worker=worker.replace(before,after);(stage/'metrics_worker.py').write_text(worker)
            code='from pathlib import Path;import sys,shutil;p=Path(sys.argv[1]);p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile("/metric-state/aggregate.profdata",p);Path("/work/framework/pipeline/metrics_worker.py").write_text(sys.argv[2])'
            restored=box.run(['python3','-c',code,'/work/coverage/'+key+'/aggregate.profdata',worker],30)
            if restored['exit_code'] or restored['timeout']:raise InfrastructureError('Profile restore failed')
            print('EXPORTING:',key,'memory='+memory,'threads=1',flush=True)
            result=operation(box,{'mode':'coverage-export','key':key,'cov':'/coverage-tools/bin/llvm-cov',
                'binary':'/coverage-tools/bin/clang','scope':settings['coverage']['scope'],
                'identity':coverage_identity,'timeout':timeout},run,group,'GROUP_EXPORT:rep-'+str(rep))
            save(stage/'result.json',result)
            if result['status']!='MEASURED':raise InfrastructureError('Recovery export failed: '+str(result))
            box.copy_out(result['directory'],stage/'coverage')
        report=load(stage/'coverage/coverage.json')
        if not report['files'] or report['summary']['branch_total']<=0:raise ValueError('Empty exported coverage')
        if digest((stage/'coverage/aggregate.profdata').read_bytes())!=protected[str(profile)]:
            raise ValueError('Exported profile differs from original')
        verify_protected(protected)
        report.update(compile_status_counts=dict(jobs),complete=not any(k!='SUCCESS' and v for k,v in jobs.items()),cohort=settings['cohort'],optimizations=settings['optimizations'])
        save(stage/'coverage/coverage.json',report)
        target=dest/'coverage'
        if target.exists():raise ValueError('Coverage already exists; refusing overwrite: '+str(target))
        shutil.copytree(stage/'coverage',target)
        inputs=sha([(r['case_id'],r['generation'].get('source_hash'),r.get('status')) for r in records])
        ops=[load_line for line in (run/'metrics/operations.jsonl').read_text().splitlines()
             if (load_line:=json.loads(line))['group']==group and
             (load_line['case_id'].startswith(group+'-r'+str(rep)+'-') or load_line['case_id']=='GROUP_EXPORT:rep-'+str(rep))]
        save(dest/'completed.json',{'identity':identity,'inputs':inputs,'status':'COMPLETE','coverage_status':'MEASURED',
            'coverage_jobs':dict(jobs),'seconds':((seconds_overrides[key]+time.monotonic()-start) if seconds_overrides and key in seconds_overrides else sum(x['seconds'] for x in ops)),'time':now(),
            'recovery_seconds':time.monotonic()-start,'export_recovery':str(stage),
            'timing_limitation':audit['previous_failed_export_seconds']})
        print('RECOVERED:',key,report['summary'],flush=True)
    verify_protected(protected)
    save(run/'metrics/completed.json',{'identity':groups[0][2][3],'time':now(),'scope':'historical measured artifacts; recovered coverage export'})
    sys.path.insert(0,str(ROOT/'scripts'))
    from analyze_results import analyze
    analyze(run)
    save(run/'completed.json',{'time':now(),'generation_only':False,'evaluation_mode':'saved-measurements-export-recovery','audit':str(recovery/'audit.json')})
    audit.update(status='COMPLETE',finished=now());save(recovery/'audit.json',audit)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True)
    p.add_argument('--memory',default='4g');p.add_argument('--tmpfs-mb',type=int,default=1024)
    p.add_argument('--timeout',type=int,default=900);p.add_argument('--check',action='store_true');args=p.parse_args()
    with (args.run/'run.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        recover(args.run,args.memory,args.tmpfs_mb,args.timeout,args.check)
