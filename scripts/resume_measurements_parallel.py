#!/usr/bin/env python3
"""Parallel, checkpointed measurement recovery. Never generates or calls a model."""
import argparse
import concurrent.futures
import copy
import fcntl
import json
from pathlib import Path
import queue
import shutil
import signal
import sys
import threading
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,append,load,save,digest,inventory,now
from pipeline.compiler import command
from pipeline.exploration import FEATURE_VERSION,sha
from pipeline.measurement import install_helpers
from pipeline.measurement_resources import ResourceSlots,GLOBAL_WORKERS
from pipeline.sandbox import Sandbox,InfrastructureError,ContainerOOM
from resume_saved_measurements import isolated_worker
from recover_coverage_export import recover


def checked_metric(path,record,identity):
    row=load(path)
    if row.get('identity')!=identity or row.get('source_hash')!=record['generation'].get('source_hash'):
        raise ValueError('Saved metric identity/source changed: '+str(path))
    if row.get('status') not in ('MEASURED','RESOURCE_LIMIT','NO_GENERATED_INPUT'):
        raise ValueError('Incomplete saved metric: '+str(path))
    if row.get('original_valid')!=record.get('evaluation',{}).get('valid',False):
        raise ValueError('Saved metric cohort changed: '+str(path))
    return row


def load_worker_states(root,records,dest,identity,baseline):
    states={};done=set(baseline)
    for path in sorted(root.glob('worker-*/state.json')):
        state=load(path)
        if state['identity']!=identity:raise ValueError('Worker identity changed: '+str(path))
        for case in state['completed_cases']:
            if case in done:raise ValueError('Duplicate committed candidate: '+case)
            metric=dest/(case+'.json')
            checked_metric(metric,records[case],identity)
            if digest(metric.read_bytes())!=state['row_sha256'][case]:raise ValueError('Committed metric changed: '+case)
            done.add(case)
        if state['profile'] and digest(Path(state['profile']).read_bytes())!=state['profile_sha256']:
            raise ValueError('Worker profile checkpoint changed: '+str(path))
        states[int(path.parent.name.removeprefix('worker-'))]=state
    return states,done


def merge_inputs(master,states):
    inputs=([master['baseline_profile']] if master['baseline_profile'] else [])
    inputs += [s['profile'] for _,s in sorted(states.items()) if s['profile']]
    if len(inputs)!=len(set(inputs)):raise ValueError('A profile would be merged more than once')
    return inputs


