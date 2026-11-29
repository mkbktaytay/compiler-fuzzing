#!/usr/bin/env python3
"""Resume missing measurements using original toolchains, no generation/API imports."""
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
from pipeline.compiler import command
from pipeline.exploration import FEATURE_VERSION,sha
from pipeline.measurement import install_helpers,operation
from pipeline.sandbox import Sandbox,InfrastructureError,ContainerOOM
from recover_coverage_export import recover

SAFE_INVOKE='''def invoke(argv, timeout, directory, env=None):
    import signal
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    stdout=directory/'stdout';stderr=directory/'stderr'
    with stdout.open('wb') as out,stderr.open('wb') as err:
        p=subprocess.Popen(argv,stdout=out,stderr=err,env=env,start_new_session=True)
        timed=False
        try:
            p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed=True
        finally:
            try:os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            p.wait()
        code=None if timed else p.returncode
    return {'argv':argv,'exit_code':code,'timeout':timed,
        'status':'TIMEOUT' if timed else 'SUCCESS' if code==0 else 'COMMAND_ERROR',
        'stdout_bytes':stdout.stat().st_size,'stderr_bytes':stderr.stat().st_size,
        'stderr_sample':stderr.read_bytes()[:4096].decode(errors='replace')}

'''

def isolated_worker():
    original=(ROOT/'pipeline/metrics_worker.py').read_text()
    start=original.index('def invoke(');end=original.index('def measure(',start)
    return original[:start]+SAFE_INVOKE+original[end:]

