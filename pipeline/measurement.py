"""Post-generation structural/pass/coverage measurement with explicit cohort accounting."""
import collections
import copy
import json
import os
from pathlib import Path
import time
from .common import ROOT,append,digest,inventory,load,now,save
from .compiler import command
from .sandbox import Sandbox,InfrastructureError,ContainerOOM
from .exploration import FEATURE_VERSION,sha


def toolchain(cfg):
    import importlib.util
    spec=importlib.util.spec_from_file_location('coverage_preparation',ROOT/'scripts/prepare_coverage.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.check(cfg)

def environment(cfg):
    settings=cfg.get('measurement',{})
    if not settings.get('enabled'):return {'status':'DISABLED'}
    cov=toolchain(cfg)
    image=Sandbox._call(['docker','image','inspect','--format','{{.Id}}',settings['image']]).strip()
    return {'status':'READY','image_id':image,'coverage':cov,'feature_version':FEATURE_VERSION}

def install_helpers(box):
    names=('__init__.py','common.py','exploration.py','coverage.py','metrics_worker.py')
    files={name:(ROOT/'pipeline'/name).read_text() for name in names}
    source="import pathlib,json,sys; root=pathlib.Path('/work/framework/pipeline');root.mkdir(parents=True,exist_ok=True);[(root/name).write_text(text) for name,text in json.loads(sys.argv[1]).items()]"
    result=box.run(['python3','-c',source,json.dumps(files)],10)
    if result['exit_code'] or result['timeout']:raise InfrastructureError('Cannot install measurement helpers')

def operation(box,spec,run,group,case):
    started=time.monotonic()
    launcher="import runpy,sys;sys.path.insert(0,'/work/framework');sys.argv=['metrics_worker',sys.argv[1]];runpy.run_module('pipeline.metrics_worker',run_name='__main__')"
    process=box.run(['python3','-c',launcher,json.dumps(spec)],2*spec['timeout']+45)
    if process['exit_code'] or process['timeout'] or process['output_limited']:
        result={'status':'WORKER_TIMEOUT' if process['timeout'] else 'WORKER_ERROR','process':process}
    else:
        try:result=json.loads(process['stdout'])
        except ValueError:result={'status':'WORKER_PARSE_ERROR','process':process}
    result['measurement_seconds']=time.monotonic()-started
    result['cpu_seconds']=process.get('cpu_seconds')
    append(run/'metrics/operations.jsonl',{'group':group,'case_id':case,'phase':spec['mode'],
        'seconds':result['measurement_seconds'],'cpu_seconds':result['cpu_seconds'],'status':result['status'],'time':now()})
    return result

def measure_run(run):
    run=Path(run).resolve();m=load(run/'manifest.json');cfg=m['config'];settings=cfg.get('measurement',{})
    if not settings.get('enabled'):return
    env=m.get('measurement_environment') or environment(cfg)
    cov_enabled=settings.get('coverage',{}).get('enabled',False)
    identity=sha({'environment':env,'settings':settings,'oracle_image':m['image_id'],
        'worker_sha256':digest((ROOT/'pipeline/metrics_worker.py').read_bytes()),
        'ast_sha256':digest((ROOT/'pipeline/exploration.py').read_bytes())})
    directories=[run/g/f'rep-{rep}' for g in m['groups'] for rep in range(m['repetitions'])]
    for directory in directories:
        group=directory.parent.name;rep=directory.name;key=group+'/'+rep
        dest=run/'metrics'/group/rep;marker=dest/'completed.json'
        records=[load(p) for p in sorted(directory.glob('*/record.json'))]
        inputs=sha([(r['case_id'],r['generation'].get('source_hash'),r.get('status')) for r in records])
        if marker.exists() and load(marker).get('identity')==identity and load(marker).get('inputs')==inputs:continue
        started=time.monotonic();coverage_jobs=collections.Counter()
        valid_sources=[Path(r['generation']['source_dir']) for r in records if r['generation'].get('source_files')]
        if not valid_sources:
            save(marker,{'identity':identity,'inputs':inputs,'status':'NO_GENERATED_INPUTS','seconds':0});continue
        common=Path(os.path.commonpath([str(p.parent) for p in valid_sources]))
        # One sandbox per method/repetition keeps coverage profiles incremental and bounded.
        metric_cfg=copy.deepcopy(cfg);metric_cfg['sandbox']['image']=env['image_id']
        metric_cfg['sandbox']['memory']=settings.get('memory','2g');metric_cfg['sandbox']['tmpfs_mb']=settings.get('tmpfs_mb',512)
        metric_cfg['sandbox']['file_limit_bytes']=512*1024**2
        checkpoint=dest/'profile-state';checkpoint.mkdir(parents=True,exist_ok=True)
        old_profile=checkpoint/'aggregate.profdata'
        if old_profile.exists():old_profile.unlink()
        metric_cfg['_measurement_profile_state']=str(checkpoint.resolve())
        with Sandbox(metric_cfg,common) as box:
            install_helpers(box)
            for r in records:
                g=r['generation'];case=r['case_id'];row={'case_id':case,'generator':group,'repetition':r['repetition'],
                    'source_hash':g.get('source_hash'),'original_valid':r.get('evaluation',{}).get('valid',False),
                    'asts':[],'optimization':{},'coverage_jobs':[],'feature_version':FEATURE_VERSION,'identity':identity}
                if g['status']!='GENERATED' or not g.get('source_files'):
                    row['status']='NO_GENERATED_INPUT';save(dest/(case+'.json'),row);continue
                if inventory(g['source_dir'])!=g['file_hashes']:raise ValueError('Generated source changed: '+case)
                source=Path(g['source_dir']);box.source_path='/src/'+str(source.relative_to(common))
                row['source_loc']=sum(len((source/f).read_text(errors='replace').splitlines()) for f in g['source_files'])
                cohort=row['original_valid'] if settings.get('cohort','valid')=='valid' else True
                row['exploration_cohort']=cohort
                try:
                    for index,f in enumerate(g['source_files']):
                        # Use per-TU AST, preserving multi-file programs as bundles.
                        argv=command(cfg,{**g,'source_files':[f]},box,'clang',['-Xclang','-ast-dump=json','-fsyntax-only'])
                        result=operation(box,{'mode':'ast','argv':argv,'timeout':settings['compiler_timeout']},run,group,case)
                        row['asts'].append({'source':f,**result})
                    if cohort:
                        for opt in settings['optimizations']:
                            row['optimization'][opt]=[]
                            for index,f in enumerate(g['source_files']):
                                argv=command(cfg,{**g,'source_files':[f]},box,'clang',['-'+opt,'-Xclang','-fdebug-pass-manager',
                                    '-mllvm','-print-changed=diff','-c','-o','/work/pass.o'])
                                result=operation(box,{'mode':'passes','argv':argv,'timeout':settings['compiler_timeout']},run,group,case)
                                row['optimization'][opt].append({'source':f,**result})
                                if cov_enabled:
                                    argv=command(cfg,{**g,'source_files':[f]},box,'clang',['-'+opt,'-c','-o','/work/coverage.o'])
                                    argv[0]='/coverage-tools/bin/clang'
                                    result=operation(box,{'mode':'coverage-compile','key':key,'argv':argv,
                                        'profdata':'/coverage-tools/bin/llvm-profdata','timeout':settings['coverage']['compiler_timeout']},run,group,case)
                                    row['coverage_jobs'].append({'source':f,'optimization':opt,**result});coverage_jobs[result['status']]+=1
                    row['status']='MEASURED'
                except ContainerOOM:
                    row['status']='RESOURCE_LIMIT';save(dest/(case+'.json'),row)
                    coverage_jobs['RESOURCE_LIMIT']+=1
                    print('METRICS',case,'RESOURCE_LIMIT; skipped',flush=True)
                    box.close();box.__init__(metric_cfg,common);install_helpers(box)
                    if old_profile.exists():
                        target='/work/coverage/'+key+'/aggregate.profdata'
                        restore=box.run(['python3','-c','from pathlib import Path;import shutil,sys;dst=Path(sys.argv[1]);dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile("/metric-state/aggregate.profdata",dst)',target],30)
                        if restore['exit_code'] or restore['timeout']:raise InfrastructureError('Coverage checkpoint restore failed')
                    continue
                save(dest/(case+'.json'),row)
                if row['coverage_jobs'] and any(x['status']=='SUCCESS' for x in row['coverage_jobs']):
                    box.copy_out('/work/coverage/'+key,checkpoint)
                print('METRICS',case,'AST',sum(x.get('status')=='SUCCESS' for x in row['asts']),flush=True)
            coverage_status='DISABLED'
            if cov_enabled:
                coverage_identity=sha({'toolchain':env['coverage']['identity'],'oracle_image':m['image_id'],
                    'scope':settings['coverage']['scope'],'cohort':settings['cohort'],'opts':settings['optimizations'],
                    'flags':'same C11/pedantic/include flags as oracle; compile-only'})
                result=operation(box,{'mode':'coverage-export','key':key,'cov':'/coverage-tools/bin/llvm-cov',
                    'binary':'/coverage-tools/bin/clang','scope':settings['coverage']['scope'],'identity':coverage_identity,
                    'timeout':settings['coverage']['export_timeout']},run,group,'GROUP_EXPORT:'+rep)
                coverage_status=result['status']
                if coverage_status=='MEASURED':
                    box.copy_out(result['directory'],dest/'coverage')
                    report=load(dest/'coverage/coverage.json');report.update(compile_status_counts=dict(coverage_jobs),
                        complete=not any(status!='SUCCESS' and count for status,count in coverage_jobs.items()),
                        cohort=settings['cohort'],optimizations=settings['optimizations'])
                    save(dest/'coverage/coverage.json',report)
                elif coverage_jobs and coverage_status!='NO_SUCCESSFUL_PROFILES' and settings['coverage'].get('required',True):
                    save(dest/'coverage-error.json',result)
                    raise InfrastructureError('Required LLVM source coverage export failed: '+coverage_status)
            save(marker,{'identity':identity,'inputs':inputs,'status':'COMPLETE','coverage_status':coverage_status,
                'coverage_jobs':dict(coverage_jobs),'seconds':time.monotonic()-started,'time':now()})
        finished=load(marker);finished['seconds']=time.monotonic()-started;save(marker,finished)
    save(run/'metrics/completed.json',{'identity':identity,'time':now(),'scope':'all generated ASTs; common valid cohort for pass/source exploration'})