def prepare(run,check_only=False,stop=None):
    m=load(run/'manifest.json');cfg=m['config'];settings=cfg['measurement'];env=m['measurement_environment']
    if not (run/'generation-completed.json').exists() or len(m['groups'])!=1 or m['repetitions']!=1:
        raise ValueError('This entry requires one fully generated method/repetition')
    for rel in ('pipeline/metrics_worker.py','pipeline/coverage.py','pipeline/exploration.py','pipeline/compiler.py'):
        if digest((ROOT/rel).read_bytes())!=m['source_identity'][rel]:raise ValueError('Measurement semantics changed: '+rel)
    for rel in ('bin/clang','bin/llvm-cov','bin/llvm-profdata'):
        p=Path(settings['coverage']['toolchain_dir'])/rel
        if digest(p.read_bytes())!=env['coverage']['manifest']['files'][rel]:raise ValueError('Recorded toolchain changed: '+rel)
    group=m['groups'][0];key=group+'/rep-0';dest=run/'metrics'/key
    identity=sha({'environment':env,'settings':settings,'oracle_image':m['image_id'],
        'worker_sha256':digest((ROOT/'pipeline/metrics_worker.py').read_bytes()),
        'ast_sha256':digest((ROOT/'pipeline/exploration.py').read_bytes())})
    paths=sorted((run/group/'rep-0').glob('*/record.json'))
    if len(paths)!=m['attempts']:raise ValueError('Generation count mismatch')
    records={};hashes={}
    for index,path in enumerate(paths):
        if stop is not None and stop.is_set():raise InterruptedError('Stopped during input verification')
        r=load(path);g=r['generation'];case=r['case_id']
        if g['status']=='GENERATED' and 'evaluation' not in r:raise ValueError('Oracle evaluation missing: '+case)
        if inventory(g['source_dir'])!=g['file_hashes']:raise ValueError('Generated source changed: '+case)
        records[case]=r;hashes[str(path)]=digest(path.read_bytes())
        if (index+1)%100==0:print('CHECKED INPUTS',index+1,'/',len(paths),flush=True)
    hashes[str(run/'manifest.json')]=digest((run/'manifest.json').read_bytes())
    root=run/'metrics/parallel-recovery'/key;master_path=root/'state.json'
    if master_path.exists():
        master=load(master_path)
        if master['identity']!=identity or master['original_records_sha256']!=hashes:
            raise ValueError('Original records or measurement identity changed since parallel recovery')
        if master['baseline_profile'] and digest(Path(master['baseline_profile']).read_bytes())!=master['baseline_profile_sha256']:
            raise ValueError('Baseline profile changed')
        for case,expected in master['baseline_metric_sha256'].items():
            if digest((dest/(case+'.json')).read_bytes())!=expected:raise ValueError('Saved baseline metric changed: '+case)
    else:
        serial=run/'metrics/resume-recovery'/key/'state.json'
        legacy=dest/'profile-state/aggregate.profdata'
        original={};uncommitted=[]
        if serial.exists():
            s=load(serial)
            if s['identity']!=identity:raise ValueError('Serial checkpoint identity differs')
            cases=s['completed_cases'];profile=s['profile']
            if profile and digest(Path(profile).read_bytes())!=s['profile_sha256']:raise ValueError('Serial profile changed')
        else:
            cases=[];profile=str(legacy) if legacy.exists() else None
            for case,r in records.items():
                path=dest/(case+'.json')
                if not path.exists():continue
                x=checked_metric(path,r,identity)
                has_profile=any(j['status']=='SUCCESS' for j in x.get('coverage_jobs',[]))
                if has_profile and (not legacy.exists() or path.stat().st_mtime>legacy.stat().st_mtime):
                    uncommitted.append(case);continue
                cases.append(case)
        for case in cases:
            path=dest/(case+'.json');checked_metric(path,records[case],identity)
            original[case]=digest(path.read_bytes())
        if not profile and any(any(j['status']=='SUCCESS' for j in load(dest/(case+'.json')).get('coverage_jobs',[])) for case in cases):
            raise ValueError('Successful saved coverage jobs have no baseline profile')
        ops_path=run/'metrics/operations.jsonl'
        ops=[json.loads(line) for line in ops_path.read_text().splitlines()] if ops_path.exists() else []
        historical_seconds=sum(x['seconds'] for x in ops if x['group']==group and x['case_id'].startswith(group+'-r0-'))
        master={'identity':identity,'original_records_sha256':hashes,'baseline_cases':cases,
            'baseline_metric_sha256':original,'baseline_profile':str(root/'baseline.profdata') if profile else None,
            'baseline_profile_sha256':digest(Path(profile).read_bytes()) if profile else None,
            'historical_measurement_seconds':historical_seconds,'sessions':[],'created':now(),
            'uncommitted_legacy_rows':uncommitted,'status':'PREPARED','paid_requests':0,
            'resources':{'global_workers':GLOBAL_WORKERS,'per_worker_memory':settings['memory'],
                         'per_worker_cpus':cfg['sandbox']['cpus'],'init':True,'export_memory':'4g'},
            'timing_note':'Historical logged phase time + parallel session wall time + final export; previous unlogged failed operations are unknown.'}
        if not check_only:
            root.mkdir(parents=True,exist_ok=True)
            if profile:shutil.copy2(profile,master['baseline_profile'])
            if legacy.exists():shutil.copy2(legacy,root/'published-before-parallel.profdata')
            save(master_path,master)
    states,done=load_worker_states(root,records,dest,identity,master['baseline_cases'])
    print('READY:',key,'committed',len(done),'remaining',len(records)-len(done),
          'global-worker-limit',GLOBAL_WORKERS,flush=True)
    return m,records,dest,root,master,states,done


def operation(box,spec,run,group,case):
    started=time.monotonic()
    launcher="import runpy,sys;sys.path.insert(0,'/work/framework');sys.argv=['metrics_worker',sys.argv[1]];runpy.run_module('pipeline.metrics_worker',run_name='__main__')"
    p=box.run(['python3','-c',launcher,json.dumps(spec)],2*spec['timeout']+45)
    if p['exit_code'] or p['timeout'] or p['output_limited']:
        result={'status':'WORKER_TIMEOUT' if p['timeout'] else 'WORKER_ERROR','process':p}
    else:
        try:result=json.loads(p['stdout'])
        except ValueError:result={'status':'WORKER_PARSE_ERROR','process':p}
    result.update(measurement_seconds=time.monotonic()-started,cpu_seconds=p.get('cpu_seconds'))
    with (run/'metrics/operations.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        append(run/'metrics/operations.jsonl',{'group':group,'case_id':case,'phase':spec['mode'],
            'seconds':result['measurement_seconds'],'cpu_seconds':result['cpu_seconds'],'status':result['status'],'time':now(),'parallel_recovery':True})
    return result