def resume(run):
    run=Path(run).resolve();m=load(run/'manifest.json');cfg=m['config'];settings=cfg['measurement']
    if not (run/'generation-completed.json').exists():raise ValueError('Generation incomplete')
    for rel in ('pipeline/metrics_worker.py','pipeline/coverage.py','pipeline/exploration.py','pipeline/compiler.py'):
        if digest((ROOT/rel).read_bytes())!=m['source_identity'][rel]:raise ValueError('Historical measurement semantics changed: '+rel)
    env=m['measurement_environment'];toolchain=Path(settings['coverage']['toolchain_dir'])
    for rel in ('bin/clang','bin/llvm-cov','bin/llvm-profdata'):
        if digest((toolchain/rel).read_bytes())!=env['coverage']['manifest']['files'][rel]:raise ValueError('Coverage binary changed: '+rel)
    identity=sha({'environment':env,'settings':settings,'oracle_image':m['image_id'],
        'worker_sha256':digest((ROOT/'pipeline/metrics_worker.py').read_bytes()),
        'ast_sha256':digest((ROOT/'pipeline/exploration.py').read_bytes())})
    worker=isolated_worker()
    for group in m['groups']:
        for rep in range(m['repetitions']):
            key=group+f'/rep-{rep}';dest=run/'metrics'/group/f'rep-{rep}'
            dest.mkdir(parents=True,exist_ok=True)
            paths=sorted((run/group/f'rep-{rep}').glob('*/record.json'))
            if len(paths)!=m['attempts']:raise ValueError('Generation count differs')
            rows=[load(p) for p in paths]
            for r in rows:
                if r['generation']['status']=='GENERATED' and 'evaluation' not in r:
                    raise ValueError('Oracle evaluation incomplete: '+r['case_id'])
            recovery=run/'metrics/resume-recovery'/group/f'rep-{rep}';recovery.mkdir(parents=True,exist_ok=True)
            state_path=recovery/'state.json'
            original_profile=dest/'profile-state/aggregate.profdata'
            if state_path.exists():
                state=load(state_path)
                if state['identity']!=identity:raise ValueError('Resume identity changed')
            else:
                completed=[];protected={str(run/'manifest.json'):digest((run/'manifest.json').read_bytes())}
                successful_metrics=[]
                for path,r in zip(paths,rows):
                    protected[str(path)]=digest(path.read_bytes())
                    metric=dest/(r['case_id']+'.json')
                    if not metric.exists():continue
                    x=load(metric)
                    if x['identity']!=identity or x.get('source_hash')!=r['generation'].get('source_hash'):
                        raise ValueError('Saved measurement identity/source differs: '+str(metric))
                    if x['status'] not in ('MEASURED','NO_GENERATED_INPUT','RESOURCE_LIMIT'):raise ValueError('Incomplete saved row')
                    protected[str(metric)]=digest(metric.read_bytes());completed.append(r['case_id'])
                    if any(j['status']=='SUCCESS' for j in x['coverage_jobs']):successful_metrics.append(metric)
                if successful_metrics and (not original_profile.exists() or
                        original_profile.stat().st_mtime<max(p.stat().st_mtime for p in successful_metrics)):
                    raise ValueError('Legacy profile is not newer than its successful measurement rows; manual reconciliation required')
                profile=None
                if original_profile.exists():
                    profile=str(recovery/'original-aggregate.profdata');shutil.copy2(original_profile,profile)
                state={'identity':identity,'completed_cases':completed,'profile':profile,
                    'profile_sha256':digest(Path(profile).read_bytes()) if profile else None,
                    'protected_artifacts':protected,'started':now(),'paid_requests':0,
                    'resource_changes':'Docker init; fresh container per candidate; process-group timeout cleanup',
                    'worker_sha256':digest(worker)}
                save(state_path,state);save(recovery/'original-manifest.json',m)
            (recovery/'metrics_worker.py').write_text(worker)
            for name,expected in state['protected_artifacts'].items():
                if digest(Path(name).read_bytes())!=expected:raise ValueError('Original artifact changed: '+name)
            if state['profile'] and digest(Path(state['profile']).read_bytes())!=state['profile_sha256']:
                raise ValueError('Recovery profile checkpoint changed')
            done=set(state['completed_cases'])
            print('RESUME:',key,'saved',len(done),'pending',len(rows)-len(done),flush=True)
            for r in rows:
                case=r['case_id'];g=r['generation']
                if case in done:continue
                if inventory(g['source_dir'])!=g['file_hashes']:raise ValueError('Source changed: '+case)
                row={'case_id':case,'generator':group,'repetition':rep,'source_hash':g.get('source_hash'),
                     'original_valid':r.get('evaluation',{}).get('valid',False),'asts':[],'optimization':{},
                     'coverage_jobs':[],'feature_version':FEATURE_VERSION,'identity':identity}
                row['exploration_cohort']=row['original_valid'] if settings.get('cohort','valid')=='valid' else True
                row['source_loc']=sum(len((Path(g['source_dir'])/f).read_text(errors='replace').splitlines()) for f in g['source_files'])
                next_profile=None
                if g['status']!='GENERATED' or not g['source_files']:
                    row['status']='NO_GENERATED_INPUT'
                else:
                    for attempt in range(2):
                        current=copy.deepcopy(cfg)
                        current['sandbox'].update(image=env['image_id'],init=True,memory=settings['memory'],tmpfs_mb=settings['tmpfs_mb'],file_limit_bytes=512*1024**2)
                        if state['profile']:current['_measurement_profile_state']=str(Path(state['profile']).parent)
                        try:
                            with Sandbox(current,g['source_dir']) as box:
                                install_helpers(box)
                                init='from pathlib import Path;import sys,shutil;Path("/work/framework/pipeline/metrics_worker.py").write_text(sys.argv[1]);p=Path(sys.argv[2]);p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(sys.argv[3],p) if sys.argv[3] else None'
                                loaded=box.run(['python3','-c',init,worker,'/work/coverage/'+key+'/aggregate.profdata',
                                    '/metric-state/'+Path(state['profile']).name if state['profile'] else ''],30)
                                if loaded['exit_code'] or loaded['timeout']:raise InfrastructureError('Checkpoint restore failed')
                                row['asts']=[];row['optimization']={};row['coverage_jobs']=[]
                                for f in g['source_files']:
                                    argv=command(cfg,{**g,'source_files':[f]},box,'clang',['-Xclang','-ast-dump=json','-fsyntax-only'])
                                    result=operation(box,{'mode':'ast','argv':argv,'timeout':settings['compiler_timeout']},run,group,case)
                                    row['asts'].append({'source':f,**result})
                                if row['exploration_cohort']:
                                    for opt in settings['optimizations']:
                                        row['optimization'][opt]=[]
                                        for f in g['source_files']:
                                            argv=command(cfg,{**g,'source_files':[f]},box,'clang',['-'+opt,'-Xclang','-fdebug-pass-manager','-mllvm','-print-changed=diff','-c','-o','/work/pass.o'])
                                            result=operation(box,{'mode':'passes','argv':argv,'timeout':settings['compiler_timeout']},run,group,case)
                                            row['optimization'][opt].append({'source':f,**result})
                                            if settings['coverage']['enabled']:
                                                argv=command(cfg,{**g,'source_files':[f]},box,'clang',['-'+opt,'-c','-o','/work/coverage.o']);argv[0]='/coverage-tools/bin/clang'
                                                result=operation(box,{'mode':'coverage-compile','key':key,'argv':argv,'profdata':'/coverage-tools/bin/llvm-profdata','timeout':settings['coverage']['compiler_timeout']},run,group,case)
                                                row['coverage_jobs'].append({'source':f,'optimization':opt,**result})
                                if any(j['status']=='SUCCESS' for j in row['coverage_jobs']):
                                    # Two alternating owned slots + atomic state pointer. A crash
                                    # cannot make uncommitted rows skip a needed profile merge.
                                    slot='slot-a' if state.get('slot')!='slot-a' else 'slot-b'
                                    box.copy_out('/work/coverage/'+key,recovery/slot)
                                    next_profile=str(recovery/slot/'aggregate.profdata')
                                row['status']='MEASURED'
                            break
                        except ContainerOOM:
                            if attempt==0:continue
                            row.update(status='RESOURCE_LIMIT',asts=[],optimization={},coverage_jobs=[])
                        except InfrastructureError:
                            if attempt==0:continue
                            raise
                save(dest/(case+'.json'),row)
                if next_profile:
                    state.update(profile=next_profile,profile_sha256=digest(Path(next_profile).read_bytes()),slot=Path(next_profile).parent.name)
                done.add(case);state.update(completed_cases=sorted(done),last_case=case,updated=now())
                save(state_path,state)
                print('RESUMED METRICS',case,row['status'],'AST',sum(x.get('status')=='SUCCESS' for x in row['asts']),flush=True)
            if state['profile']:
                original_profile.parent.mkdir(exist_ok=True)
                staged=original_profile.with_suffix('.profdata.recovered')
                shutil.copyfile(state['profile'],staged);staged.replace(original_profile)
            state.update(status='MEASUREMENTS_COMPLETE',finished=now());save(state_path,state)
    recover(run)


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',required=True,type=Path);args=p.parse_args()
    with (args.run/'run.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        resume(args.run)