def measure_candidate(run,m,record,identity,profile,worker_root,state):
    cfg=m['config'];settings=cfg['measurement'];group=record['generator'];case=record['case_id'];g=record['generation'];key=group+'/rep-0'
    row={'case_id':case,'generator':group,'repetition':0,'source_hash':g.get('source_hash'),
        'original_valid':record.get('evaluation',{}).get('valid',False),'asts':[],'optimization':{},
        'coverage_jobs':[],'feature_version':FEATURE_VERSION,'identity':identity}
    row['exploration_cohort']=row['original_valid'] if settings.get('cohort','valid')=='valid' else True
    row['source_loc']=sum(len((Path(g['source_dir'])/f).read_text(errors='replace').splitlines()) for f in g['source_files'])
    if g['status']!='GENERATED' or not g['source_files']:
        row['status']='NO_GENERATED_INPUT';return row,None
    if inventory(g['source_dir'])!=g['file_hashes']:raise ValueError('Source changed: '+case)
    worker=isolated_worker();(worker_root/'metrics_worker.py').write_text(worker)
    for attempt in range(2):
        current=copy.deepcopy(cfg)
        current['sandbox'].update(image=m['measurement_environment']['image_id'],init=True,
            memory=settings['memory'],tmpfs_mb=settings['tmpfs_mb'],file_limit_bytes=512*1024**2)
        if profile:current['_measurement_profile_state']=str(Path(profile).parent)
        try:
            with Sandbox(current,g['source_dir']) as box:
                install_helpers(box)
                init='from pathlib import Path;import sys,shutil;Path("/work/framework/pipeline/metrics_worker.py").write_text(sys.argv[1]);p=Path(sys.argv[2]);p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(sys.argv[3],p) if sys.argv[3] else None'
                loaded=box.run(['python3','-c',init,worker,'/work/coverage/'+key+'/aggregate.profdata',
                    '/metric-state/'+Path(profile).name if profile else ''],30)
                if loaded['exit_code'] or loaded['timeout']:raise InfrastructureError('Worker checkpoint restore failed')
                row['asts']=[];row['optimization']={};row['coverage_jobs']=[]
                for f in g['source_files']:
                    argv=command(cfg,{**g,'source_files':[f]},box,'clang',['-Xclang','-ast-dump=json','-fsyntax-only'])
                    x=operation(box,{'mode':'ast','argv':argv,'timeout':settings['compiler_timeout']},run,group,case)
                    row['asts'].append({'source':f,**x})
                if row['exploration_cohort']:
                    for opt in settings['optimizations']:
                        row['optimization'][opt]=[]
                        for f in g['source_files']:
                            argv=command(cfg,{**g,'source_files':[f]},box,'clang',['-'+opt,'-Xclang','-fdebug-pass-manager','-mllvm','-print-changed=diff','-c','-o','/work/pass.o'])
                            x=operation(box,{'mode':'passes','argv':argv,'timeout':settings['compiler_timeout']},run,group,case)
                            row['optimization'][opt].append({'source':f,**x})
                            if settings['coverage']['enabled']:
                                argv=command(cfg,{**g,'source_files':[f]},box,'clang',['-'+opt,'-c','-o','/work/coverage.o']);argv[0]='/coverage-tools/bin/clang'
                                x=operation(box,{'mode':'coverage-compile','key':key,'argv':argv,'profdata':'/coverage-tools/bin/llvm-profdata','timeout':settings['coverage']['compiler_timeout']},run,group,case)
                                row['coverage_jobs'].append({'source':f,'optimization':opt,**x})
                next_profile=None
                if any(j['status']=='SUCCESS' for j in row['coverage_jobs']):
                    slot='snapshot-a' if state.get('slot')!='snapshot-a' else 'snapshot-b'
                    box.copy_out('/work/coverage/'+key,worker_root/slot)
                    next_profile=str(worker_root/slot/'aggregate.profdata')
                row['status']='MEASURED'
            return row,next_profile
        except ContainerOOM:
            if attempt==0:continue
            row.update(status='RESOURCE_LIMIT',asts=[],optimization={},coverage_jobs=[])
            return row,None
        except InfrastructureError:
            if attempt==0:continue
            raise


def run_parallel(run,workers=3,max_new_cases=None,check_only=False,stop=None,slots=None):
    run=Path(run).resolve()
    stop=stop or threading.Event()
    m,records,dest,root,master,states,done=prepare(run,check_only,stop)
    if check_only:return {'committed':len(done),'remaining':len(records)-len(done)}
    slots=slots or ResourceSlots();shared_lock=threading.Lock()
    pending=[r for case,r in records.items() if case not in done]
    if max_new_cases is not None:pending=pending[:max_new_cases]
    tasks=queue.Queue()
    for r in pending:tasks.put(r)
    errors=[];started=time.monotonic()
    session={'started':now(),'workers':workers,'status':'RUNNING','wall_seconds':0}
    master['sessions'].append(session);master['status']='RUNNING';save(root/'state.json',master)

    def work(index):
        worker_root=root/f'worker-{index}';worker_root.mkdir(parents=True,exist_ok=True)
        state=states.get(index,{'identity':master['identity'],'completed_cases':[],'row_sha256':{},'profile':None,'profile_sha256':None})
        states[index]=state
        try:
            while not stop.is_set():
                if tasks.empty():return
                with slots.lease(stop):
                    if stop.is_set():return
                    try:r=tasks.get_nowait()
                    except queue.Empty:return
                    row,profile=measure_candidate(run,m,r,master['identity'],state['profile'],worker_root,state)
                    path=dest/(r['case_id']+'.json')
                    if path.exists() and r['case_id'] not in done:
                        backup=root/'uncommitted-rows'/path.name
                        if not backup.exists():backup.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,backup)
                    save(path,row)
                    if profile:state.update(profile=profile,profile_sha256=digest(Path(profile).read_bytes()),slot=Path(profile).parent.name)
                    state['completed_cases'].append(r['case_id']);state['row_sha256'][r['case_id']]=digest(path.read_bytes());state['updated']=now()
                    save(worker_root/'state.json',state)
                    with shared_lock:
                        done.add(r['case_id'])
                        print('FAST METRICS',r['case_id'],row['status'],'AST',sum(x.get('status')=='SUCCESS' for x in row['asts']),
                              'COMMITTED',len(done),'/',len(records),'worker',index,flush=True)
        except InterruptedError:
            return
        except Exception as exc:
            with shared_lock:errors.append(exc)
            stop.set()

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures=[pool.submit(work,i) for i in range(workers)]
            for future in futures:future.result()
    finally:
        session.update(finished=now(),wall_seconds=time.monotonic()-started,
                       status='FAILED' if errors else 'PAUSED' if len(done)<len(records) else 'COMPLETE')
        master.update(status=session['status'],updated=now());save(root/'state.json',master)
    if errors:raise errors[0]
    if len(done)<len(records):
        print('PAUSED: committed',len(done),'/',len(records),'; rerun the same command to continue',flush=True)
        return {'committed':len(done),'remaining':len(records)-len(done)}
    inputs=merge_inputs(master,states)
    # Reserve all shared slots while merging/exporting: no 4 GiB exporter races
    # a second command's 2 GiB measurement workers.
    with slots.lease(stop,export=True):
        if inputs:
            cfg=copy.deepcopy(m['config']);cfg['sandbox'].update(image=m['measurement_environment']['image_id'],memory='4g',init=True,tmpfs_mb=1024)
            cfg['_measurement_profile_state']=str(root)
            container_inputs=['/metric-state/'+str(Path(p).relative_to(root)) for p in inputs]
            with Sandbox(cfg) as box:
                result=box.run(['/coverage-tools/bin/llvm-profdata','merge','-sparse','-num-threads=1',*container_inputs,'-o','/work/aggregate.profdata'],180)
                if result['exit_code'] or result['timeout'] or result['output_limited']:raise InfrastructureError('Parallel profile merge failed: '+str(result))
                box.copy_out('/work',root/'merged')
            target=dest/'profile-state/aggregate.profdata';target.parent.mkdir(parents=True,exist_ok=True)
            staged=target.with_suffix('.profdata.parallel');shutil.copyfile(root/'merged/aggregate.profdata',staged);staged.replace(target)
            save(root/'merge.json',{'inputs':inputs,'input_sha256':{p:digest(Path(p).read_bytes()) for p in inputs},
                'output_sha256':digest(target.read_bytes()),'baseline_included_once':True,'time':now()})
        for name,expected in master['original_records_sha256'].items():
            if digest(Path(name).read_bytes())!=expected:raise ValueError('Original record changed: '+name)
        elapsed=master['historical_measurement_seconds']+sum(s['wall_seconds'] for s in master['sessions'])
        recover(run,seconds_overrides={m['groups'][0]+'/rep-0':elapsed})
    master.update(status='COMPLETE',finished=now());save(root/'state.json',master)
    return {'committed':len(done),'remaining':0}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',required=True,type=Path)
    p.add_argument('--workers',type=int,choices=range(1,GLOBAL_WORKERS+1),default=2)
    p.add_argument('--check',action='store_true');p.add_argument('--max-new-cases',type=int)
    a=p.parse_args()
    if a.max_new_cases is not None and a.max_new_cases<1:p.error('--max-new-cases must be positive')
    stop=threading.Event()
    def request_stop(*_):
        stop.set();print('STOP REQUESTED: finishing active candidates and saving checkpoints; no new candidates will start',flush=True)
    signal.signal(signal.SIGINT,request_stop);signal.signal(signal.SIGTERM,request_stop)
    with (a.run/'run.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:p.exit(1,'This run is already being measured; stop that command first.\n')
        try:run_parallel(a.run,a.workers,a.max_new_cases,a.check,stop)
        except InterruptedError:print('PAUSED: existing checkpoints retained',flush=True)

if __name__=='__main__':main()
